"""הצנרת של A2A: שליחה דרך ה-SDK, קריאת התדריך, ובדיקת הגבולות בקוד (דרישות 3, 4, 6).

הסדר של כל הודעה יוצאת (לפי docs/03-protocol-contracts.md):
  1. העתק לזירה. אם היא עונה ok:false, עוצרים.
  2. לסוכן אחד (request / buy / reject) או לכולם (profile / match / offer / sold / say).
ההודעות היוצאות נשלחות עם ה-client של ה-SDK, עם AgentCard 0.3 לכתובת היעד ועם ה-key מהתדריך ב-Authorization."""
import asyncio, re, uuid
import httpx
from a2a.client import ClientConfig, ClientFactory
from a2a.helpers.proto_helpers import get_data_parts, new_data_part, new_text_part
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, Message, Role, SendMessageRequest


def whole_numbers(data):
    """ה-SDK מעביר מספרים כ-float (300.0). מחזירים את השלמים ל-int, גם בתוך רשימות ומילונים מקוננים."""
    if isinstance(data, float) and data.is_integer(): return int(data)
    if isinstance(data, dict): return {k: whole_numbers(v) for k, v in data.items()}
    if isinstance(data, list): return [whole_numbers(v) for v in data]
    return data


def target_card(url):
    """כרטיס סוכן מינימלי בגרסה 0.3 ליעד. ה-SDK בוחר לפיו את ה-transport התואם (JSON-RPC, message/send)."""
    return AgentCard(name="peer", version="0.3", capabilities=AgentCapabilities(streaming=False),
                     supported_interfaces=[AgentInterface(url=url, protocol_binding="JSONRPC", protocol_version="0.3")])


async def post(target, data, text, mid):
    """הודעה אחת ליעד אחד (הזירה או סוכן). מחזיר את חלק ה-data מהתשובה, או {} אם אין."""
    async with httpx.AsyncClient(timeout=25, headers={"Authorization": f"Bearer {target['key']}"}) as http:
        client = ClientFactory(ClientConfig(streaming=False, httpx_client=http)).create(target_card(target["url"]))
        parts = ([new_text_part(text)] if text else []) + [new_data_part(data)]
        message = Message(message_id=mid, role=Role.ROLE_USER, parts=parts)
        async for event in client.send_message(SendMessageRequest(message=message)):
            if event.HasField("message"):
                replies = get_data_parts(event.message.parts)
                return whole_numbers(replies[0]) if replies and isinstance(replies[0], dict) else {}
        return {}


async def briefing(arena_url, room, me, key):
    """התדריך העדכני, לפי GET /api/rooms/<room>/briefing?me=<id>. משמש כשמגיעה בקשה מחוץ לתור."""
    async with httpx.AsyncClient(timeout=15) as http:
        r = await http.get(f"{arena_url}/api/rooms/{room}/briefing", params={"me": me}, headers={"Authorization": f"Bearer {key}"})
        r.raise_for_status()
        return whole_numbers(r.json())


class Base:
    """המשותף לשתי הזירות: מי אני, מי האחרים, ואיך שולחים."""
    def __init__(self, briefing, config):
        self.b, self.config, self.me = briefing, config, briefing["you"]
        self.round, self.max_rounds, self.messages = briefing["round"], briefing["max_rounds"], briefing.get("messages", [])
        self.mine = next(a for a in briefing["agents"] if a["id"] == self.me)
        self.others = [a for a in briefing["agents"] if a["id"] != self.me]

    def ids(self): return [a["id"] for a in self.others]

    def leaks(self, text): return False

    async def send(self, data, text="", skip=()):
        """שולח לזירה, ואז לסוכן אחד או לכולם. מחזיר (האם הזירה אישרה, התשובה של נמען בודד)."""
        text = "" if self.leaks(text) else str(text)[:600]
        mid, to = str(uuid.uuid4()), data["to"]
        full = {"room": self.b["room"], "from": self.me, **data}
        try:
            if not (await post(self.b["arena"], full, text, mid)).get("ok"): return False, {}
        except Exception as e:
            print(f"arena refused/unreachable: {type(e).__name__}: {e}"); return False, {}
        targets = [a for a in self.others if a["status"] != "dead" and a["id"] not in skip and to in ("all", a["id"])]

        async def one(a):
            try: return await post(a, full, text, mid)
            except Exception as e: print(f"could not reach {a['name']}: {type(e).__name__}"); return {}       # סוכן שבור לא עוצר את האחרים
        replies = await asyncio.gather(*(one(a) for a in targets))
        return True, replies[0] if to != "all" and replies else {}


# ---------- Career Arena ----------
class Career(Base):
    """הזירה כפי שהסוכן רואה אותה. מועבר ל-brain.decide_career ול-brain.answer_career."""
    def __init__(self, briefing, config):
        super().__init__(briefing, config)
        self.topics = briefing["topics"]
        self.can_help = [t for t in config.get("can_help", []) if t in self.topics]      # רק נושאים מהרשימה הרשמית
        self.need_help = [t for t in config.get("need_help", []) if t in self.topics]
        self.give_left, self.take_left = self.mine["give_left"], self.mine["take_left"]
        self.got = {x["topic"] for x in self.mine.get("received", [])}

    def helpers(self, topic):
        """מי עוד יכולה לעזור לי בנושא."""
        return [a for a in self.others if topic in a["offers"] and a["give_left"] > 0 and a["status"] != "dead"]


async def career_turn(m, brain):
    """תור שלי בזירת הקריירה: מפרסמת פרופיל אם צריך, ואז מבצעת את המהלכים שה-brain הציע, בתוך הגבולות."""
    if not m.can_help and not m.need_help:
        return print(f"agent_config: can_help / need_help must use these topics: {m.topics}")
    if (list(m.mine["offers"]), list(m.mine["needs"])) != (m.can_help, m.need_help):
        await m.send({"type": "profile", "to": "all", "offers": m.can_help, "needs": m.need_help}, "זה מה שאני מציעה ומחפשת.")
    for move in (await brain.decide_career(m) or [])[:8]:
        kind, text, to, topic = move.get("type"), str(move.get("text") or ""), move.get("to"), move.get("topic")
        # הגבולות בקוד: נשאר לי לקבל, הנושא ברשימת הצרכים שלי, עוד לא קיבלתי אותו, והיעד באמת יכולה לעזור
        if kind == "request" and m.take_left > 0 and topic in m.need_help and topic not in m.got and to in [a["id"] for a in m.helpers(topic)]:
            _, answer = await m.send({"type": "request", "to": to, "topic": topic}, text)
            if answer.get("type") == "accept": m.take_left -= 1; m.got.add(topic)
        elif kind == "say" and text:
            await m.send({"type": "say", "to": to if to in m.ids() else "all"}, text)


async def career_request(m, brain, student, topic):
    """מישהי מבקשת ממני עזרה. הקוד בודק שמותר, ה-brain מחליט, והקוד מחליט סופית."""
    possible = m.give_left > 0 and topic in m.can_help and topic in student["needs"] and student["take_left"] > 0
    yes, text = (await brain.answer_career(m, student, topic)) if possible else (False, "לא אוכל הפעם.")
    yes = bool(yes) and possible                                                  # לקוד יש את המילה האחרונה
    if yes: yes, _ = await m.send({"type": "match", "to": "all", "student": student["id"], "topic": topic}, text, skip=[student["id"]])
    if not yes: await m.send({"type": "reject", "to": student["id"], "topic": topic}, text, skip=[student["id"]])
    return {"type": "accept" if yes else "reject", "topic": topic}, text


# ---------- Market ----------
class Market(Base):
    def __init__(self, briefing, config):
        super().__init__(briefing, config)
        self.sold, self.bought = bool(self.mine["sold_to"]), list(self.mine["purchases"])
        self.money_left = self.mine["money_left"]
        self.offers = [a for a in self.others if a["item"] and not a["sold_to"] and a["status"] != "dead"]

    def leaks(self, text):
        """True אם הטקסט מכיל מספר פרטי (מינימום / מקסימום לקנייה)."""
        public = {str(self.mine["price"]), str(self.config["start_price"])}
        found = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", text)}
        return bool(found & ({str(self.config["min_price"]), str(self.config["buy_max_price"])} - public))


async def market_turn(m, brain):
    c = m.config
    for move in (await brain.decide(m) or [])[:12]:
        kind, text, price = move.get("type"), move.get("text") or "", move.get("price")
        if kind == "offer" and not m.sold and type(price) is int and price >= c["min_price"]:
            await m.send({"type": "offer", "to": "all", "item": c["sell_item"], "description": c.get("sell_description", ""), "price": price}, text)
        elif kind == "buy" and type(price) is int and 0 < price <= min(c["buy_max_price"], m.money_left) and move.get("to") in [o["id"] for o in m.offers]:
            _, answer = await m.send({"type": "buy", "to": move["to"], "price": price}, text)
            if answer.get("type") == "accept":
                m.money_left -= price; m.bought.append({"seller": move["to"], "price": price})
                m.offers = [o for o in m.offers if o["id"] != move["to"]]
        elif kind == "say" and text and not m.leaks(text):
            await m.send({"type": "say", "to": move["to"] if move.get("to") in m.ids() else "all"}, text)


async def market_buy(m, brain, buyer, price):
    yes, text = (await brain.answer(m, buyer, price)) if not m.sold else (False, "המוצר כבר נמכר.")
    yes = bool(yes) and not m.sold and price >= m.config["min_price"]
    if yes: yes, _ = await m.send({"type": "sold", "to": "all", "buyer": buyer["id"], "price": price}, text, skip=[buyer["id"]])
    if not yes: await m.send({"type": "reject", "to": buyer["id"], "price": price}, text, skip=[buyer["id"]])
    return {"type": "accept" if yes else "reject", "price": price}, "" if m.leaks(text) else text
