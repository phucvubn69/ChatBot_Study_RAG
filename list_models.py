"""Liệt kê các mô hình Gemini khả dụng với API key hiện tại:  python list_models.py"""
import config

if not config.gemini_configured():
    raise SystemExit("Chưa cấu hình GEMINI_API_KEY trong file .env")

from google import genai

client = genai.Client(api_key=config.GEMINI_API_KEY)
print(f"Mô hình đang dùng (GEMINI_MODEL): {config.GEMINI_MODEL}\n")
for m in client.models.list():
    actions = getattr(m, "supported_actions", None) or []
    if not actions or "generateContent" in actions:
        print(f"- {m.name.replace('models/', '')}  ({getattr(m, 'display_name', '')})")
