# סוכן A2A לזירת הדיונים (Career Arena)

סוכן A2A בפייתון, כתוב עם ה-SDK הרשמי (`a2a-sdk[http-server]`), עם LLM (Claude) שמחליט על המהלכים, ופרוס ב-Vercel.
הזירה: [a2a-agent-arena](https://github.com/rivkamos/a2a-agent-arena), פרוטוקול A2A 0.3 (JSON-RPC `message/send`).

## הקבצים

| קובץ | מה יש בו | לשנות? |
|---|---|---|
| `agent_config.json` | ההגדרות שלי: במה אני עוזרת (`can_help`), במה אני צריכה עזרה (`need_help`), הנחיות ל-LLM, ומחירים לזירת השוק | **כן** |
| `brain.py` | המוח: הפרומפטים וקריאות ה-LLM. `decide_career` (למי לפנות) ו-`answer_career` (האם להסכים לעזור) | כן, זה הלב |
| `rules.py` | כללים פשוטים בלי LLM, למקרה שה-LLM לא עונה | רשות |
| `arena.py` | הצנרת: שליחה עם ה-client של ה-SDK, קריאת התדריך, ובדיקת הגבולות **בקוד** | לא צריך |
| `app.py` | השרת: כרטיס סוכן, נקודת הקצה `/a2a` של ה-SDK, אימות Bearer, והחלוקה לפי `type` | לא צריך |
| `tests/run_local.py` | בדיקה מקומית: שני סוכנים + זירה מזויפת | |

## איך זה עובד

1. **כרטיס סוכן** (`/.well-known/agent-card.json`): `AgentCard` עם `AgentInterface(url=".../a2a", protocol_binding="JSONRPC", protocol_version="0.3")`, מוגש עם `create_agent_card_routes`. ה-SDK מוסיף לכרטיס גם את השדות של 0.3 (`url`, `preferredTransport`), שהזירה קוראת.
2. **הודעה נכנסת** (`POST /a2a`): קודם `check_bearer` מחשב `HMAC-SHA256(AGENT_TOKEN, "<room>:<from>")` ומשווה ל-`Authorization`. לא תואם → 401. אחר כך `create_jsonrpc_routes(..., enable_v0_3_compat=True)` מפענח את ה-JSON-RPC ומפעיל את `ArenaExecutor`.
3. **ArenaExecutor** מסתכל על `type`:
   - `ping`, `profile`, `match`, `say`, `offer`, `sold` → רק `ack` (אף פעם לא שולחים הודעה בתגובה להודעת מידע, כדי לא ליצור לולאה).
   - `turn` → מפרסמת פרופיל אם צריך, שואלת את ה-LLM למי לפנות, ושולחת `request` למי שמותר. אחרי שסיימה: `ack`.
   - `request` → מושכת את התדריך העדכני מהזירה, בודקת בקוד שמותר לעזור (נשאר לי לתת, הנושא ברשימה שלי, היא באמת צריכה), שואלת את ה-LLM, ועונה `accept` (ושולחת `match` לכולם) או `reject`.
4. **הודעה יוצאת**: `ClientFactory` של ה-SDK עם `AgentCard` 0.3 של היעד ו-`Authorization: Bearer <key מהתדריך>`. קודם העתק לזירה; אם היא עונה `ok:false` לא שולחים לאחרים.
5. **מספרים**: ה-SDK מעביר מספרים כ-float (`300.0`). `whole_numbers` מחזיר אותם ל-`int`.
6. **עמידות**: כל קריאת LLM עטופה ב-try; כשל → `rules.py`. שגיאה בטיפול בהודעה → עדיין עונים `ack`.

## הרצה מקומית
```powershell
.venv\Scripts\python tests\run_local.py
```
(בלי `ANTHROPIC_API_KEY` הסוכן עובד לפי הכללים, וזה מספיק לבדיקת הפרוטוקול.)

## פריסה ב-Vercel
1. הריפו ב-GitHub. ב-vercel.com: Add New Project ← ייבוא הריפו. Framework: Other.
2. Environment Variables:

   | משתנה | ערך |
   |---|---|
   | `AGENT_TOKEN` | סיסמה ארוכה שאת ממציאה (זה מה שמזינים בזירה) |
   | `ANTHROPIC_API_KEY` | המפתח ל-LLM |
   | `AGENT_NAME` | השם שיוצג בזירה |
   | `AGENT_CONFIG` | (רשות) תוכן `agent_config.json`, אם לא רוצים לחשוף אותו בריפו |
3. Deploy, ובדיקה: `https://<project>.vercel.app/.well-known/agent-card.json`.
4. בזירה: שם הסוכן, הכתובת `https://<project>.vercel.app`, וה-`AGENT_TOKEN`.

שינית משתנה סביבה? צריך Redeploy. מפתחות וסיסמאות לא נכנסים לקוד.
