# invoice-reimbursement

AgenTeam 技能：整理发票与支付截图，统一命名，按清单归档，并自动生成报销清单 Word 文档。

## 能力

- 从一堆发票 PDF 中批量提取金额、订单号、开票日期
- 发票 ↔ 支付截图按订单号配对，缺凭证会明确报出来
- 统一重命名：`物品_金额.pdf` + `物品_金额_支付截图.jpg`
- 按模板生成 `报销清单-*.docx`，自动求和、保留表头/签字栏/注意事项
- 同一张清单的发票、截图、清单自动归到一个 `用途_日期` 文件夹
- 用途库可选、可扩展（`purposes.json`）
- 生成无纸化报销邮件：正文含费用清单、姓名学号，附件齐全，输出可直接打开的 `.eml` 草稿

## 安装

```bash
agenteam skill add micsnq2yoma-lgtm/AgenTeam-Skills --skill invoice-reimbursement
```

安装后如未启用：

```bash
agenteam skill enable invoice-reimbursement
```

更新到仓库最新版本：

```bash
agenteam skill add micsnq2yoma-lgtm/AgenTeam-Skills --skill invoice-reimbursement --force
```

新安装的 Skill 通常在新 Session 或应用重启后才完整加载。

> 自己登记的用途保存在 AgenTeam 个人数据目录（`~/.agenteam/skill-data/invoice-reimbursement/purposes.json`），用 `--force` 更新 Skill 不会覆盖。旧版本写在 Skill 目录里的用途，首次运行时会自动迁移过去。

## 依赖

- Python 3.9+
- `pip install python-docx pypdf`
- 可选：LibreOffice（docx → PDF 目检）

## 使用

直接说「帮我整理这个文件夹里的发票和支付截图，填报销清单」，或显式调用 `/invoice-reimbursement`。

脚本也可以单独用：

```bash
python scripts/extract_invoices.py <发票文件夹>
python scripts/build_list.py --items items.json --template 报销清单.docx \
  --out 报销清单-20260101.docx --purpose "项目材料"
python scripts/organize_batch.py --items items.json --source <目录> \
  --purpose "项目材料" --date 20260101 --apply
python scripts/compose_email.py --items items.json --attach-dir <批次目录> \
  --purpose "项目材料" --name 张三 --student-id 1234567890 \
  --out <批次目录> --eml
```

## 目录

```
invoice-reimbursement/
├── SKILL.md
├── purposes.json
├── mail.json
└── scripts/
    ├── extract_invoices.py
    ├── build_list.py
    ├── organize_batch.py
    └── compose_email.py
```
