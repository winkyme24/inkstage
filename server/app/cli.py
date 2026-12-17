import argparse
import asyncio
import getpass
import json
import sys
from collections.abc import Sequence
from typing import Never

from pydantic import TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core import audit
from app.core.config import Settings
from app.core.crypto import MasterKeyError, generate_master_key, master_keyring
from app.core.errors import AppError
from app.core.identity.local import (
    LocalStartupError,
    Password,
    prepare_owner,
    save_password,
)
from app.core.security import Passwords
from app.db.migrations.runner import (
    MigrationError,
    current_revisions,
    migration_plan,
    pending_migrations,
)
from app.db.session import make_engine, make_write_session_factory
from app.extensions.loader import ExtensionLoadError, discover_extensions
from app.services.credentials import rotate_master_keys


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse normally echoes rejected input, including accidental secrets.
        self.print_usage(sys.stderr)
        self.exit(2, "inkstage: invalid command arguments; use --help.\n")


def parser() -> argparse.ArgumentParser:
    result = SafeArgumentParser(prog="inkstage", allow_abbrev=False)
    commands = result.add_subparsers(dest="command", required=True)
    reset = commands.add_parser("reset-password", allow_abbrev=False)
    reset.add_argument("--password-stdin", action="store_true")
    commands.add_parser("generate-master-key", allow_abbrev=False)
    commands.add_parser("rotate-master-keys", allow_abbrev=False)
    commands.add_parser("openapi", allow_abbrev=False)
    commands.add_parser("migrate", allow_abbrev=False)
    return result


async def execute(
    args: argparse.Namespace, settings: Settings, password: str | None = None
) -> list[dict[str, object]]:
    settings.prepare_data_dir()
    assert settings.database_url is not None
    passwords = Passwords(settings)
    engine = make_engine(settings.database_url)
    output: list[dict[str, object]] = []
    try:
        if args.command == "reset-password":
            validated = TypeAdapter(Password).validate_python(password)
            password_hash = await passwords.hash(validated)
            async with make_write_session_factory(engine).begin() as session:
                owner = await prepare_owner(
                    session, settings.default_locale, create=False
                )
                await save_password(
                    session, owner, password_hash, "local.password_reset"
                )
                output = [{"id": str(owner.id), "status": "ok"}]
        elif args.command == "rotate-master-keys":
            async with make_write_session_factory(engine).begin() as session:
                keyring = master_keyring(settings.master_keys)
                output = [{"rotated": await rotate_master_keys(session, keyring)}]
                audit.record(
                    session,
                    None,
                    "credentials.master_keys_rotated",
                    "credential",
                    None,
                    {"fields": ["encrypted_key"]},
                )
    finally:
        await engine.dispose()
    return output


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "generate-master-key":
        print(generate_master_key())
        return 0
    if args.command == "openapi":
        # The checked-in web client uses the standalone core schema.
        env_file = Settings.model_config.get("env_file")
        Settings.model_config["env_file"] = None
        try:
            from app.main import create_app

            schema = create_app().openapi()
        finally:
            Settings.model_config["env_file"] = env_file
        print(json.dumps(schema, indent=2, sort_keys=True))
        return 0
    password = None
    if args.command == "reset-password":
        password = (
            sys.stdin.readline().rstrip("\r\n")
            if args.password_stdin
            else getpass.getpass("Password: ")
        )
    try:
        settings = Settings()
        if args.command == "migrate":
            plan = migration_plan(settings, discover_extensions())
            settings.prepare_data_dir()
            current = asyncio.run(current_revisions(settings, plan))
            for item in pending_migrations(plan, current):
                item.upgrade()
            return 0
        result = asyncio.run(execute(args, settings, password))
    except AppError as exc:
        print(f"Error: {exc.code}", file=sys.stderr)
        return 1
    except (
        MasterKeyError,
        ExtensionLoadError,
        MigrationError,
        LocalStartupError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except (ValidationError, ValueError):
        print("Error: invalid command input or configuration.", file=sys.stderr)
        return 1
    except SQLAlchemyError as exc:
        print(f"Database error: {type(exc).__name__}", file=sys.stderr)
        return 1
    for row in result:
        print(json.dumps(row, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
