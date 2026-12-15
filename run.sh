#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
[ -d venv ] || python3 -m venv venv
source venv/bin/activate
pip install -q -r requirements.txt
[ -f .env ] || cp .env.example .env
if grep -q "your_api_key_here" .env; then
  echo ">>> Hãy điền GEMINI_API_KEY vào file .env rồi chạy lại ./run.sh"; exit 0
fi
python app.py
