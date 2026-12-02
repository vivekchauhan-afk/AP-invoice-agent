"""Deploy (or update) the app on Hugging Face Spaces in one command.

    python -m pip install huggingface_hub
    python scripts/deploy_hf.py --space YOUR_HF_USERNAME/ap-invoice-agent

You need a free Hugging Face account and a *write* access token (https://huggingface.co/settings/tokens).
Paste it when asked, or set the HF_TOKEN environment variable.

What it does
  1. Creates the Space (Docker type) if it doesn't exist yet.
  2. Stores your secrets in the Space's *secret* settings, never as files:
       GROQ_API_KEY        from your .env (required)
       ADMIN_PASSWORD      from .env if you set one, otherwise you're asked. The published default is refused,
                           because the link will be public and anyone could log in as the admin.
       DEMO_CLERK_PASSWORD from .env (the demo user accounts); default is fine, they can't approve anything
       SESSION_SECRET      from .env, or a random one (keeps people signed in across restarts)
  3. Uploads the project (without .env, the local database, uploads, docs/ or node_modules).
Run it again any time to push your latest changes.
"""

from __future__ import annotations

import argparse
import getpass
import os
import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ADMIN_PASSWORD = "admin-demo-2026"

IGNORE = [
    ".env", ".env.*.local", ".git/*", ".vscode/*", "docs/*", "static/*",
    "data/*.db", "data/*.db-journal", "data/.session_secret",
    "uploads/*", "frontend/node_modules/*", "frontend/src/*",
    "__pycache__/*", "*/__pycache__/*", "*.pyc", ".pytest_cache/*",
]


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def space_url(repo_id: str) -> str:
    owner, name = repo_id.split("/", 1)
    return "https://" + re.sub(r"[^a-z0-9-]", "-", f"{owner}-{name}".lower()) + ".hf.space"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--space", required=True, help="YOUR_HF_USERNAME/space-name, e.g. priya/ap-invoice-agent")
    ap.add_argument("--private", action="store_true", help="make the Space private (interviewers then need access)")
    args = ap.parse_args()
    if "/" not in args.space:
        print("--space must look like  your-hf-username/ap-invoice-agent")
        return 2

    try:
        from huggingface_hub import HfApi
    except ImportError:
        print("Install the uploader first:  python -m pip install huggingface_hub")
        return 2

    env = read_env(ROOT / ".env")
    groq = env.get("GROQ_API_KEY", "")
    if not groq or groq.startswith("your_"):
        print("GROQ_API_KEY is missing from .env — add it first.")
        return 2

    admin_pw = env.get("ADMIN_PASSWORD", "")
    while not admin_pw or admin_pw == DEFAULT_ADMIN_PASSWORD or len(admin_pw) < 8:
        if admin_pw == DEFAULT_ADMIN_PASSWORD:
            print("The admin password is still the published default — the public link needs a private one.")
        admin_pw = getpass.getpass("Choose the admin password for the online app (min 8 characters): ").strip()

    token = os.environ.get("HF_TOKEN") or getpass.getpass("Hugging Face write token: ").strip()
    api = HfApi(token=token)
    who = api.whoami()["name"]
    print(f"Signed in to Hugging Face as {who}.")

    repo_id = args.space
    api.create_repo(repo_id, repo_type="space", space_sdk="docker", private=args.private, exist_ok=True)
    print(f"Space ready: https://huggingface.co/spaces/{repo_id}")

    space_secrets = {
        "GROQ_API_KEY": groq,
        "ADMIN_PASSWORD": admin_pw,
        "DEMO_CLERK_PASSWORD": env.get("DEMO_CLERK_PASSWORD") or "clerk-demo-2026",
        "SESSION_SECRET": env.get("SESSION_SECRET") or secrets.token_hex(32),
    }
    for key, value in space_secrets.items():
        api.add_space_secret(repo_id, key, value)
    for key in ("ADMIN_USERNAME", "ADMIN_DISPLAY_NAME", "GROQ_MODEL", "GROQ_REASONING_EFFORT"):
        if env.get(key):
            api.add_space_variable(repo_id, key, env[key])
    print("Secrets saved in the Space settings: " + ", ".join(space_secrets))

    print("Uploading the project (this takes a minute)…")
    api.upload_folder(folder_path=str(ROOT), repo_id=repo_id, repo_type="space", ignore_patterns=IGNORE,
                      commit_message="Deploy AP Invoice Agent")

    url = space_url(repo_id)
    print("\nDone. Hugging Face is now building the app (about 3–5 minutes the first time).")
    print(f"  Build log / Space page : https://huggingface.co/spaces/{repo_id}")
    print(f"  Link to share          : {url}/user   (users)")
    print(f"                           {url}/admin  (admin)")
    print("Share the *.hf.space link — it opens the app full-screen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
