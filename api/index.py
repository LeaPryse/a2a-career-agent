"""נקודת הכניסה ל-Vercel: Vercel בונה כל קובץ ב-api/ כפונקציה, ו-vercel.json מפנה את כל הנתיבים לכאן.
האפליקציה עצמה ב-app.py בשורש."""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from app import app  # noqa: E402,F401
