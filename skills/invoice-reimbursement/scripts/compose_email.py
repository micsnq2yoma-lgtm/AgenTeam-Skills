#!/usr/bin/env python3
"""生成报销邮件：正文（.txt）+ 带附件的 .eml 草稿。

用法:
    python compose_email.py --items items.json --attach-dir <材料目录> \
        --purpose "项目材料采购" \
        --name 张三 --student-id 1234567890 --phone 13800138000 \
        --out <输出目录> [--eml] [--zip] [--to a@b --cc c@d]

--eml 生成可直接双击打开的草稿（收件人/抄送/正文/附件齐全，需人工点发送）。
--zip 额外把材料打成一个 zip。
"""
import argparse
import json
import sys
import zipfile
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

import os

EXAMPLE_MAIL_CFG = Path(__file__).resolve().parent.parent / "mail.json"


def personal_mail_cfg() -> Path:
    """个人邮件配置在 AgenTeam 个人数据目录里，Skill 更新不会覆盖。"""
    root = os.environ.get("AGENTEAM_SKILL_DATA_ROOT") or str(Path.home() / ".agenteam" / "skill-data")
    return Path(root) / "invoice-reimbursement" / "mail.json"


# 优先用个人配置（真实收件人、签名）；没有时才用 Skill 自带的占位示例。
MAIL_CFG = personal_mail_cfg() if personal_mail_cfg().exists() else EXAMPLE_MAIL_CFG

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def load_cfg(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def classify(path: Path) -> str:
    stem = path.stem
    ext = path.suffix.lower()
    if any(k in stem for k in ("行程单", "登机", "机票")):
        return "行程单 / 机票"
    if any(k in stem for k in ("会议通知", "邀请函")):
        return "会议通知"
    if any(k in stem for k in ("批件", "出国")):
        return "出国批件"
    # 支付凭证也可能存成 PDF（截图转存、支付宝回单），要在 pdf→发票 之前判断
    if any(k in stem for k in ("支付凭证", "支付截图", "付款凭证", "回单", "账单")):
        return "支付凭证"
    if ext in IMAGE_EXT:
        return "支付凭证截图"
    if ext == ".pdf":
        return "发票"
    if ext == ".docx":
        return "报销清单"
    return "其他材料"


def fmt_amount(v) -> str:
    return f"{float(v):.2f}"


def build_body(items, purpose, person, attachments, notes, cfg) -> str:
    total = sum(float(it["amount"]) for it in items)
    to_names = "、".join(n["name"] for n in person["to"]) if person["to"] else "老师"

    lines = [
        cfg.get("greeting", "{to_names}：").format(to_names=to_names),
        "",
        cfg.get("intro", "您好！我是 {name}（学号 {student_id}），现将「{purpose}」的报销材料发送给您，请查收。").format(
            name=person["name"], student_id=person["student_id"], purpose=purpose
        ),
        "",
        "一、费用清单",
    ]
    for i, it in enumerate(items, 1):
        extra = f"　订单号 {it['order']}" if it.get("order") else ""
        lines.append(f"{i}. {it['name']}　{fmt_amount(it['amount'])} 元{extra}")
    lines.append(f"合计：{fmt_amount(total)} 元")
    lines.append("")

    groups = {}
    for p in attachments:
        groups.setdefault(classify(p), []).append(p)
    order = ["发票", "支付凭证", "支付凭证截图", "行程单 / 机票", "会议通知", "出国批件", "报销清单", "其他材料"]
    lines.append(f"二、附件（共 {len(attachments)} 个文件）")
    for g in order:
        if g not in groups:
            continue
        lines.append(f"{g}（{len(groups[g])}）：")
        for p in groups[g]:
            lines.append(f"  - {p.name}")
    lines.append("")

    if notes:
        lines.append("三、说明")
        for i, note in enumerate(notes, 1):
            lines.append(f"{i}. {note}")
        lines.append("")

    lines.append(cfg.get("closing", "如有需要补充的材料，请随时告知。\n祝好！").format(**person))
    lines.append("")
    lines.append(
        cfg.get("signature", "{name}\n学号：{student_id}\n电话：{phone}").format(**person)
    )
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--items", required=True)
    ap.add_argument("--attach-dir", required=True, help="材料目录，自动收集 pdf/图片/docx")
    ap.add_argument("--purpose", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--student-id", required=True)
    ap.add_argument("--phone", default="")
    ap.add_argument("--date", default=date.today().strftime("%Y%m%d"))
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--to", nargs="*", help="收件人邮箱，覆盖 mail.json")
    ap.add_argument("--cc", nargs="*", help="抄送邮箱，覆盖 mail.json")
    ap.add_argument("--note", action="append", default=[], help="说明条目，可重复")
    ap.add_argument("--eml", action="store_true", help="同时生成 .eml 草稿")
    ap.add_argument("--zip", action="store_true", help="同时生成材料 zip")
    ap.add_argument("--mail-config", default=str(MAIL_CFG), help="邮件配置；默认先找个人数据目录里的 mail.json，再用 Skill 自带示例")
    args = ap.parse_args()

    cfg = load_cfg(Path(args.mail_config))
    to_list = [{"name": "", "address": a} for a in args.to] if args.to else cfg.get("to", [])
    cc_list = [{"name": "", "address": a} for a in args.cc] if args.cc else cfg.get("cc", [])

    data = json.loads(Path(args.items).read_text(encoding="utf-8"))
    items = data.get("items", [])
    if not items:
        sys.exit("items.json 里没有 items")

    notes = args.note or data.get("notes") or []
    person = {
        "name": args.name,
        "student_id": args.student_id,
        "phone": args.phone,
        "purpose": args.purpose,
        "to": to_list,
    }

    attach_dir = Path(args.attach_dir)
    attachments = sorted(
        p for p in attach_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".docx", ".xlsx"}
        and p.suffix.lower() != ".eml"
    )

    total = sum(float(it["amount"]) for it in items)
    subject = cfg.get("subject_template", "【报销】{name}｜{purpose}｜{count} 项 合计 {total} 元").format(
        name=args.name, purpose=args.purpose, count=len(items), total=fmt_amount(total)
    )
    body = build_body(items, args.purpose, person, attachments, notes, cfg)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"报销邮件-{args.name}-{args.date}"

    (out_dir / f"{stem}.txt").write_text(
        f"收件人: {', '.join(n['address'] for n in to_list)}\n"
        f"抄送: {', '.join(n['address'] for n in cc_list)}\n"
        f"主题: {subject}\n\n{body}\n",
        encoding="utf-8",
    )
    # 网页邮箱（163/QQ/网页版）用：只有正文，全选粘贴即可，没有表头干扰
    body_path = out_dir / f"报销邮件正文-{args.name}-{args.date}.txt"
    body_path.write_text(body + "\n", encoding="utf-8")
    print(f"已生成正文: {stem}.txt")
    print(f"已生成纯正文: {body_path.name}（网页邮箱复制粘贴用）")
    print(f"主题: {subject}")
    print(f"收件人: {', '.join(n['address'] for n in to_list) or '(未设置)'}")
    print(f"抄送: {', '.join(n['address'] for n in cc_list) or '(无)'}")
    print(f"附件: {len(attachments)} 个")

    if args.zip:
        zip_path = out_dir / f"报销材料-{args.name}-{args.date}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for p in attachments:
                z.write(p, p.name)
        print(f"已打包: {zip_path.name}")

    if args.eml:
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["To"] = ", ".join(formataddr((n["name"], n["address"])) if n["name"] else n["address"] for n in to_list)
        if cc_list:
            msg["Cc"] = ", ".join(formataddr((n["name"], n["address"])) if n["name"] else n["address"] for n in cc_list)
        msg.set_content(body)

        for p in attachments:
            ctype = "application/octet-stream"
            sub = p.suffix.lower()
            if sub == ".pdf":
                ctype, subtype = "application", "pdf"
            elif sub in IMAGE_EXT:
                ctype, subtype = "image", "jpeg" if sub in {".jpg", ".jpeg"} else sub[1:]
            elif sub == ".docx":
                ctype, subtype = "application", "vnd.openxmlformats-officedocument.wordprocessingml.document"
            elif sub == ".xlsx":
                ctype, subtype = "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                ctype, subtype = "application", "octet-stream"
            msg.add_attachment(
                p.read_bytes(), maintype=ctype, subtype=subtype, filename=p.name
            )
        eml_path = out_dir / f"{stem}.eml"
        eml_path.write_bytes(bytes(msg))
        print(f"已生成草稿: {eml_path.name}（双击用邮件客户端打开，确认后手动发送）")


if __name__ == "__main__":
    main()
