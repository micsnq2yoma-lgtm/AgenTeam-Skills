#!/usr/bin/env python3
"""把同一张报销清单上的发票、支付截图和清单本身归到一个文件夹。

用法:
    # 只看计划（默认 dry-run）
    python organize_batch.py --items items.json --source <发票目录> \
        --purpose "项目材料采购" [--list 报销清单-xxx.docx]

    # 真正执行
    python organize_batch.py ... --apply

    # 指定目标文件夹 / 改为复制而不是移动
    python organize_batch.py ... --dest "<目录>" --apply --copy

匹配规则：按文件名里的 `_{金额}` 后缀找发票和截图，金额相同的多个候选
再用物品名做相似度挑选。同一清单的所有文件都进同一个文件夹。
"""
import argparse
import json
import re
import shutil
import sys
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

FILE_EXT = {".pdf", ".jpg", ".jpeg", ".png", ".webp"}
AMOUNT_RE = re.compile(r"_(\d+(?:\.\d+)?)(_支付截图)?$")


def amount_variants(amount: float) -> set:
    """877.0 -> {'877', '877.00'}；376.83 -> {'376.83'}"""
    vals = {f"{amount:.2f}"}
    if float(amount).is_integer():
        vals.add(str(int(amount)))
    return vals


def score(item: dict, stem: str) -> float:
    """文件名与物品名的相似度，用于同金额多候选时挑选。"""
    label = item.get("file") or item.get("name") or ""
    return SequenceMatcher(None, label.lower(), stem.lower()).ratio()


def pick_files(source: Path, item: dict) -> list:
    amount = float(item["amount"])
    variants = amount_variants(amount)
    candidates = []
    for path in source.iterdir():
        if not path.is_file() or path.suffix.lower() not in FILE_EXT:
            continue
        m = AMOUNT_RE.search(path.stem)
        if not m or m.group(1) not in variants:
            continue
        candidates.append(path)

    if not candidates:
        return []
    if len({c.stem for c in candidates}) == 1:
        return candidates

    # 按「物品名 + 金额」的基名分组，挑最像的那一组
    groups = {}
    for c in candidates:
        base_m = AMOUNT_RE.search(c.stem)
        base = c.stem[: base_m.start()] if base_m else c.stem
        groups.setdefault(base, []).append(c)
    best = max(groups, key=lambda b: score(item, b))
    return groups[best]


def safe_name(text: str) -> str:
    return re.sub(r'[\\/:*?"<>|]+', "_", text).strip(" .")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True, help="items.json")
    ap.add_argument("--source", required=True, help="发票与截图所在目录")
    ap.add_argument("--dest", help="目标文件夹；省略时按 <用途>_<日期> 自动命名")
    ap.add_argument("--purpose", help="用途，用于自动生成目标文件夹名")
    ap.add_argument("--date", help="清单日期 YYYYMMDD，默认今天")
    ap.add_argument("--list", help="要一并归入的清单 docx")
    ap.add_argument("--apply", action="store_true", help="真正移动（默认只看计划）")
    ap.add_argument("--copy", action="store_true", help="复制而不是移动")
    ap.add_argument("--extra", nargs="*", default=[], help="额外要归入的文件")
    args = ap.parse_args()

    source = Path(args.source)
    if not source.is_dir():
        sys.exit(f"不是文件夹: {source}")

    data = json.loads(Path(args.items).read_text(encoding="utf-8"))
    items = data.get("items", [])
    if not items:
        sys.exit("items.json 里没有 items")

    purpose = args.purpose or data.get("purpose") or "未分类"
    day = args.date or date.today().strftime("%Y%m%d")
    dest = Path(args.dest) if args.dest else source / f"{safe_name(purpose)}_{day}"

    plan, missing = [], []
    for item in items:
        files = pick_files(source, item)
        if not files:
            missing.append(item)
            continue
        plan.extend(files)

    if args.list:
        list_path = Path(args.list)
        if list_path.exists():
            plan.append(list_path)
        else:
            print(f"[警告] 清单不存在: {list_path}", file=sys.stderr)

    for name in args.extra:
        p = Path(name)
        if p.exists():
            plan.append(p)
        else:
            print(f"[警告] 找不到: {p}", file=sys.stderr)

    # 去重并保持顺序
    seen, files = set(), []
    for p in plan:
        key = str(p.resolve())
        if key not in seen:
            seen.add(key)
            files.append(p)

    verb = "复制" if args.copy else "移动"
    print(f"目标文件夹: {dest}")
    print(f"{'计划' if not args.apply else '执行'}{verb} {len(files)} 个文件:")
    for p in files:
        print(f"  {p.name}")
    if missing:
        print("\n[警告] 以下条目没找到对应发票，未归档：")
        for item in missing:
            print(f"  - {item.get('name')} {item.get('amount')}")

    if not args.apply:
        print("\n（dry-run，未改动任何文件。加 --apply 执行）")
        return

    dest.mkdir(parents=True, exist_ok=True)
    moved = skipped = 0
    for p in files:
        target = dest / p.name
        if target.exists():
            print(f"  跳过（已存在）: {p.name}")
            skipped += 1
            continue
        if args.copy:
            shutil.copy2(p, target)
        else:
            shutil.move(str(p), str(target))
        moved += 1
    print(f"\n完成：{verb} {moved} 个，跳过 {skipped} 个 → {dest}")


if __name__ == "__main__":
    main()
