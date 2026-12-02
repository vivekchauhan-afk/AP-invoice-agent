"""One-command launcher: python run.py  ->  http://127.0.0.1:8000/user  and  /admin

Hosting platforms (Hugging Face Spaces, Render, Railway...) tell the app which port to use with the PORT
environment variable; locally it uses APP_PORT from .env (default 8000).
"""

import importlib.util
import os
import sys

# Wrong-Python guard — runs before anything heavy is imported. If "python" is not the one the project's
# libraries were installed into (e.g. MSYS2's Python first on the PATH), explain how to start it instead of
# crashing with an ImportError deep inside a library.
_needed = ("uvicorn", "fastapi", "groq", "pdfplumber")
_missing = [m for m in _needed if importlib.util.find_spec(m) is None]
if _missing:
    print(
        f"\nThis 'python' ({sys.executable}, version {sys.version.split()[0]}) doesn't have the project's "
        f"libraries ({', '.join(_missing)} missing).\n"
        "Start the app with the Windows Python 3.10 instead:\n"
        "    py -3.10 run.py\n"
        "or double-click start.bat. (First time on a new machine: py -3.10 -m pip install -r requirements.txt)\n",
        flush=True,
    )
    sys.exit(1)

import socket  # noqa: E402

import uvicorn  # noqa: E402

from app.config import settings  # noqa: E402

# Windows terminals sometimes use an old code page; never crash on a non-ASCII character in a log line.
for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, ValueError):
        pass


def _port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def main() -> None:
    port = int(os.environ.get("PORT") or settings.app_port)
    host = settings.app_host
    shown = "127.0.0.1" if host in ("0.0.0.0", "") else host

    if not _port_is_free(host, port):
        print(f"\nPort {port} is already in use, so the app can't start.\n"
              f"  - Most likely the app is already running: just open http://{shown}:{port}/user\n"
              f"  - Or stop the old copy (PowerShell):\n"
              f"      Get-NetTCPConnection -LocalPort {port} | Select-Object -ExpandProperty OwningProcess -Unique "
              f"| ForEach-Object {{ Stop-Process -Id $_ -Force }}\n"
              f"    then run  python run.py  again.\n", flush=True)
        sys.exit(1)

    if not settings.groq_api_key:
        print("Note: GROQ_API_KEY is not set in .env, so invoices can't be read by the AI yet.", flush=True)

    print(f"AP Invoice Agent -> http://{shown}:{port}/user  (users)   http://{shown}:{port}/admin  (admin)", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        uvicorn.run(
            "app.main:app", host=host, port=port, reload=False,
            # behind a hosting proxy: trust X-Forwarded-* so HTTPS is detected (secure cookies) — see FORWARDED_ALLOW_IPS
            proxy_headers=True, forwarded_allow_ips=os.environ.get("FORWARDED_ALLOW_IPS", "127.0.0.1"),
        )
    except KeyboardInterrupt:
        pass
    print("Stopped.", flush=True)


if __name__ == "__main__":
    main()
