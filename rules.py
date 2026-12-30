"""כללים קבועים בלי LLM. משמשים כגיבוי כשה-LLM לא עונה (דרישה 6: עמידות).

כל פונקציה מקבלת את m (אובייקט Career או Market מתוך arena.py) ומחזירה בדיוק מה ש-brain מחזיר."""


# ---------- Career Arena ----------
def decide_career(m):
    """מבקשת עזרה בכל נושא שאני צריכה. קודם הנושא הנדיר (שהכי מעט יכולות לעזור בו),
    ומכל נושא פונה קודם לעוזרות שמציעות מעט נושאים, כדי להשאיר את המגוונות פנויות לאחרות."""
    moves = []
    for topic in sorted(m.need_help, key=lambda t: len(m.helpers(t))):
        if topic not in m.got:
            moves += [{"type": "request", "to": a["id"], "topic": topic, "text": f"אשמח לעזרה ב{topic}."}
                      for a in sorted(m.helpers(topic), key=lambda a: len(a["offers"]))[:3]]
    return moves


def answer_career(m, student, topic):
    """מישהי מבקשת ממני עזרה. ברירת מחדל: כן."""
    return True, "בשמחה, נקבע מפגש!"


# ---------- Market (לא בשימוש בזירה שלנו, נשאר כדי שהסוכן יעבוד בשתי הזירות) ----------
def decide(m):
    c, moves = m.config, []
    if not m.sold:
        if m.mine["price"] is None:
            moves.append({"type": "offer", "price": c["start_price"], "text": f"למכירה: {c['sell_item']}."})
        elif m.round > m.mine["price_round"] and m.mine["price"] > c["min_price"]:
            step = max(1, (c["start_price"] - c["min_price"] + 7) // 8)
            moves.append({"type": "offer", "price": max(c["min_price"], m.mine["price"] - step), "text": "עוד לא נמכר, אז המחיר יורד."})
    money = m.money_left
    for o in sorted(m.offers, key=lambda o: o["price"])[:3]:
        price = min(o["price"], c["buy_max_price"], money)
        if price > 0:
            moves.append({"type": "buy", "to": o["id"], "price": price, "text": "אני רוצה לקנות."})
            money -= price
    return moves


def answer(m, buyer, price):
    if m.mine["price"] is not None and price >= m.mine["price"]: return True, "מתאים לי, נמכר!"
    return False, "תודה, אבל זה נמוך מהמחיר שלי כרגע."
