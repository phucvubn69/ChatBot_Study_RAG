"""Giao diện Streamlit (phương án thay thế cho giao diện Flask) - chạy: streamlit run giaodien.py"""
import os

import streamlit as st

import config
from chatbot import LLMError, RAGChatbot

st.set_page_config(page_title="RAG Study Bot", page_icon="📚", layout="wide")


@st.cache_resource(show_spinner="Đang tải mô hình embedding...")
def get_bot() -> RAGChatbot:
    return RAGChatbot()


bot = get_bot()
st.session_state.setdefault("messages", [])
st.session_state.setdefault("processed", set())

# ------------------------------------------------------------------ sidebar
with st.sidebar:
    st.title("📚 RAG Study Bot")
    st.caption("Hỏi đáp tài liệu học tập · FAISS · SentenceTransformers · Gemini")
    if not config.gemini_configured():
        st.warning("Chưa cấu hình GEMINI_API_KEY trong file .env")

    files = st.file_uploader("Tải tài liệu (PDF, DOCX)", type=["pdf", "docx"], accept_multiple_files=True)
    for f in files or []:
        key = (f.name, f.size)
        if key in st.session_state["processed"]:
            continue
        path = os.path.join(config.UPLOAD_DIR, f.name)
        with open(path, "wb") as out:
            out.write(f.getbuffer())
        with st.spinner(f"Đang xử lý {f.name}..."):
            try:
                n = bot.add_document(path, f.name)
                st.success(f"✔ {f.name}: {n} đoạn")
                st.session_state["processed"].add(key)
            except Exception as exc:  # noqa: BLE001
                os.remove(path)
                st.error(f"✖ {f.name}: {exc}")

    st.subheader("Tài liệu đã nạp")
    docs = bot.list_documents()
    if not docs:
        st.caption("Chưa có tài liệu nào.")
    for d in docs:
        c1, c2 = st.columns([5, 1])
        c1.write(f"📄 {d['name']}  \n<small>{d['chunks']} đoạn</small>", unsafe_allow_html=True)
        if c2.button("✕", key=f"del_{d['name']}"):
            bot.delete_document(d["name"])
            st.session_state["processed"] = {k for k in st.session_state["processed"] if k[0] != d["name"]}
            st.rerun()
    if st.button("🗑 Xoá hội thoại"):
        st.session_state["messages"] = []
        st.rerun()

# ------------------------------------------------------------------ khung chat
st.header("Trợ lý hỏi đáp tài liệu")
for m in st.session_state["messages"]:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("sources"):
            with st.expander(f"📎 {len(m['sources'])} đoạn tài liệu được dùng"):
                for s in m["sources"]:
                    st.markdown(f"**[Nguồn {s['index']}] {s['source']}"
                                f"{' · trang ' + str(s['page']) if s.get('page') else ''}** — {s['score']*100:.1f}%")
                    st.caption(s["text"])

if q := st.chat_input("Nhập câu hỏi về tài liệu..."):
    history = [{"role": m["role"], "content": m["content"]} for m in st.session_state["messages"]]
    st.session_state["messages"].append({"role": "user", "content": q})
    with st.chat_message("user"):
        st.markdown(q)
    with st.chat_message("assistant"):
        with st.spinner("Đang tìm kiếm và tổng hợp câu trả lời..."):
            try:
                r = bot.ask(q, history)
                st.markdown(r["answer"])
                st.session_state["messages"].append(
                    {"role": "assistant", "content": r["answer"], "sources": r["sources"]})
                if r["sources"]:
                    with st.expander(f"📎 {len(r['sources'])} đoạn tài liệu được dùng"):
                        for s in r["sources"]:
                            st.markdown(f"**[Nguồn {s['index']}] {s['source']}"
                                        f"{' · trang ' + str(s['page']) if s.get('page') else ''}** — {s['score']*100:.1f}%")
                            st.caption(s["text"])
            except LLMError as exc:
                st.error(str(exc))
