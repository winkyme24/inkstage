"""Start the application with an isolated SQLite database for browser smoke tests."""

import asyncio
import os
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

import uvicorn
from alembic import command
from alembic.config import Config

from app.cli import execute, parser
from app.core.config import SERVER_DIR, Settings
from app.core.crypto import generate_master_key


def main() -> None:
    origin = os.environ["INKSTAGE_SMOKE_ORIGIN"]
    email = os.environ["INKSTAGE_SMOKE_EMAIL"]
    password = os.environ["INKSTAGE_SMOKE_PASSWORD"]
    address = urlsplit(origin)
    assert address.hostname == "127.0.0.1"
    assert address.port is not None

    # Prevent both the application and Alembic from loading deployment settings.
    Settings.model_config["env_file"] = None
    for name in tuple(os.environ):
        if name.startswith("INKSTAGE_"):
            del os.environ[name]

    with TemporaryDirectory(prefix="inkstage-web-smoke-") as data_dir:
        web_dir = SERVER_DIR.parent / "web" / "dist"
        if not (web_dir / "index.html").is_file():
            raise RuntimeError(
                "Build the web application before running the smoke tests."
            )

        os.environ.update(
            INKSTAGE_DATA_DIR=data_dir,
            INKSTAGE_WEB_DIR=str(web_dir),
            INKSTAGE_PUBLIC_URL=origin,
            INKSTAGE_MASTER_KEYS=generate_master_key(),
            INKSTAGE_ARGON2_TIME_COST="1",
            INKSTAGE_ARGON2_MEMORY_COST="8",
            INKSTAGE_ARGON2_PARALLELISM="1",
        )
        command.upgrade(Config(str(SERVER_DIR / "alembic.ini")), "head")
        args = parser().parse_args(["create-admin", "--email", email])
        asyncio.run(execute(args, Settings(), password))
        uvicorn.run(
            "app.main:app", host=address.hostname, port=address.port, access_log=False
        )


if __name__ == "__main__":
    main()
