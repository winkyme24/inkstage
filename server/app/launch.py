"""Launch and maintain a local Inkstage installation."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
import warnings
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Never

from sqlalchemy.exc import SQLAlchemyError

from app.launch_files import write_private
from app.launch_messages import EntryNames, LaunchError, message, say, use_entry_names

if TYPE_CHECKING:
    from app.launch_config import LaunchConfig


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
    launch.add_argument("--empty", action="store_true")
    backup = commands.add_parser("backup", add_help=False, allow_abbrev=False)
    backup.add_argument("--to", type=Path, required=True)
    backup.add_argument("--include-key", action="store_true")
    recovery = commands.add_parser("restore", add_help=False, allow_abbrev=False)
    source = recovery.add_mutually_exclusive_group()
    source.add_argument("--from", dest="source", type=Path)
    source.add_argument("--folder", type=Path)
    commands.add_parser("reset-password", add_help=False, allow_abbrev=False)
    commands.add_parser("set-proxy", add_help=False, allow_abbrev=False)
    return parser.parse_args(argv)


def _backup(config: LaunchConfig, destination: Path, include_key: bool) -> None:
    from app.launch_backup import write_backup

    database = config.database
    if database is None:
        raise LaunchError("backup_postgres")
    if not database.is_file():
        raise LaunchError("backup_missing")
    copy = write_backup(database, destination.resolve(), kind="manual")
    if include_key:
        config.load_keys(create=False)
        say("backup_key")
        keys = config.settings.master_keys
        assert keys
        try:
            write_private(copy.with_suffix(".key"), (keys + "\n").encode("ascii"))
        except OSError:
            raise LaunchError("backup_failed", path=destination) from None


def _prompt_password() -> str:
    from pydantic import TypeAdapter, ValidationError

    from app.core.identity.routes import Password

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


def _set_proxy() -> None:
    from app.launch_config import save_outbound_proxy

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            address = getpass.getpass(message("proxy_prompt"))
    except (getpass.GetPassWarning, EOFError):
        raise LaunchError("proxy_terminal") from None
    saved = save_outbound_proxy(address)
    if saved is None:
        say("proxy_off")
    else:
        say("proxy_saved", address=saved)


async def _reset(config: LaunchConfig) -> None:
    from sqlalchemy import select

    from app.core.errors import AppError
    from app.core.permissions import Role
    from app.core.security import Passwords
    from app.db.models.accounts import User
    from app.db.session import (
        make_engine,
        make_session_factory,
        make_write_session_factory,
    )
    from app.services.accounts import reset_password

    settings = config.settings
    assert settings.database_url is not None
    if config.database is not None and not config.database.is_file():
        raise LaunchError("no_admin")
    engine = make_engine(settings.database_url)
    try:
        sessions = make_session_factory(engine)
        async with sessions() as session:
            admin = (
                await session.execute(
                    select(User.id, User.email).where(User.role == Role.ADMIN)
                )
            ).one_or_none()
        if admin is None:
            raise LaunchError("no_admin")
        admin_id, email = admin
        say("signin_email", email=email)
        password = await asyncio.to_thread(_prompt_password)
        async with make_write_session_factory(engine).begin() as session:
            target = await session.scalar(select(User).where(User.id == admin_id))
            if target is None:
                raise LaunchError("no_admin")
            await reset_password(session, Passwords(settings), target, password)
    except (AppError, SQLAlchemyError):
        raise LaunchError("reset_failed") from None
    finally:
        await engine.dispose()
    say("reset_ok")


def main(
    argv: Sequence[str] | None = None,
    *,
    build_id: str | None = None,
    entries: EntryNames | None = None,
) -> int:
    with use_entry_names(entries):
        return _main(argv, build_id)


def _main(argv: Sequence[str] | None, build_id: str | None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv in (["--help"], ["-h"]) or (
        len(argv) == 2
        and argv[0] in {"start", "backup", "restore", "reset-password", "set-proxy"}
        and argv[1] in {"--help", "-h"}
    ):
        say("help")
        return 0
    config = None
    try:
        passthrough = argv[:1] == ["cli"]
        args = None if passthrough else _parse(argv)
        if args is not None and args.command == "set-proxy":
            _set_proxy()
            return 0
        if args is not None and args.command == "start":
            say("boot")
        from app.launch_config import configure

        starting = args is not None and args.command == "start"
        config = configure(load_keys=passthrough, prepare_data=not starting)
        if args is not None and args.command == "start":
            from app.launch_server import start

            return start(config, args.no_browser, empty=args.empty, build_id=build_id)
        config.export()
        if args is None:
            from app import cli

            return cli.main(argv[1:])
        if args.command == "backup":
            _backup(config, args.to, args.include_key)
        elif args.command == "restore":
            from app.launch_restore import restore

            restore(config, args.source, args.folder)
        else:
            asyncio.run(_reset(config))
    except LaunchError as exc:
        say(exc.key, **exc.values)
        return 1
    except (OSError, KeyError, ValueError, SQLAlchemyError):
        if config is None:
            say("config_home")
        else:
            say("startup", path=config.settings.data_dir)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
