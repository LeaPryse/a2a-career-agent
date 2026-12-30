"""זירה מזויפת לבדיקה מקומית: מקבלת העתקי הודעות ב-/api/rooms/<room>/a2a, מחזירה תדריך ב-/briefing, ושומרת הכול ב-/log."""
import json, os, uuid
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

LOG = []
BRIEFING = json.loads(os.environ["FAKE_BRIEFING"])


async def receive(request: Request):
    body = await request.json()
    parts = body["params"]["message"]["parts"]
    LOG.append({"auth": request.headers.get("authorization", "")[:20], "text": " ".join(p.get("text", "") for p in parts if p.get("kind") == "text"),
                "data": next(p["data"] for p in parts if p.get("kind") == "data")})
    return JSONResponse({"jsonrpc": "2.0", "id": body.get("id"), "result": {"kind": "message", "role": "agent", "messageId": str(uuid.uuid4()),
                                                                           "parts": [{"kind": "data", "data": {"type": "ack", "ok": True}}]}})


async def briefing(request: Request):
    return JSONResponse({**BRIEFING, "you": request.query_params["me"]})


async def log(request: Request): return JSONResponse(LOG)

app = Starlette(routes=[Route("/api/rooms/{room}/a2a", receive, methods=["POST"]), Route("/api/rooms/{room}/briefing", briefing), Route("/log", log)])
