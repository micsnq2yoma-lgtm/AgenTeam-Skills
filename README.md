# AgenTeam Skills

AgenTeam 团队共享的 Skill 仓库。每个 Skill 是 `skills/<名称>/` 下的一个目录，以 `SKILL.md` 为入口。

## 安装

```bash
agenteam skill add micsnq2yoma-lgtm/AgenTeam-Skills --skill <名称>
```

不加 `--skill` 会安装仓库里的全部 Skill；可先加 `--dry-run` 预览。已安装的 Skill 用同一条命令加 `--force` 更新。

## Skill 列表

| 名称 | 用途 |
|---|---|
| [`invoice-reimbursement`](skills/invoice-reimbursement/) | 整理发票与支付截图、统一命名、按清单归档，生成报销清单 Word 文档与无纸化报销邮件草稿 |

## 添加新 Skill

1. 新建 `skills/<名称>/SKILL.md`，frontmatter 的 `name` 与目录名一致，`description` 写清触发场景。
2. 脚本放在 `skills/<名称>/scripts/`，依赖写进 Skill 自己的 README。
3. 用户数据（如用途库、偏好）写到 `$AGENTEAM_SKILL_DATA_ROOT/<名称>/`，不要写进 Skill 目录——Skill 更新会整体替换安装目录。
4. 不提交密钥、个人信息或真实业务数据，示例一律用占位值。
5. 在上表登记，然后提交。
