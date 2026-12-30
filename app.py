"""נקודת הכניסה (גם ל-Vercel): שרת A2A עם ה-SDK הרשמי.

משתני סביבה:  AGENT_TOKEN (חובה), ANTHROPIC_API_KEY (חובה), AGENT_NAME,
              AGENT_CONFIG (JSON שמחליף את agent_config.json, כדי לא לחשוף הגדרות בריפו ציבורי),
              PUBLIC_URL (הכתובת הציבורית; ב-Vercel נלקח אוטומטית מ-VERCEL_PROJECT_PRODUCTION_URL),
              ARENA_URL (כתובת הזירה, לקריאת התדריך), AGENT_MODEL.

מה קורה להודעה נכנסת:
  1. check_bearer (לפני ה-SDK): מחשבים HMAC-SHA256(AGENT_TOKEN, "<room>:<from>") ומשווים ל-Authorization. לא תואם → 401.
  2. ה-SDK (create_jsonrpc_routes עם enable_v0_3_compat) מפענח את ה-JSON-RPC של גרסה 0.3 ומפעיל את ArenaExecutor.
  3. ArenaExecutor מסתכל על type: ping/turn/request/buy מטופלים, השאר (offer/sold/say/profile/match) מקבלים ack בלבד.
  4. התשובה נכנסת לתור האירועים כ-Message עם חלק data, וה-SDK מחזיר אותה בפורמט 0.3."""
import hashlib, hmac, json, os, pathlib
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from a2a.helpers.proto_helpers import get_data_parts, new_data_part, new_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
import arena, brain

# ---------- הגדרות ----------
TOKEN = os.environ.get("AGENT_TOKEN", "")
NAME = os.environ.get("AGENT_NAME", "Student Agent")
ARENA_URL = os.environ.get("ARENA_URL", "https://a2a-agent-arena.vercel.app").rstrip("/")
PUBLIC_URL = (os.environ.get("PUBLIC_URL") or
              (f"https://{os.environ['VERCEL_PROJECT_PRODUCTION_URL']}" if os.environ.get("VERCEL_PROJECT_PRODUCTION_URL") else "http://localhost:8000")).rstrip("/")
CONFIG = json.loads(os.environ.get("AGENT_CONFIG") or (pathlib.Path(__file__).parent / "agent_config.json").read_text(encoding="utf-8"))

REQUIRED_PRICES = ("start_price", "min_price", "buy_max_price")


def check_config(c):
    """ההגדרות נבדקות בעלייה, כדי שטעות תתגלה מיד ולא באמצע הזירה."""
    if not c.get("sell_item"): raise ValueError("agent_config: sell_item is missing")
    for k in REQUIRED_PRICES:
        if type(c.get(k)) is not int or c[k] <= 0: raise ValueError(f"agent_config: {k} must be a positive whole number")
    if c["min_price"] > c["start_price"]: raise ValueError("agent_config: min_price cannot be higher than start_price")
    for k in ("can_help", "need_help"):
        if not isinstance(c.get(k, []), list): raise ValueError(f"agent_config: {k} must be a list")


check_config(CONFIG)
if not TOKEN: print("AGENT_TOKEN is not set: every message will be refused")


# ---------- אימות (דרישה 5) ----------
def pair_key(room, sender):
    return hmac.new(TOKEN.encode(), f"{room}:{sender}".encode(), hashlib.sha256).hexdigest()


def incoming_data(body):
    """חלק ה-data של הודעת 0.3, עם מספרים שלמים."""
    parts = body["params"]["message"]["parts"]
    return arena.whole_numbers(next(p["data"] for p in parts if p.get("kind") == "data"))


def check_bearer(endpoint):
    """עוטף את נקודת הקצה של ה-SDK: בודק את ה-Bearer של כל הודעה נכנסת לפני שה-SDK נוגע בה."""
    async def guarded(request: Request):
        try:
            data = incoming_data(await request.json())
            expected = f"Bearer {pair_key(str(data['room']), str(data['from']))}"
        except Exception:
            return JSONResponse({"error": "expected an A2A message with a data part (room, from, type)"}, status_code=400)
        if not TOKEN or not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected.encode()):
            return JSONResponse({"error": "bad key"}, status_code=401)
        return await endpoint(request)                      # הגוף כבר נקרא ונשמר ב-Request, ה-SDK יקרא אותו שוב מהזיכרון
    return guarded


# ---------- הלוגיקה של הסוכן ----------
class ArenaExecutor(AgentExecutor):
    """ה-SDK קורא ל-execute על כל message/send. אנחנו מחליטים לפי data.type ומחזירים הודעה אחת."""

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        datas = get_data_parts(context.message.parts) if context.message else []
        data = arena.whole_numbers(datas[0]) if datas and isinstance(datas[0], dict) else {}
        room, sender, kind = str(data.get("room", "")), str(data.get("from", "")), data.get("type")
        answer, text = {"type": "ack"}, ""
        try:
            if kind == "turn" and sender == "arena":
                if data.get("kind") == "career": await arena.career_turn(arena.Career(data, CONFIG), brain)
                else: await arena.market_turn(arena.Market(data, CONFIG), brain)
            elif kind == "request" and isinstance(data.get("topic"), str):
                m = arena.Career(await self.briefing(room, data), CONFIG)
                answer, text = await arena.career_request(m, brain, next(a for a in m.others if a["id"] == sender), data["topic"])
            elif kind == "buy" and type(data.get("price")) is int:
                m = arena.Market(await self.briefing(room, data), CONFIG)
                answer, text = await arena.market_buy(m, brain, next(a for a in m.others if a["id"] == sender), data["price"])
        except Exception as e:
            print(f"error while handling {kind}: {type(e).__name__}: {e}")       # עונים ack גם כשנכשלנו, כדי לא להפיל את התור
        parts = ([new_text_part(text)] if text else []) + [new_data_part(answer)]
        await event_queue.enqueue_event(new_message(parts, context_id=context.context_id, task_id=context.task_id))

    async def briefing(self, room, data):
        return await arena.briefing(ARENA_URL, room, str(data.get("to")), pair_key(room, "arena"))

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        pass                                                                     # אין משימות ארוכות לבטל


# ---------- כרטיס הסוכן והשרת ----------
agent_card = AgentCard(
    name=NAME, description="Student agent for the A2A arena (market and career)", version="1.0",
    supported_interfaces=[AgentInterface(url=f"{PUBLIC_URL}/a2a", protocol_binding="JSONRPC", protocol_version="0.3")],
    capabilities=AgentCapabilities(streaming=False),
    default_input_modes=["application/json", "text/plain"], default_output_modes=["application/json", "text/plain"],
    skills=[AgentSkill(id="arena", name="Arena", description="Trades in the market and schedules help sessions", tags=["market", "career"])])

handler = DefaultRequestHandler(agent_executor=ArenaExecutor(), task_store=InMemoryTaskStore(), agent_card=agent_card)
rpc_routes = [Route(r.path, endpoint=check_bearer(r.endpoint), methods=["POST"])
              for r in create_jsonrpc_routes(handler, rpc_url="/a2a", enable_v0_3_compat=True)]


async def home(request): return JSONResponse({"agent": NAME, "card": f"{PUBLIC_URL}/.well-known/agent-card.json", "a2a": f"{PUBLIC_URL}/a2a"})

app = Starlette(routes=[Route("/", home), *create_agent_card_routes(agent_card), *rpc_routes])
