# API_PDF_CHATBOT — RAG Study Bot (Chatbot Hỏi Đáp Tài Liệu Học Tập)

Hệ thống chatbot hỏi đáp tài liệu học tập (PDF, DOCX) ứng dụng kiến trúc **RAG (Retrieval-Augmented Generation)**, hỗ trợ quản lý tài khoản đa người dùng, lịch sử hội thoại lưu trữ Microsoft SQL Server (quản lý bằng SSMS), tìm kiếm ngữ nghĩa FAISS và sinh câu trả lời có trích dẫn nguồn chính xác bằng Google Gemini API.

- **Học phần:** IT6094 – Trí tuệ nhân tạo · Đại học Công nghiệp Hà Nội
- **Công nghệ cốt lõi:** Python 3.10+ · Flask · Microsoft SQL Server (`pyodbc`) · Werkzeug · LangChain (`langchain-text-splitters`) · SentenceTransformers (`multilingual-e5-small`) · FAISS (`faiss-cpu`) · Google Gemini API (`google-genai`) · PyPDF2 · python-docx · Vanilla HTML/CSS/JS

---

## 1. Tính năng chính

- **Tài khoản & Cô lập dữ liệu đa người dùng:** Đăng ký, đăng nhập, đăng xuất với mật khẩu băm bằng Werkzeug (`generate_password_hash` / `check_password_hash`) và cookie phiên an toàn (`HttpOnly`, `SameSite=Lax`). Tài liệu, thư mục upload, vector FAISS và lịch sử trò chuyện được cô lập nghiêm ngặt theo từng `user_id`.
- **Xử lý tài liệu học tập (PDF & DOCX):**
  - Trích xuất văn bản theo từng trang (PDF) và giữ cấu trúc phân cấp Heading/Bảng (DOCX).
  - Chuẩn hoá tiếng Việt (Unicode NFC), lọc dòng số trang và header/footer lặp lại.
  - Phát hiện và thông báo rõ lỗi: file hỏng, file mã hoá mật khẩu, file rỗng, PDF dạng ảnh/scan chưa có text.
  - Chia đoạn có gối lặp (`CHUNK_SIZE=1000`, `CHUNK_OVERLAP=200`) bằng `RecursiveCharacterTextSplitter`, lưu kèm metadata (`source`, `section`, `page`, `chunk_index`, `document_id`, `user_id`).
- **Truy xuất ngữ nghĩa (RAG Engine):** Nhúng văn bản tiếng Việt đa ngôn ngữ (`intfloat/multilingual-e5-small`), lưu và tìm kiếm Top-K theo cosine similarity trên FAISS `IndexFlatIP`, ghi đĩa nguyên tử (`faiss_index.bin` + `chunks.pkl`), hỗ trợ lọc theo tài liệu cụ thể và xoá tài liệu kèm tái tạo chỉ mục FAISS sạch sẽ.
- **Sinh câu trả lời & Kiểm soát ảo giác (Gemini LLM):**
  - Tích hợp SDK `google-genai` chính thức với cơ chế tự động thử lại (exponential backoff) và thông báo lỗi tiếng Việt thân thiện.
  - Ràng buộc trả lời bám sát ngữ cảnh truy xuất, trích dẫn rõ `[Nguồn i]` kèm tên file, mục và số trang.
  - Cơ chế **Abstain**: tự động từ chối trả lời (không gọi Gemini) khi không có đoạn nào vượt ngưỡng `MIN_SCORE`, hạn chế tối đa ảo giác.
  - Hỗ trợ hội thoại nhiều lượt (`MAX_HISTORY_TURNS`) và bộ nhớ đệm LRU tự động vô hiệu khi tài liệu thay đổi.
- **Giao diện Web học thuật (Operate Mode):**
  - Bố cục trực quan gồm: Đăng nhập/Đăng ký, **Tổng quan (Dashboard)** thống kê kho học liệu, **Quản lý tài liệu** (kéo thả nhiều file, lọc phạm vi tài liệu, xoá từng file/xoá tất cả), **Khung Chatbot trung tâm** (Markdown chống XSS, thẻ trích dẫn `[Nguồn i]` mở rộng kèm `% tương đồng`, thời gian xử lý) và **Sidebar Lịch sử hội thoại** responsive cho desktop/mobile.

---

## 2. Cấu trúc thư mục

```text
API_PDF_CHATBOT/
├── app.py                        # Flask application factory create_app() & điểm chạy web chính
├── config.py                     # Cấu hình tập trung đọc từ .env
├── .env.example                  # Mẫu biến môi trường (sao chép thành .env)
├── requirements.txt              # Danh sách thư viện Python
├── run.bat / run.sh              # Script khởi động nhanh trên Windows / Linux-macOS
├── core/
│   ├── database.py               # SQL Server schema & CRUD (users, documents, conversations, messages)
│   ├── document_processor.py     # Trích xuất PDF/DOCX, chuẩn hoá, phát hiện scan/lỗi, chunking
│   ├── rag_engine.py             # Embedder (SentenceTransformers), VectorStore (FAISS), Retriever, RAGEngine
│   └── chatbot_service.py        # GeminiClient (google-genai), Prompt, Citations, Abstain, LRU Cache
├── routes/
│   ├── auth_routes.py            # REST API /api/auth/*
│   ├── document_routes.py        # REST API /api/documents/*
│   └── chat_routes.py            # REST API /api/conversations/*, /api/chat, /api/dashboard/stats
├── templates/
│   └── index.html                # Giao diện SPA (Auth, Dashboard, Documents, Chat, History)
├── static/
│   ├── style.css                 # Thiết kế Operate mode, font tiếng Việt, responsive
│   └── script.js                 # Vanilla JS gọi REST API, hiển thị Markdown an toàn & citations
├── tests/
│   ├── test_database.py          # Unit test SQL Server & xác thực (dùng database tạm RAG_Test_*)
│   ├── test_document_processor.py# Unit test xử lý PDF/DOCX & chunking
│   ├── test_rag_engine.py        # Unit test FAISS, cô lập user & xoá tài liệu
│   ├── test_chatbot_service.py   # Unit test prompt, Abstain, cache & retry
│   └── test_api.py               # Integration & security tests qua Flask test_client
├── sample_docs/                  # Tài liệu mẫu & bộ câu hỏi đánh giá bo_cau_hoi.json
├── migrate_sqlite_to_mssql.py    # Chuyển dữ liệu cũ từ app.db (SQLite) sang SQL Server
├── chatbot.py                    # Facade tương thích ngược cho CLI & Streamlit
├── main.py                       # Giao diện dòng lệnh (CLI)
├── evaluate.py                   # Công cụ đánh giá Hit rate, Abstain & độ trễ
└── giaodien.py                   # Giao diện Streamlit tuỳ chọn
```

---

## 3. Hướng dẫn cài đặt & khởi chạy (Windows)

### Chuẩn bị SQL Server
1. Cài **SQL Server** (Express/Developer), **SSMS** và **ODBC Driver 17/18 for SQL Server**.
2. Mở `.env`, đặt `MSSQL_SERVER` giống ô *Server name* khi đăng nhập SSMS (mặc định `localhost\SQLEXPRESS`) và `MSSQL_DATABASE` (mặc định `RAG_PDF_Chatbot`).
3. Khi khởi động, ứng dụng tự tạo database và 4 bảng `users`, `documents`, `conversations`, `messages`. Mở SSMS → *Databases* → `RAG_PDF_Chatbot` để xem dữ liệu.
4. (Tuỳ chọn) Chuyển dữ liệu cũ từ `app.db`: `.\.venv\Scripts\python.exe migrate_sqlite_to_mssql.py`

### Cách 1: Khởi động nhanh bằng `run.bat`
1. Cài đặt **Python 3.12** và lấy API key tại: https://aistudio.google.com/apikey
2. Nhấp đúp vào `run.bat` trong thư mục `API_PDF_CHATBOT/`.
   - Script dùng `venv` hoặc `.venv` nếu phiên bản Python phù hợp. Khi cần, script tạo môi trường mới trên máy hiện tại, cài thư viện trong `requirements.txt` và tạo `.env` từ `.env.example`. Nếu `.venv` dùng phiên bản không phù hợp, môi trường mới có tên `.venv-local`.
   - Để bật hỏi đáp, mở `.env`, điền `GEMINI_API_KEY` rồi khởi động lại. Có thể mở giao diện và quản lý tài liệu trước khi cấu hình khóa.
3. Mở địa chỉ Flask in trong cửa sổ lệnh, mặc định là **http://localhost:5000**. Lần đầu lập chỉ mục sẽ tải mô hình `intfloat/multilingual-e5-small`.

### Cách 2: Chạy thủ công trên PowerShell / Terminal
```powershell
cd API_PDF_CHATBOT
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Mở file .env và điền GEMINI_API_KEY + SECRET_KEY
.\.venv\Scripts\python.exe app.py
```

### Các chế độ chạy bổ sung

Các lệnh Windows dưới đây dùng `.venv`. Nếu `run.bat` dùng `venv` hoặc `.venv-local`, hãy thay `.venv` trong lệnh bằng tên môi trường đó.
```powershell
# Giao diện dòng lệnh (CLI)
.\.venv\Scripts\python.exe main.py sample_docs\Gioi_thieu_RAG_mau.docx

# Giao diện Streamlit tuỳ chọn
.\.venv\Scripts\streamlit.exe run giaodien.py

# Liệt kê danh sách mô hình Gemini khả dụng
.\.venv\Scripts\python.exe list_models.py
```

---

## 4. Cấu hình biến môi trường (`.env`)

Xem đầy đủ mẫu tại [`.env.example`](.env.example):

| Biến | Mặc định | Mô tả |
|---|---|---|
| `GEMINI_API_KEY` | *(bắt buộc)* | Khoá API Google Gemini (lấy tại Google AI Studio) |
| `MSSQL_SERVER` | `localhost\SQLEXPRESS` | Tên SQL Server instance (giống *Server name* trong SSMS) |
| `MSSQL_DATABASE` | `RAG_PDF_Chatbot` | Tên database (tự tạo nếu chưa có) |
| `MSSQL_TRUSTED_CONNECTION` | `yes` | `yes` = Windows Authentication; `no` = SQL Authentication với `MSSQL_USER` / `MSSQL_PASSWORD` |
| `MSSQL_DRIVER` | *Tự chọn* | Tên ODBC driver, ví dụ `ODBC Driver 17 for SQL Server` |
| `MSSQL_CONNECTION_STRING` | *(trống)* | Chuỗi kết nối ODBC đầy đủ (không ghi `DATABASE=`), ghi đè các biến trên |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Tên mô hình Gemini dùng để sinh câu trả lời |
| `GEMINI_MAX_RETRIES` | `3` | Số lần thử lại khi Gemini gặp lỗi tạm thời/quota |
| `SECRET_KEY` | *Sinh ngẫu nhiên khi khởi động* | Đặt một khóa riêng và cố định trong `.env` để giữ phiên đăng nhập qua các lần khởi động |
| `EMBEDDING_MODEL` | `intfloat/multilingual-e5-small` | Mô hình SentenceTransformers hỗ trợ tiếng Việt |
| `CHUNK_SIZE` | `1000` | Độ dài tối đa mỗi đoạn văn bản (ký tự) |
| `CHUNK_OVERLAP` | `200` | Độ gối lặp giữa hai đoạn liền kề (ký tự) |
| `TOP_K` | `5` | Số đoạn ngữ cảnh tối đa đưa vào prompt |
| `MIN_SCORE` | `0.80` | Ngưỡng cosine similarity tối thiểu (hiệu chỉnh cho `multilingual-e5-small`); dưới ngưỡng -> Abstain |
| `MAX_UPLOAD_MB` | `50` | Dung lượng tải lên tối đa mỗi yêu cầu (MB) |
| `MAX_HISTORY_TURNS` | `4` | Số lượt hội thoại gần nhất gửi kèm để hiểu ngữ cảnh nối tiếp |
| `CACHE_SIZE` | `64` | Số câu trả lời độc lập lưu trong bộ nhớ đệm LRU |

---

## 5. Tổng quan REST API

| Nhóm | Endpoint | Chức năng |
|---|---|---|
| Hệ thống | `GET /`, `GET /api/health` | Trang ứng dụng web & trạng thái dịch vụ/Gemini |
| Xác thực | `POST /api/auth/register`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` | Đăng ký, đăng nhập, đăng xuất, lấy phiên hiện tại |
| Tài liệu | `GET /api/documents`, `POST /api/documents/upload`, `DELETE /api/documents/<id>`, `POST /api/documents/reset` | Liệt kê, tải lên PDF/DOCX, xoá tài liệu & cập nhật FAISS |
| Hội thoại & RAG | `GET/POST /api/conversations`, `GET/PATCH/DELETE /api/conversations/<id>`, `POST /api/chat` | Quản lý lịch sử trò chuyện & hỏi đáp RAG có trích dẫn |
| Thống kê | `GET /api/dashboard/stats` | Dữ liệu tổng quan cho Dashboard người dùng |

---

## 6. Kiểm thử & Đánh giá hiệu năng

### Chạy bộ kiểm thử tự động (`unittest` — không cần mạng/API key)
```powershell
cd API_PDF_CHATBOT
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

### Đánh giá độ chính xác truy xuất, tỷ lệ Abstain và độ trễ (Mục 3.4)
```powershell
# Đánh giá truy xuất độc lập với tài liệu mẫu (nhanh, không tốn quota Gemini)
.\.venv\Scripts\python.exe evaluate.py sample_docs\bo_cau_hoi.json --doc sample_docs\Gioi_thieu_RAG_mau.docx

# Đánh giá đầy đủ cả truy xuất + sinh câu trả lời bằng Gemini API
.\.venv\Scripts\python.exe evaluate.py sample_docs\bo_cau_hoi.json --doc sample_docs\Gioi_thieu_RAG_mau.docx --llm
```

---

## 7. Ánh xạ với báo cáo học phần

| Nội dung báo cáo | Thành phần triển khai |
|---|---|
| 1.2.3, 2.1.1, 2.1.2 – Tiền xử lý PDF/DOCX, phân cấp mục, chuẩn hoá & chunking | `core/document_processor.py` |
| 1.1.3, 1.2.5, 2.1.3, 2.2.2 – Embedding SentenceTransformers, FAISS & Retriever Top-K | `core/rag_engine.py` |
| 2.2.3, 2.2.4 – Tích hợp Google Gemini API, Prompt Template, trích dẫn & Abstain | `core/chatbot_service.py` |
| 1.3, 2.3, 3.2 – Kiến trúc Client–Server Flask, SQL Server đa người dùng & Web SPA | `app.py`, `core/database.py`, `routes/*`, `templates/`, `static/` |
| 3.4.1–3.4.3 – Kiểm thử đơn vị/tích hợp, đánh giá truy xuất, tối ưu cache & retry | `tests/*`, `evaluate.py`, `core/chatbot_service.py` |
