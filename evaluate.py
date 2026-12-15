"""Đánh giá hệ thống RAG (báo cáo mục 3.4.2, 3.4.3): độ chính xác truy xuất, Abstain & độ trễ.

Cách dùng:
  python evaluate.py sample_docs/bo_cau_hoi.json
  python evaluate.py sample_docs/bo_cau_hoi.json --doc sample_docs/Gioi_thieu_RAG_mau.docx
  python evaluate.py sample_docs/bo_cau_hoi.json --doc sample_docs/Gioi_thieu_RAG_mau.docx --llm
  python evaluate.py sample_docs/bo_cau_hoi.json --min-score 0.80 --top-k 5

Định dạng file câu hỏi JSON:
  [{"question": "...", "keywords": ["từ khoá kỳ vọng"], "answerable": true}, ...]
  - answerable=true  : kỳ vọng truy xuất được đoạn chứa >= 1 từ khoá -> Hit
  - answerable=false : kỳ vọng hệ thống từ chối trả lời (Abstain)      -> Abstain đúng
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import tempfile
from typing import List

import config
from core.chatbot_service import ChatbotService, LLMError
from core.document_processor import DocumentProcessor
from core.rag_engine import RAGEngine


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Đánh giá độ chính xác truy xuất, tỷ lệ Abstain và tốc độ hệ thống RAG."
    )
    parser.add_argument(
        "questions_file",
        help="Đường dẫn file JSON chứa bộ câu hỏi đánh giá (ví dụ: sample_docs/bo_cau_hoi.json)",
    )
    parser.add_argument(
        "--doc",
        dest="docs",
        action="append",
        default=[],
        help="Nạp tài liệu PDF/DOCX vào chỉ mục tạm cô lập để đánh giá (có thể truyền nhiều lần).",
    )
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Gọi thêm Google Gemini API để đo thời gian sinh câu trả lời và kiểm tra trích dẫn.",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=config.TOP_K,
        help=f"Số đoạn Top-K truy xuất (mặc định: {config.TOP_K}).",
    )
    parser.add_argument(
        "--min-score",
        type=float,
        default=config.MIN_SCORE,
        help=f"Ngưỡng tương đồng tối thiểu MIN_SCORE (mặc định: {config.MIN_SCORE}).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not os.path.isfile(args.questions_file):
        raise SystemExit(f"Không tìm thấy file câu hỏi: {args.questions_file}")

    with open(args.questions_file, encoding="utf-8") as f:
        questions = json.load(f)

    temp_dir = None
    try:
        if args.docs:
            temp_dir = tempfile.mkdtemp(prefix="rag_eval_")
            rag = RAGEngine(
                index_path=os.path.join(temp_dir, "faiss_index.bin"),
                chunks_path=os.path.join(temp_dir, "chunks.pkl"),
            )
            service = ChatbotService(rag_engine=rag, processor=DocumentProcessor())
            for doc_path in args.docs:
                if not os.path.isfile(doc_path):
                    raise SystemExit(f"Không tìm thấy tài liệu: {doc_path}")
                info = service.ingest_document(doc_path, os.path.basename(doc_path))
                print(
                    f"[Nạp đánh giá] {info['filename']}: {info['chunk_count']} đoạn "
                    f"({info['page_count']} trang, {info['section_count']} mục)"
                )
        else:
            rag = RAGEngine()
            service = ChatbotService(rag_engine=rag, processor=DocumentProcessor())

        if rag.count_chunks() == 0:
            raise SystemExit(
                "Kho vector đang rỗng. Hãy truyền thêm --doc sample_docs/Gioi_thieu_RAG_mau.docx "
                "hoặc nạp tài liệu trước bằng `python main.py <file>`."
            )

        print(
            f"\nĐang đánh giá {len(questions)} câu hỏi "
            f"(top_k={args.top_k}, min_score={args.min_score}, llm={args.llm})...\n"
        )
        print(f"{'#':>2}  {'Kết quả':<12} {'Điểm':>6}  {'Truy xuất':>9}  Câu hỏi")
        print("-" * 80)

        hit = hit_total = abstain_ok = abstain_total = cited_ok = 0
        r_times: List[int] = []
        g_times: List[int] = []

        for i, q in enumerate(questions, start=1):
            try:
                res = service.ask(
                    q["question"],
                    use_llm=args.llm,
                    top_k=args.top_k,
                    min_score=args.min_score,
                )
            except LLMError as exc:
                print(f"{i:>2}  {'[LỖI LLM]':<12} {'-':>6}  {'-':>9}  {q['question']} -> {exc}")
                continue

            timing = res.get("timing") or {}
            ret_ms = timing.get("retrieval_ms")
            gen_ms = timing.get("generation_ms")
            if ret_ms is not None:
                r_times.append(int(ret_ms))
            if args.llm and gen_ms:
                g_times.append(int(gen_ms))

            if q.get("answerable", True):
                hit_total += 1
                blob = " ".join(s.get("text", "").lower() for s in res.get("sources", []))
                keywords = q.get("keywords", [])
                ok = bool(res.get("sources")) and (
                    not keywords or any(k.lower() in blob for k in keywords)
                )
                hit += int(ok)
                if args.llm and ok and "[nguồn" in (res.get("answer") or "").lower():
                    cited_ok += 1
                status = "HIT" if ok else "MISS"
            else:
                abstain_total += 1
                ok = bool(res.get("abstained"))
                abstain_ok += int(ok)
                status = "ABSTAIN OK" if ok else "FALSE ANS"

            best = (
                res["sources"][0]["score"]
                if res.get("sources")
                else float(res.get("best_score", 0.0))
            )
            ret_str = f"{ret_ms} ms" if ret_ms is not None else "-"
            print(f"{i:>2}  {status:<12} {best:>6.3f}  {ret_str:>9}  {q['question']}")

        print("\n================= TỔNG KẾT ĐÁNH GIÁ =================")
        if hit_total:
            print(f"Độ chính xác truy xuất (Hit rate)  : {hit}/{hit_total} = {hit / hit_total:.1%}")
        if abstain_total:
            print(
                f"Từ chối đúng câu ngoài tài liệu    : "
                f"{abstain_ok}/{abstain_total} = {abstain_ok / abstain_total:.1%}"
            )
        if args.llm and hit_total:
            print(f"Câu trả lời có trích dẫn [Nguồn i] : {cited_ok}/{hit_total} = {cited_ok / hit_total:.1%}")
        if r_times:
            print(
                f"Thời gian truy xuất trung bình     : {statistics.mean(r_times):.1f} ms "
                f"(max {max(r_times)} ms)"
            )
        if g_times:
            print(
                f"Thời gian sinh Gemini trung bình   : {statistics.mean(g_times) / 1000:.2f} s "
                f"(max {max(g_times) / 1000:.2f} s)"
            )
    finally:
        if temp_dir and os.path.isdir(temp_dir):
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
