#!/usr/bin/env python3
"""Package, sign and publish team Skills to AgenTeam Hub.

Contract: AgenTeam-Protocol `hub-api/skills.openapi.yaml`.

* Each `skills/<name>/` directory becomes one deterministic zip: entries sorted,
  fixed timestamps and permissions, so the same source always yields the same
  bytes (Hub then treats a re-publish as a no-op).
* The version is `<UTC yyyymmdd>-<7-hex commit>` of the last commit that touched
  the Skill directory, so unrelated pushes do not create new versions.
* The signature is Ed25519 over
  `agenteam-skill-bundle-v1\\n<name>\\n<version>\\n<sha256>\\n`.
  The private key exists only as the SKILLS_SIGNING_KEY CI secret.

Commands:
  python3 tools/skillpack.py pack [--out DIR]   validate and build every Skill
  python3 tools/skillpack.py publish            build, sign and upload (CI)
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = REPO_ROOT / "skills"

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
KEY_ID_RE = re.compile(r"^[0-9A-Za-z._-]{1,64}$")
# Client package limits (src/server/skills/tarball-fetcher.ts SKILL_PACKAGE_LIMITS)
# and Hub's compressed bundle cap.
MAX_FILES = 2000
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_BUNDLE_BYTES = 10 * 1024 * 1024
MAX_DESCRIPTION = 1024
SIGNED_TAG = "agenteam-skill-bundle-v1"
EXCLUDED_NAMES = {".DS_Store", "Thumbs.db", "__pycache__", ".pytest_cache"}
EXCLUDED_SUFFIXES = (".pyc", ".pyo")
FIXED_DATE = (1980, 1, 1, 0, 0, 0)


class SkillError(Exception):
    pass


@dataclass(frozen=True)
class Bundle:
    name: str
    description: str
    version: str
    commit: str
    data: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


# ---------------------------------------------------------------- frontmatter


def parse_frontmatter(text: str) -> dict[str, str]:
    """Top-level scalar keys of the SKILL.md YAML frontmatter.

    Supports plain and quoted scalars and `>` / `|` block scalars, which is what
    Skill frontmatter uses; nested mappings (e.g. `metadata:`) are skipped.
    """
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise SkillError("SKILL.md must start with a '---' frontmatter block")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise SkillError("SKILL.md frontmatter is not closed with '---'") from None
    body = lines[1:end]
    out: dict[str, str] = {}
    i = 0
    while i < len(body):
        line = body[i]
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if not m:
            i += 1
            continue
        key, value = m.group(1), m.group(2).strip()
        i += 1
        if value[:1] in (">", "|"):
            block: list[str] = []
            while i < len(body) and (body[i].startswith((" ", "\t")) or not body[i].strip()):
                block.append(body[i].strip())
                i += 1
            while block and not block[-1]:
                block.pop()
            # `>` folds lines into one; `|` keeps them.
            sep = " " if value.startswith(">") else "\n"
            out[key] = sep.join(line for line in block if line or sep == "\n").strip()
            continue
        if value == "":
            # Nested mapping or empty value: skip its indented children.
            while i < len(body) and body[i].startswith((" ", "\t")):
                i += 1
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key] = value
    return out


# -------------------------------------------------------------------- packing


def _included(rel: Path) -> bool:
    return not any(part in EXCLUDED_NAMES or part.startswith(".git") for part in rel.parts) and not (
        rel.name.endswith(EXCLUDED_SUFFIXES)
    )


def skill_files(skill_dir: Path) -> list[Path]:
    files = []
    for p in skill_dir.rglob("*"):
        rel = p.relative_to(skill_dir)
        if p.is_symlink():
            raise SkillError(f"{skill_dir.name}: symlinks are not allowed ({rel})")
        if p.is_file() and _included(rel):
            files.append(rel)
    return sorted(files, key=lambda r: r.as_posix())


def build_zip(skill_dir: Path) -> bytes:
    files = skill_files(skill_dir)
    if not files:
        raise SkillError(f"{skill_dir.name}: no files")
    if len(files) > MAX_FILES:
        raise SkillError(f"{skill_dir.name}: {len(files)} files exceeds {MAX_FILES}")
    total = 0
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for rel in files:
            data = (skill_dir / rel).read_bytes()
            if len(data) > MAX_FILE_BYTES:
                raise SkillError(f"{skill_dir.name}: {rel} exceeds {MAX_FILE_BYTES} bytes")
            total += len(data)
            info = zipfile.ZipInfo(rel.as_posix(), date_time=FIXED_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3  # Unix, so the permission bits below are honoured
            mode = 0o755 if os.access(skill_dir / rel, os.X_OK) else 0o644
            info.external_attr = (0o100000 | mode) << 16
            zf.writestr(info, data, compresslevel=9)
    if total > MAX_TOTAL_BYTES:
        raise SkillError(f"{skill_dir.name}: {total} bytes exceeds {MAX_TOTAL_BYTES}")
    data = buf.getvalue()
    if len(data) > MAX_BUNDLE_BYTES:
        raise SkillError(f"{skill_dir.name}: zip is {len(data)} bytes, over {MAX_BUNDLE_BYTES}")
    return data


def read_skill(skill_dir: Path) -> tuple[str, str]:
    name = skill_dir.name
    if not NAME_RE.match(name):
        raise SkillError(f"{name}: directory name must match {NAME_RE.pattern}")
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        raise SkillError(f"{name}: missing SKILL.md")
    fm = parse_frontmatter(skill_md.read_text(encoding="utf-8"))
    if fm.get("name") != name:
        raise SkillError(f"{name}: frontmatter name {fm.get('name')!r} must equal the directory name")
    description = " ".join(fm.get("description", "").split())
    if not description:
        raise SkillError(f"{name}: frontmatter description is required")
    if len(description) > MAX_DESCRIPTION:
        raise SkillError(f"{name}: description is {len(description)} chars, max {MAX_DESCRIPTION}")
    return name, description


def git_version(skill_dir: Path) -> tuple[str, str]:
    """`(version, full commit)` of the last commit touching the Skill directory."""
    env = {**os.environ, "TZ": "UTC"}
    out = subprocess.run(
        ["git", "log", "-1", "--format=%H %cd", "--date=format-local:%Y%m%d", "--", str(skill_dir)],
        cwd=REPO_ROOT,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not out:
        raise SkillError(f"{skill_dir.name}: not committed yet")
    commit, day = out.split()
    return f"{day}-{commit[:7]}", commit


def collect(skills_dir: Path = SKILLS_DIR, versioner=git_version) -> list[Bundle]:
    bundles = []
    for d in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
        name, description = read_skill(d)
        version, commit = versioner(d)
        bundles.append(Bundle(name, description, version, commit, build_zip(d)))
    return bundles


# ------------------------------------------------------------ sign & publish


def signed_message(name: str, version: str, sha256: str) -> bytes:
    return f"{SIGNED_TAG}\n{name}\n{version}\n{sha256}\n".encode()


def load_signing_key(seed_b64: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    try:
        seed = base64.b64decode(seed_b64.strip(), validate=True)
    except ValueError:
        raise SkillError("SKILLS_SIGNING_KEY is not base64") from None
    if len(seed) != 32:
        raise SkillError("SKILLS_SIGNING_KEY must decode to a 32-byte Ed25519 seed")
    return Ed25519PrivateKey.from_private_bytes(seed)


def publish_request(bundle: Bundle, key, key_id: str) -> dict:
    sig = key.sign(signed_message(bundle.name, bundle.version, bundle.sha256))
    return {
        "name": bundle.name,
        "version": bundle.version,
        "description": bundle.description,
        "commit": bundle.commit,
        "sha256": bundle.sha256,
        "key_id": key_id,
        "signature": base64.b64encode(sig).decode(),
        "bundle_base64": base64.b64encode(bundle.data).decode(),
    }


def post(hub_url: str, token: str, body: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        hub_url.rstrip("/") + "/v1/publish/skills",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            payload = json.loads(e.read() or b"{}")
        except ValueError:
            payload = {}
        return e.code, payload


def _allowed_hub_url(url: str) -> bool:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        return True
    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")


# ------------------------------------------------------------------------ CLI


def cmd_pack(args) -> int:
    bundles = collect()
    out = Path(args.out) if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    for b in bundles:
        print(f"{b.name} {b.version} {len(b.data)} bytes sha256={b.sha256}")
        if out:
            (out / f"{b.name}-{b.version}.zip").write_bytes(b.data)
    return 0


def cmd_publish(_args) -> int:
    env = {k: os.environ.get(k, "").strip() for k in ("HUB_URL", "HUB_PUBLISH_TOKEN", "SKILLS_SIGNING_KEY", "SKILLS_KEY_ID")}
    missing = [k for k, v in env.items() if not v]
    if missing:
        print(f"::notice::Hub publishing is not configured yet (missing {', '.join(missing)}); skipped.")
        return 0
    if not KEY_ID_RE.match(env["SKILLS_KEY_ID"]):
        raise SkillError("SKILLS_KEY_ID must match " + KEY_ID_RE.pattern)
    if not _allowed_hub_url(env["HUB_URL"]):
        raise SkillError("HUB_URL must be an https:// URL (plain http only for localhost)")
    key = load_signing_key(env["SKILLS_SIGNING_KEY"])
    failed = False
    for b in collect():
        status, payload = post(env["HUB_URL"], env["HUB_PUBLISH_TOKEN"], publish_request(b, key, env["SKILLS_KEY_ID"]))
        if status == 201:
            print(f"published {b.name} {b.version}")
        elif status == 200:
            print(f"unchanged {b.name} {b.version}")
        else:
            failed = True
            code = payload.get("error", {}).get("code", "unknown")
            print(f"::error::{b.name} {b.version}: HTTP {status} {code}")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pack", help="validate and build every Skill")
    p.add_argument("--out", help="write zips to this directory")
    p.set_defaults(func=cmd_pack)
    p = sub.add_parser("publish", help="build, sign and upload every Skill to Hub (CI)")
    p.set_defaults(func=cmd_publish)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except SkillError as e:
        print(f"::error::{e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
