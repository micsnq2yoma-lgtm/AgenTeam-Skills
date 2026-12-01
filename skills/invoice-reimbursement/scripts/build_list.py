#!/usr/bin/env python3
"""根据 items.json 生成 / 填写报销清单 docx。

两种模式:
  1) 基于既有模板克隆（保留表头、签字栏、页脚注意事项、字体）:
       python build_list.py --items items.json --template 报销清单-张三.docx \
                            --out 报销清单-张三-20261129.docx
  2) 没有模板时新建一张三列表格:
       python build_list.py --items items.json --out 清单.docx \
                            --name 张三 --工号 1234567890 --手机 13800138000

items.json:
{
  "header": {"name": "张三", "工号": "...", "手机": "..."},
  "items": [{"name": "便携式显示器16英寸2.5K", "amount": 877.00, "note": "订单号 xxx"}],
  "notes": "可选的页脚说明"
}

用途库:
  备注(用途) 列从 purposes.json 里选。--purpose 可写全称或别名；
  --list-purposes 查看已登记用途；--add-purpose 登记新用途（之后即可复用）。

模板模式的行定位规则：表格第 1 行为表头，第一列含「共计」的行为合计行，
二者之间的行都是明细行（不够会自动复制空行，多余会被清空）。
"""
import argparse
import json
import os
import shutil
import sys
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt

FONT = "微软雅黑"
SKILL_NAME = "invoice-reimbursement"
# Skill 目录里的 purposes.json 只是随 Skill 发布的示例；用户登记的用途存在
# AgenTeam 提供的个人数据目录里，Skill 更新（skill add --force）不会覆盖。
EXAMPLE_PURPOSES_FILE = Path(__file__).resolve().parent.parent / "purposes.json"
EXAMPLE_LABELS = {"会议差旅报销", "项目材料采购"}


def skill_data_dir() -> Path:
    """$AGENTEAM_SKILL_DATA_ROOT/<skill>；旧版 App 未注入时回退到 ~/.agenteam/skill-data。"""
    root = os.environ.get("AGENTEAM_SKILL_DATA_ROOT") or str(Path.home() / ".agenteam" / "skill-data")
    return Path(root) / SKILL_NAME


PURPOSES_FILE = skill_data_dir() / "purposes.json"


def _read_purposes(path: Path) -> list:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("purposes", [])
    return data


def load_purposes(path: Path = PURPOSES_FILE) -> list:
    """返回 [{"label":..., "aliases": [...]}, ...]

    读取顺序：个人数据目录 → Skill 自带示例。旧版本把用户登记的用途直接写在
    Skill 目录里；发现 Skill 目录的用途库与示例不同、而个人数据目录还没有时，
    先把它复制到个人数据目录，避免下次更新时丢失。
    """
    if path.exists():
        return _read_purposes(path)
    if not EXAMPLE_PURPOSES_FILE.exists():
        return []
    bundled = _read_purposes(EXAMPLE_PURPOSES_FILE)
    if path == PURPOSES_FILE and {p.get("label") for p in bundled} != EXAMPLE_LABELS:
        save_purposes(bundled, path)
    return bundled


def save_purposes(purposes: list, path: Path = PURPOSES_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "_comment": "报销用途库（个人数据，Skill 更新不会覆盖）。备注(用途) 列从这里选；"
                '新增用途用 build_list.py --add-purpose "..." 登记，或直接编辑本文件。',
                "purposes": purposes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def resolve_purpose(text: str, purposes: list):
    """按全称或别名匹配用途，返回 label；匹配不到返回 None。"""
    key = text.strip()
    for p in purposes:
        if key == p.get("label"):
            return p["label"]
        for alias in p.get("aliases", []):
            if key == alias or key in alias or alias in key:
                return p["label"]
    for p in purposes:
        label = p.get("label", "")
        if key and (key in label or label in key):
            return label
    return None


def add_purpose(text: str, purposes: list, added: str = "") -> tuple:
    """登记新用途，返回 (purposes, 是否新增)。"""
    label = text.strip()
    if not label:
        return purposes, False
    existing = resolve_purpose(label, purposes)
    if existing:
        return purposes, False
    purposes = list(purposes)
    purposes.append({"label": label, "added": added, "aliases": []})
    return purposes, True



def set_cell(cell, text: str, size: int = 10, bold: bool = False) -> None:
    """写入单元格并保持居中、统一字体（含中文 eastAsia）。"""
    for extra in cell.paragraphs[1:]:
        extra._element.getparent().remove(extra._element)
    para = cell.paragraphs[0]
    for run in list(para.runs):
        run._element.getparent().remove(run._element)
    run = para.add_run(text)
    run.font.name = FONT
    run.font.size = Pt(size)
    run.bold = bold
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        rfonts.set(qn(attr), FONT)
    para.alignment = WD_ALIGN_PARAGRAPH.CENTER


def format_amount(value: float, trim_zero: bool) -> str:
    if trim_zero and float(value).is_integer():
        return str(int(value))
    return f"{float(value):.2f}"


def find_total_row(table):
    for idx, row in enumerate(table.rows):
        if "共计" in row.cells[0].text.replace(" ", ""):
            return idx
    return None


def ensure_item_rows(table, total_idx: int, need: int) -> int:
    """保证表头与合计行之间有 need 行，不够就复制一行插入。返回新的合计行下标。"""
    have = max(0, total_idx - 1)
    while have < need:
        source = table.rows[total_idx - 1]._tr if total_idx > 1 else None
        if source is not None:
            new_tr = deepcopy(source)
        else:
            table.add_row()
            new_tr = table.rows[-1]._tr
        table.rows[total_idx]._tr.addprevious(new_tr)
        total_idx += 1
        have += 1
    return total_idx


def build_from_template(args, data):
    src = Path(args.template)
    out = Path(args.out)
    shutil.copyfile(src, out)
    doc = Document(str(out))
    if not doc.tables:
        sys.exit(f"模板里没有表格: {src}")
    table = doc.tables[0]

    total_idx = find_total_row(table)
    if total_idx is None:
        # 没有合计行：在末尾追加一行作为合计
        table.add_row()
        total_idx = len(table.rows) - 1

    total_idx = ensure_item_rows(table, total_idx, len(data["items"]))

    # 表头信息（仅在提供了参数时覆盖首段）
    header = data.get("header", {})
    if args.name or args.employee_id or args.phone:
        name = args.name or header.get("name", "")
        emp = args.employee_id or header.get("工号", "")
        phone = args.phone or header.get("手机", "")
        if doc.paragraphs:
            para = doc.paragraphs[0]
            for run in list(para.runs):
                run._element.getparent().remove(run._element)
            para.add_run(
                f"报销人：{name}        工号：{emp}     手机：{phone}"
            ).bold = True

    # 填明细
    for i, item in enumerate(data["items"]):
        row = table.rows[1 + i]
        amounts = row.cells[1]
        set_cell(row.cells[0], item["name"])
        set_cell(amounts, format_amount(item["amount"], args.trim_zero))
        set_cell(row.cells[2], item.get("note") or args.purpose_label)
        for cell in row.cells[3:]:
            set_cell(cell, "")

    # 清空多余行
    for i in range(len(data["items"]), total_idx - 1):
        for cell in table.rows[1 + i].cells:
            set_cell(cell, "")

    total = sum(float(it["amount"]) for it in data["items"])
    total_row = table.rows[total_idx]
    set_cell(total_row.cells[0], "共计：")
    set_cell(total_row.cells[1], format_amount(total, args.trim_zero))
    for cell in total_row.cells[2:]:
        set_cell(cell, "")

    if args.widths:
        widths = [Inches(float(w)) for w in args.widths.split(",")]
        grid = table._tbl.tblGrid
        for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
            gc.set(qn("w:w"), str(int(w.twips)))
        for row in table.rows:
            for cell, w in zip(row.cells, widths):
                cell.width = w

    doc.save(str(out))
    return total


def build_new(args, data):
    out = Path(args.out)
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(10.5)
    normal.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), FONT)

    header = data.get("header", {})
    name = args.name or header.get("name", "")
    emp = args.employee_id or header.get("工号", "")
    phone = args.phone or header.get("手机", "")
    para = doc.add_paragraph()
    run = para.add_run(f"报销人：{name}        工号：{emp}     手机：{phone}")
    run.bold = True
    run.font.size = Pt(12)
    doc.add_paragraph()

    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    for cell, title in zip(table.rows[0].cells, ["报销明细", "报销金额", "备注 (用途)"]):
        set_cell(cell, title, size=10.5)

    for item in data["items"]:
        row = table.add_row()
        set_cell(row.cells[0], item["name"])
        set_cell(row.cells[1], format_amount(item["amount"], args.trim_zero))
        set_cell(row.cells[2], item.get("note") or args.purpose_label)

    total = sum(float(it["amount"]) for it in data["items"])
    total_row = table.add_row()
    set_cell(total_row.cells[0], "共计：")
    set_cell(total_row.cells[1], format_amount(total, args.trim_zero))
    set_cell(total_row.cells[2], "")

    widths = [Inches(2.0), Inches(1.0), Inches(2.1)]
    grid = table._tbl.tblGrid
    for gc, w in zip(grid.findall(qn("w:gridCol")), widths):
        gc.set(qn("w:w"), str(int(w.twips)))
    for row in table.rows:
        for cell, w in zip(row.cells, widths):
            cell.width = w

    doc.add_paragraph()
    doc.add_paragraph("导师签字：")

    notes = args.notes or data.get("notes")
    if notes:
        doc.add_paragraph()
        p = doc.add_paragraph(notes)
        p.runs[0].font.size = Pt(9)

    doc.save(str(out))
    return total


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", help="items.json 路径")
    ap.add_argument("--out", help="输出 docx 路径")
    ap.add_argument("--template", help="既有清单模板 docx")
    ap.add_argument("--name", help="报销人")
    ap.add_argument("--工号", "--employee-id", dest="employee_id", help="工号")
    ap.add_argument("--手机", "--phone", dest="phone", help="手机号")
    ap.add_argument("--notes", help="页脚说明（新建模式）")
    ap.add_argument("--trim-zero", action="store_true", help="整数金额不补 .00")
    ap.add_argument("--widths", help="列宽英寸，逗号分隔，如 2.0,1.0,2.1,0.69")
    ap.add_argument("--purpose", help="备注(用途)，写用途库里的全称或别名")
    ap.add_argument("--list-purposes", action="store_true", help="列出已登记的用途后退出")
    ap.add_argument("--add-purpose", help='登记新用途，如 --add-purpose "XX项目材料"')
    ap.add_argument("--purposes-file", default=str(PURPOSES_FILE), help="用途库路径（默认在 AgenTeam 个人数据目录）")
    args = ap.parse_args()

    purposes_path = Path(args.purposes_file)
    purposes = load_purposes(purposes_path)

    if args.add_purpose:
        purposes, created = add_purpose(args.add_purpose, purposes)
        if created:
            save_purposes(purposes, purposes_path)
            print(f"已登记用途：{args.add_purpose}")
        else:
            print(f"用途已存在：{resolve_purpose(args.add_purpose, purposes)}")

    if args.list_purposes:
        if not purposes:
            print("用途库为空。")
        for i, p in enumerate(purposes, 1):
            aliases = "、".join(p.get("aliases", []))
            extra = f"（别名：{aliases}）" if aliases else ""
            print(f"{i}. {p['label']}{extra}")
        if not (args.items and args.out):
            return

    if not (args.items and args.out):
        if not args.add_purpose and not args.list_purposes:
            ap.error("需要 --items 和 --out（或用 --add-purpose / --list-purposes）")
        return

    args.purpose_label = ""
    if args.purpose:
        resolved = resolve_purpose(args.purpose, purposes)
        if resolved is None:
            print(
                f"[提醒] 用途「{args.purpose}」未在用途库登记，本次直接使用原文。"
                f'如需复用请加 --add-purpose "{args.purpose}"',
                file=sys.stderr,
            )
            resolved = args.purpose.strip()
        args.purpose_label = resolved

    data = json.loads(Path(args.items).read_text(encoding="utf-8"))
    if not data.get("items"):
        sys.exit("items.json 里没有 items")

    if args.template:
        total = build_from_template(args, data)
        mode = f"模板 {Path(args.template).name}"
    else:
        total = build_new(args, data)
        mode = "新建"


    print(f"[{mode}] 已生成 {args.out}，共 {len(data['items'])} 项，合计 {total:.2f}")


if __name__ == "__main__":
    main()
