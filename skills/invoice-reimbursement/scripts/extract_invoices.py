#!/usr/bin/env python3
"""批量提取文件夹内 PDF 发票的文本。

用法:
    python extract_invoices.py <发票文件夹> [--json]

输出每张发票的文件名、页数、全文（--json 时输出 JSON）。
依赖 pypdf（或 PyPDF2）。
"""
import argparse
import json
import sys
from pathlib import Path


def read_pdf(path: Path) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        try:
            from PyPDF2 import PdfReader
        except ImportError:
            sys.exit("需要 pypdf: pip install pypdf")
    reader = PdfReader(str(path))
    return "\n".join((page.extract_text() or "") for page in reader.pages)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("folder", help="发票所在文件夹")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args()

    folder = Path(args.folder)
    if not folder.is_dir():
        sys.exit(f"不是文件夹: {folder}")

    pdfs = sorted(p for p in folder.iterdir() if p.suffix.lower() == ".pdf")
    if not pdfs:
        sys.exit(f"没有找到 PDF: {folder}")

    records = []
    for pdf in pdfs:
        try:
            text = read_pdf(pdf)
        except Exception as exc:  # noqa: BLE001
            text = f"[提取失败] {exc}"
        records.append({"file": pdf.name, "text": text})

    if args.json:
        print(json.dumps(records, ensure_ascii=False, indent=2))
        return

    for rec in records:
        print("=" * 70)
        print(rec["file"])
        print("-" * 70)
        print(rec["text"].strip())
        print()


if __name__ == "__main__":
    main()
