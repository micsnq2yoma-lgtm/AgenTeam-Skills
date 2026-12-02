"""Tests for tools/skillpack.py. Run: python3 -m unittest discover -s tools"""

import base64
import hashlib
import io
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import skillpack  # noqa: E402


def write(path: Path, text: str, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(mode)


SKILL_MD = """---
name: demo
description: >
  First line of the description,
  second line.
metadata:
  owner: team
---
# Demo
"""


class FrontmatterTests(unittest.TestCase):
    def test_folded_block_and_nested_mapping(self):
        fm = skillpack.parse_frontmatter(SKILL_MD)
        self.assertEqual(fm["name"], "demo")
        self.assertEqual(fm["description"], "First line of the description, second line.")
        self.assertNotIn("owner", fm)

    def test_quoted_and_literal_values(self):
        fm = skillpack.parse_frontmatter('---\nname: "x"\ndescription: |\n  a\n  b\n---\n')
        self.assertEqual(fm, {"name": "x", "description": "a\nb"})

    def test_missing_frontmatter_is_an_error(self):
        with self.assertRaises(skillpack.SkillError):
            skillpack.parse_frontmatter("# no frontmatter\n")
        with self.assertRaises(skillpack.SkillError):
            skillpack.parse_frontmatter("---\nname: x\n")

    def test_real_skill_parses(self):
        name, description = skillpack.read_skill(skillpack.SKILLS_DIR / "invoice-reimbursement")
        self.assertEqual(name, "invoice-reimbursement")
        self.assertIn("发票", description)
        self.assertNotIn("\n", description)


class PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.skill = self.root / "demo"
        write(self.skill / "SKILL.md", SKILL_MD)
        write(self.skill / "scripts" / "run.py", "print('hi')\n", 0o755)
        write(self.skill / "scripts" / "__pycache__" / "run.cpython-312.pyc", "junk")
        write(self.skill / ".DS_Store", "junk")

    def tearDown(self):
        self.tmp.cleanup()

    def test_zip_is_deterministic_and_excludes_junk(self):
        a = skillpack.build_zip(self.skill)
        os.utime(self.skill / "SKILL.md", (1, 1))  # mtimes must not matter
        b = skillpack.build_zip(self.skill)
        self.assertEqual(a, b)
        with zipfile.ZipFile(io.BytesIO(a)) as zf:
            self.assertEqual(zf.namelist(), ["SKILL.md", "scripts/run.py"])
            info = zf.getinfo("scripts/run.py")
            self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
            self.assertEqual((info.external_attr >> 16) & 0o777, 0o755)
            self.assertEqual((zf.getinfo("SKILL.md").external_attr >> 16) & 0o777, 0o644)

    def test_content_change_changes_bytes(self):
        a = skillpack.build_zip(self.skill)
        write(self.skill / "scripts" / "run.py", "print('changed')\n", 0o755)
        self.assertNotEqual(a, skillpack.build_zip(self.skill))

    def test_limits_and_symlinks_are_enforced(self):
        big = self.skill / "big.bin"
        big.write_bytes(b"0" * (skillpack.MAX_FILE_BYTES + 1))
        with self.assertRaises(skillpack.SkillError):
            skillpack.build_zip(self.skill)
        big.unlink()
        (self.skill / "link").symlink_to(self.skill / "SKILL.md")
        with self.assertRaises(skillpack.SkillError):
            skillpack.build_zip(self.skill)

    def test_name_must_match_directory(self):
        write(self.root / "other" / "SKILL.md", SKILL_MD)
        with self.assertRaises(skillpack.SkillError):
            skillpack.read_skill(self.root / "other")

    def test_collect_uses_the_versioner(self):
        bundles = skillpack.collect(self.root, versioner=lambda d: ("20261202-abcdef0", "abcdef0" * 5 + "ab"))
        self.assertEqual([(b.name, b.version) for b in bundles], [("demo", "20261202-abcdef0")])
        self.assertEqual(bundles[0].sha256, hashlib.sha256(bundles[0].data).hexdigest())


class SignatureTests(unittest.TestCase):
    def test_signed_message_matches_the_hub_contract(self):
        self.assertEqual(
            skillpack.signed_message("a", "1", "ff"),
            b"agenteam-skill-bundle-v1\na\n1\nff\n",
        )

    def test_publish_request_verifies_with_the_public_key(self):
        seed = bytes(range(32))
        key = skillpack.load_signing_key(base64.b64encode(seed).decode())
        bundle = skillpack.Bundle("demo", "d", "20261202-abcdef0", "abcdef0", b"zip-bytes")
        body = skillpack.publish_request(bundle, key, "skills-2026")
        self.assertEqual(body["sha256"], hashlib.sha256(b"zip-bytes").hexdigest())
        self.assertEqual(base64.b64decode(body["bundle_base64"]), b"zip-bytes")
        key.public_key().verify(
            base64.b64decode(body["signature"]),
            skillpack.signed_message("demo", "20261202-abcdef0", body["sha256"]),
        )

    def test_bad_seed_is_rejected(self):
        for bad in ("not base64!", base64.b64encode(b"short").decode()):
            with self.assertRaises(skillpack.SkillError):
                skillpack.load_signing_key(bad)


class PublishConfigTests(unittest.TestCase):
    def test_hub_url_must_be_https_except_loopback(self):
        ok = ["https://hub.example.com", "http://127.0.0.1:8080", "http://localhost:1"]
        bad = ["http://hub.example.com", "ftp://x", "https://", "hub.example.com"]
        self.assertTrue(all(skillpack._allowed_hub_url(u) for u in ok))
        self.assertFalse(any(skillpack._allowed_hub_url(u) for u in bad))

    def test_publish_is_skipped_until_configured(self):
        saved = {k: os.environ.pop(k, None) for k in ("HUB_URL", "HUB_PUBLISH_TOKEN", "SKILLS_SIGNING_KEY", "SKILLS_KEY_ID")}
        try:
            self.assertEqual(skillpack.main(["publish"]), 0)
        finally:
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()
