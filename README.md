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

## 发布到 AgenTeam Hub

合入 `main` 后，CI（`.github/workflows/skills.yml`）把每个 Skill 打成确定性的 zip，用只存在于 CI 密钥里的 Ed25519 私钥签名，再上传到 Hub。成员的客户端从 Hub 安装和自动更新，安装前会再校验一次签名。版本号是该 Skill 目录最后一次提交的 `UTC 日期-提交号`，没改动的 Skill 不会产生新版本。

本地检查：

```bash
python3 -m unittest discover -s tools
python3 tools/skillpack.py pack --out /tmp/skills   # 校验并打包，不上传
```

首次启用需要在仓库 Settings 里配置（之前 CI 只校验、不上传）：

| 名称 | 类型 | 值 |
|---|---|---|
| `SKILLS_SIGNING_KEY` | Secret | 在自己电脑上运行 `python3 tools/generate_signing_key.py skills-2026` 输出的私钥 |
| `HUB_PUBLISH_TOKEN` | Secret | 服务器上 `hub-admin publisher-token create --note "AgenTeam-Skills CI"` 输出的 `pt_…` |
| `SKILLS_KEY_ID` | Variable | `skills-2026`（与生成密钥时一致） |
| `HUB_URL` | Variable | `https://你的 Hub 域名` |

同一条命令输出的公钥填到 Hub `config/hub.toml` 的 `[skills] trusted_keys`。

## 添加新 Skill

1. 新建 `skills/<名称>/SKILL.md`，frontmatter 的 `name` 与目录名一致，`description` 写清触发场景。
2. 脚本放在 `skills/<名称>/scripts/`，依赖写进 Skill 自己的 README。
3. 用户数据（如用途库、偏好）写到 `$AGENTEAM_SKILL_DATA_ROOT/<名称>/`，不要写进 Skill 目录——Skill 更新会整体替换安装目录。
4. 不提交密钥、个人信息或真实业务数据，示例一律用占位值。
5. 在上表登记，然后提交。
