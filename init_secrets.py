import os, secrets
from pathlib import Path

os.umask(0o077)
Path("secrets").mkdir(exist_ok=True)
Path("secrets").chmod(0o700)
Path("roles.js").chmod(0o644)
Path("audit").mkdir(exist_ok=True)
Path("data").mkdir(exist_ok=True)
for role in ("admin", "reader", "writer"):
    p = Path("secrets") / role
    if not p.exists():
        p.write_text(secrets.token_hex(32))
    p.chmod(0o444)
