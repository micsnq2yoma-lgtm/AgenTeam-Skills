#!/usr/bin/env python3
"""Generate the Ed25519 key pair used to sign team Skill bundles.

Run this once on your own computer (never in CI logs or a chat):

    python3 tools/generate_signing_key.py skills-2026

It prints:
  * the PRIVATE seed  -> save as the AgenTeam-Skills repository secret
                         SKILLS_SIGNING_KEY, then clear your terminal;
  * the PUBLIC key    -> add to Hub `config/hub.toml` under [skills] trusted_keys
                         and to the client's pinned key list (public, safe to share).

Requires: pip install cryptography
"""

import base64
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> int:
    key_id = sys.argv[1] if len(sys.argv) > 1 else "skills-2026"
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(
        serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    print(f"key id: {key_id}")
    print()
    print("PRIVATE — GitHub secret SKILLS_SIGNING_KEY (do not share, do not commit):")
    print(base64.b64encode(seed).decode())
    print()
    print("PUBLIC — Hub [skills] trusted_keys and the client pin:")
    print(f'"{key_id}" = "{base64.b64encode(public).decode()}"')
    print()
    print(f"Also set the repository variable SKILLS_KEY_ID = {key_id}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
