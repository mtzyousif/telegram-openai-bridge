"""Command line: setup, login, serve, doctor, demo.

Credentials are only ever asked for here, on the machine that will use them,
and are written to a .env file that git ignores.  Nothing is ever printed back.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import secrets
import socket
import sys
from pathlib import Path

from .config import ConfigError, Settings, parse_env_file

ENV_PATH = Path(".env")
SESSION_DIR = Path("data")


def _prompt(label: str, *, default: str = "", secret: bool = False) -> str:
    suffix = f" [{default}]" if default else ""
    while True:
        if secret:
            value = getpass.getpass(f"{label}{suffix}: ")
        else:
            value = input(f"{label}{suffix}: ")
        value = value.strip() or default
        if value:
            return value
        print("  (a value is required)")


def _write_env(values: dict[str, str], path: Path = ENV_PATH) -> Path:
    """Write .env atomically with 0600 so other users cannot read the secrets."""
    lines = [
        "# Written by `python -m tgbridge setup`.  Never commit this file.",
        "",
    ]
    for key, value in values.items():
        lines.append(f"{key}={value}")
    lines.append("")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    os.chmod(path, 0o600)
    return path


def cmd_setup(args: argparse.Namespace) -> int:
    print("Telegram bridge setup")
    print("Get api_id and api_hash at https://my.telegram.org -> API development tools.")
    print("They are stored in .env on this computer only, with 0600 permissions.\n")

    existing = parse_env_file(ENV_PATH.read_text()) if ENV_PATH.is_file() else {}
    api_id = _prompt("Telegram api_id", default=existing.get("TG_API_ID", ""))
    api_hash = _prompt("Telegram api_hash (hidden)", default=existing.get("TG_API_HASH", ""), secret=not existing.get("TG_API_HASH"))
    phone = _prompt("Phone number of that account (+201234567890)", default=existing.get("TG_PHONE", ""))
    bot = _prompt("Bot username", default=existing.get("TG_BOT", "instinct_telegram_bot")).lstrip("@")

    values = {
        "TG_API_ID": api_id,
        "TG_API_HASH": api_hash,
        "TG_PHONE": phone,
        "TG_BOT": bot,
        "HOST": existing.get("HOST", "127.0.0.1"),
        "PORT": existing.get("PORT", "8788"),
        "TG_TOKEN": existing.get("TG_TOKEN", ""),
        "ALLOWED_HOSTS": existing.get("ALLOWED_HOSTS", ""),
        "PROMPT_MODE": existing.get("PROMPT_MODE", "last"),
        "QUIET_GAP": existing.get("QUIET_GAP", "2.0"),
        "FIRST_REPLY_TIMEOUT": existing.get("FIRST_REPLY_TIMEOUT", "90"),
        "TOTAL_TIMEOUT": existing.get("TOTAL_TIMEOUT", "240"),
        "LOG_LEVEL": existing.get("LOG_LEVEL", "info"),
    }
    path = _write_env(values)
    print(f"\nSaved {path} (permissions 600).")

    if args.no_login:
        print("Skipping the Telegram login. Run `python -m tgbridge login` when ready.")
        return 0
    print("\nNow logging in. Telegram will send a code inside the Telegram app on that account.")
    return cmd_login(args)


def cmd_login(args: argparse.Namespace) -> int:
    settings = Settings.from_env(env_file=ENV_PATH)
    if settings.demo:
        print("TG_DEMO=1 is set, so there is nothing to log in to.")
        return 0
    try:
        settings.validate()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2

    from telethon import TelegramClient

    async def run() -> None:
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        client = TelegramClient(str(settings.session_path), settings.api_id, settings.api_hash)
        await client.start(phone=settings.phone or None)
        me = await client.get_me()
        print(f"Logged in as @{getattr(me, 'username', None) or me.id}.")
        print(f"Session file: {settings.session_path}.session  (git ignored, keep it private)")
        await client.disconnect()

    asyncio.run(run())
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .logsetup import setup_logging
    from .server import create_app

    try:
        settings = Settings.from_env(env_file=ENV_PATH)
        if args.demo:
            settings = settings.replace(demo=True)
        if args.port:
            settings = settings.replace(port=args.port)
        if args.host:
            settings = settings.replace(host=args.host)
        settings.validate()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        print("Run `python -m tgbridge setup` first, or `python -m tgbridge demo`.", file=sys.stderr)
        return 2

    setup_logging(settings.log_level, settings)
    print(f"Gateway: http://{settings.host}:{settings.port}/   (API base: /v1)")
    if settings.demo:
        print("Demo mode: replies are local, Telegram is not used.")
    if settings.token:
        print("Bearer token required for /v1 and /api.")
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level, access_log=True)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    args.demo = True
    return cmd_serve(args)


def cmd_doctor(args: argparse.Namespace) -> int:
    try:
        settings = Settings.from_env(env_file=ENV_PATH).replace(demo=args.demo)
        settings.validate()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        return 2
    for key, value in settings.public_summary().items():
        print(f"  {key}: {value}")
    session = Path(f"{settings.session_path}.session")
    print(f"  session file present: {session.exists()}")
    if not settings.demo and not session.exists():
        print("  -> run `python -m tgbridge login`")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        busy = sock.connect_ex((settings.host if settings.host != "0.0.0.0" else "127.0.0.1", settings.port)) == 0
    print(f"  port {settings.port} in use: {busy}")
    return 0


def cmd_token(args: argparse.Namespace) -> int:
    """Print a fresh random token the user can paste into .env themselves."""
    print(secrets.token_urlsafe(32))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="tgbridge", description="Telegram assistant bot as an OpenAI-compatible model.")
    sub = parser.add_subparsers(dest="command")

    setup = sub.add_parser("setup", help="ask for credentials locally and write .env")
    setup.add_argument("--no-login", action="store_true", help="write .env only, skip the Telegram login")
    setup.set_defaults(func=cmd_setup)

    login = sub.add_parser("login", help="log the Telegram session in once")
    login.set_defaults(func=cmd_login)

    serve = sub.add_parser("serve", help="start the gateway")
    serve.add_argument("--host", help="bind address (default from .env)")
    serve.add_argument("--port", type=int, help="port (default from .env)")
    serve.add_argument("--demo", action="store_true", help="no Telegram: local echo replies")
    serve.set_defaults(func=cmd_serve)

    demo = sub.add_parser("demo", help="shortcut for `serve --demo`")
    demo.add_argument("--host")
    demo.add_argument("--port", type=int)
    demo.set_defaults(func=cmd_demo)

    doctor = sub.add_parser("doctor", help="show the effective configuration, secrets masked")
    doctor.add_argument("--demo", action="store_true")
    doctor.set_defaults(func=cmd_doctor)

    token = sub.add_parser("token", help="print a new random bearer token")
    token.set_defaults(func=cmd_token)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 1
    return int(args.func(args))
