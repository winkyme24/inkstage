"""Launch and maintain a local Inkstage installation."""

import argparse
import asyncio
import getpass
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import Never

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app import cli
from app.api.auth import Password
from app.core.errors import AppError
from app.core.permissions import Role
from app.core.security import Passwords
from app.db.models.accounts import User
from app.db.session import make_engine, make_session_factory
from app.launch_backup import write_backup
from app.launch_config import LaunchConfig, configure
from app.launch_files import write_private
from app.launch_messages import LaunchError, message, say
from app.launch_server import start
from app.services.accounts import reset_password


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise LaunchError("arguments")


def _parse(argv: Sequence[str]) -> argparse.Namespace:
    if not argv or argv[0] == "--no-browser":
        argv = ["start", *argv]
    parser = _Parser(add_help=False, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    launch = commands.add_parser("start", add_help=False, allow_abbrev=False)
    launch.add_argument("--no-browser", action="store_true")
    backup = commands.add_parser("backup", add_help=False, allow_abbrev=False)
    backup.add_argument("--to", type=Path, required=True)
    backup.add_argument("--include-key", action="store_true")
    commands.add_parser("reset-password", add_help=False, allow_abbrev=False)
    return parser.parse_args(argv)


def _backup(config: LaunchConfig, destination: Path, include_key: bool) -> None:
    database = config.database
    if database is None:
        raise LaunchError("backup_postgres")
    if not database.is_file():
        raise LaunchError("backup_missing")
    if include_key:
        say("backup_key")
    copy = write_backup(database, destination.resolve(), automatic=False)
    if include_key:
        keys = config.settings.master_keys
        assert keys
        try:
            write_private(copy.with_suffix(".key"), (keys + "\n").encode("ascii"))
        except OSError:
            raise LaunchError("backup_failed") from None


def _prompt_password() -> str:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass(message("password"))
    except (getpass.GetPassWarning, EOFError):
        raise LaunchError("password_terminal") from None
    try:
        return TypeAdapter(Password).validate_python(password)
    except ValidationError:
        raise LaunchError("password_invalid") from None


async def _reset(config: LaunchConfig) -> None:
    settings = config.settings
    assert settings.database_url is not None
    if config.database is not None and not config.database.is_file():
        raise LaunchError("no_admin")
    engine = make_engine(settings.database_url)
    try:
        sessions = make_session_factory(engine)
        async with sessions() as session:
            admin = await session.scalar(select(User.id).where(User.role == Role.ADMIN))
        if admin is None:
            raise LaunchError("no_admin")
        password = await asyncio.to_thread(_prompt_password)
        async with make_session_factory(engine, immediate=True).begin() as session:
            target = await session.scalar(select(User).where(User.id == admin))
            if target is None:
                raise LaunchError("no_admin")
            await reset_password(session, Passwords(settings), target, password)
    except (AppError, SQLAlchemyError):
        raise LaunchError("reset_failed") from None
    finally:
        await engine.dispose()
    say("reset_ok")


def main(argv: Sequence[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["--help"], ["-h"]) or (
        len(argv) == 2
        and argv[0] in {"start", "backup", "reset-password"}
        and argv[1] in {"--help", "-h"}
    ):
        say("help")
        return 0
    try:
        passthrough = argv[:1] == ["cli"]
        args = None if passthrough else _parse(argv)
        config = configure()
        if args is not None and args.command == "start":
            return start(config, args.no_browser)
        config.export()
        if args is None:
            return cli.main(argv[1:])
        if args.command == "backup":
            _backup(config, args.to, args.include_key)
        else:
            asyncio.run(_reset(config))
    except LaunchError as exc:
        say(exc.key, **exc.values)
        return 1
    except (OSError, KeyError, ValueError, SQLAlchemyError):
        say("startup")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
