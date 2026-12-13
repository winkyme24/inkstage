"""Start the application with an isolated SQLite database for browser smoke tests."""

import asyncio
import os
import socket
import sys
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config

from app.cli import execute, parser
from app.core.config import SERVER_DIR, Settings
from app.core.crypto import generate_master_key
from tests.adoption_smoke_fixture import WorkbenchSmokeAdapter


class SmokeServer(uvicorn.Server):
    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets)
        if self.started:
            if "--setup" not in sys.argv:
                import_module("app.main").app.state.ai.adapters = {
                    "anthropic": WorkbenchSmokeAdapter(),
                }
            label = (
                "Inkstage setup smoke" if "--setup" in sys.argv else "Inkstage smoke"
            )
            print(
                f"{label} ready at {os.environ['INKSTAGE_PUBLIC_URL']}",
                flush=True,
            )


def main() -> None:
    setup = "--setup" in sys.argv
    if setup:
        token = os.environ["INKSTAGE_SETUP_SMOKE_TOKEN"]
    else:
        email = os.environ["INKSTAGE_SMOKE_EMAIL"]
        password = os.environ["INKSTAGE_SMOKE_PASSWORD"]

    # Prevent both the application and Alembic from loading deployment settings.
    Settings.model_config["env_file"] = None
    for name in tuple(os.environ):
        if name.startswith("INKSTAGE_"):
            del os.environ[name]

    with (
        TemporaryDirectory(prefix="inkstage-web-smoke-") as data_dir,
        socket.socket() as listener,
    ):
        # Keep the OS-assigned port reserved until Uvicorn takes the socket.
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
        web_dir = SERVER_DIR.parent / "web" / "dist"
        if not (web_dir / "index.html").is_file():
            raise RuntimeError(
                "Build the web application before running the smoke tests."
            )

        os.environ.update(
            INKSTAGE_DATA_DIR=data_dir,
            INKSTAGE_WEB_DIR=str(web_dir),
            INKSTAGE_PUBLIC_URL=f"http://{host}:{port}",
            INKSTAGE_MASTER_KEYS=generate_master_key(),
            INKSTAGE_ARGON2_TIME_COST="1",
            INKSTAGE_ARGON2_MEMORY_COST="8",
            INKSTAGE_ARGON2_PARALLELISM="1",
        )
        pricing = Path(data_dir) / "smoke-pricing.yaml"
        pricing.write_text(
            "anthropic:\n  sample:\n    token_in: '2'\n    token_out: '4'\n"
            "    token_cache_write: '3'\n    token_cache_read: '0.5'\n",
            encoding="utf-8",
        )
        os.environ["INKSTAGE_PRICING_FILE"] = str(pricing)
        if setup:
            os.environ["INKSTAGE_SETUP_TOKEN"] = token
            # Chromium mocks the compatible service at a loopback address.
            os.environ["INKSTAGE_ALLOW_PRIVATE_BASE_URLS"] = "true"
        command.upgrade(Config(str(SERVER_DIR / "alembic.ini")), "head")
        if not setup:
            args = parser().parse_args(["create-admin", "--email", email])
            asyncio.run(execute(args, Settings(), password))
            local, domain = email.split("@", 1)
            for suffix in (
                "adoption-en",
                "adoption-zh-cn",
                "arrange",
                "book",
                "help-cards",
                "scene-revise",
                "scene-runs-en",
                "scene-runs-zh-cn",
                "script",
            ):
                fixture_email = f"{local}+{suffix}@{domain}"
                fixture_args = parser().parse_args(
                    ["create-user", "--email", fixture_email, "--role", "user"]
                )
                asyncio.run(execute(fixture_args, Settings(), password))
        SmokeServer(uvicorn.Config("app.main:app", access_log=False)).run(
            sockets=[listener]
        )


if __name__ == "__main__":
    main()
