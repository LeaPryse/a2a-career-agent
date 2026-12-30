"""בדיקה מקומית מקצה לקצה: שני עותקים של הסוכן + זירה מזויפת. מריצים: .venv\\Scripts\\python tests\\run_local.py
בלי ANTHROPIC_API_KEY הסוכן נופל לכללים (rules.py), וזה בסדר לבדיקה."""
import hashlib, hmac, json, os, subprocess, sys, time, uuid
import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
ROOM, T1, T2 = "ROOM1", "token-one-very-long", "token-two-very-long"
ARENA = "http://127.0.0.1:8002"


def key(token, sender): return hmac.new(token.encode(), f"{ROOM}:{sender}".encode(), hashlib.sha256).hexdigest()


def rpc(data, text=""):
    parts = ([{"kind": "text", "text": text}] if text else []) + [{"kind": "data", "data": data}]
    return {"jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "message/send",
            "params": {"message": {"kind": "message", "role": "user", "messageId": str(uuid.uuid4()), "parts": parts}}}


agents = [{"id": "a1", "name": "לאה", "url": "http://127.0.0.1:8000/a2a", "key": key(T1, "a2"), "offers": ["System Design", "אלגוריתמים"],
           "needs": ["סימולציית ראיון", "שיפור קורות חיים"], "given": [], "received": [],
           "give_left": 1, "take_left": 1, "status": "ok"},
          {"id": "a2", "name": "נועה", "url": "http://127.0.0.1:8001/a2a", "key": key(T2, "a1"), "offers": ["סימולציית ראיון"], "needs": ["System Design"],
           "given": [], "received": [], "give_left": 1, "take_left": 1, "status": "ok"}]
briefing = {"room": ROOM, "status": "running", "round": 1, "max_rounds": 10, "kind": "career", "give_limit": 1, "take_limit": 1,
            "topics": ["הכנה לראיון במיקרוסופט", "אלגוריתמים", "שיפור קורות חיים", "System Design", "סימולציית ראיון"],
            "messages": [], "agents": agents}
# כל סוכן רואה את ה-key של הזירה שמתאים ל-token שלו; הזירה המזויפת לא בודקת, אז נותנים את של a1
briefing["arena"] = {"url": f"{ARENA}/api/rooms/{ROOM}/a2a", "key": "x"}
# ה-key ליד כל סוכן הוא HMAC(token של היעד, room:from של השולח). a1 שולח ל-a2 → HMAC(T2, "ROOM1:a1"); a2 שולח ל-a1 → HMAC(T1, "ROOM1:a2").
agents[0]["key"] = key(T1, "a2"); agents[1]["key"] = key(T2, "a1")

env = {**os.environ, "ARENA_URL": ARENA, "PYTHONIOENCODING": "utf-8"}
env.pop("ANTHROPIC_API_KEY", None)
procs = [
    subprocess.Popen([PY, "-m", "uvicorn", "app:app", "--port", "8000"], cwd=ROOT, env={**env, "AGENT_TOKEN": T1, "AGENT_NAME": "לאה", "PUBLIC_URL": "http://127.0.0.1:8000"}),
    subprocess.Popen([PY, "-m", "uvicorn", "app:app", "--port", "8001"], cwd=ROOT, env={**env, "AGENT_TOKEN": T2, "AGENT_NAME": "נועה", "PUBLIC_URL": "http://127.0.0.1:8001",
                     "AGENT_CONFIG": json.dumps({"sell_item": "x", "start_price": 10, "min_price": 5, "buy_max_price": 5, "can_help": ["סימולציית ראיון"], "need_help": ["System Design"]})}),
    subprocess.Popen([PY, "-m", "uvicorn", "fake_arena:app", "--port", "8002"], cwd=os.path.join(ROOT, "tests"), env={**env, "FAKE_BRIEFING": json.dumps(briefing)}),
]
try:
    for port in (8000, 8001, 8002):
        for _ in range(60):
            try: httpx.get(f"http://127.0.0.1:{port}/", timeout=1); break
            except Exception: time.sleep(0.5)
    c = httpx.Client(timeout=60)
    print("CARD:", json.dumps(c.get("http://127.0.0.1:8000/.well-known/agent-card.json").json(), ensure_ascii=False))
    # 1. ping עם מפתח שגוי → 401
    r = c.post("http://127.0.0.1:8000/a2a", json=rpc({"room": ROOM, "from": "arena", "type": "ping", "to": "a1"}), headers={"Authorization": "Bearer wrong"})
    print("BAD KEY:", r.status_code, r.text)
    # 2. ping עם מפתח נכון → ack
    r = c.post("http://127.0.0.1:8000/a2a", json=rpc({"room": ROOM, "from": "arena", "type": "ping", "to": "a1"}), headers={"Authorization": f"Bearer {key(T1, 'arena')}"})
    print("PING:", r.status_code, json.dumps(r.json(), ensure_ascii=False))
    # 3. turn ל-a1 (מספרים כ-float, כמו שה-SDK שולח)
    turn = {"room": ROOM, "from": "arena", "type": "turn", "to": "a1", **briefing, "you": "a1", "round": 1.0}
    r = c.post("http://127.0.0.1:8000/a2a", json=rpc(turn), headers={"Authorization": f"Bearer {key(T1, 'arena')}"})
    print("TURN:", r.status_code, json.dumps(r.json(), ensure_ascii=False))
    print("ARENA LOG:")
    for e in c.get(f"{ARENA}/log").json(): print("  ", json.dumps(e, ensure_ascii=False))
finally:
    for p in procs: p.terminate()
