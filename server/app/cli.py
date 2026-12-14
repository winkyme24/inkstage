import argparse
import asyncio
import getpass
import json
import sys
from collections.abc import Sequence
from typing import Never
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.core import audit
from app.core.config import Settings
from app.core.crypto import MasterKeyError, generate_master_key, master_keyring
from app.core.errors import AppError
from app.core.identity.routes import Email, Password, ProfileInput
from app.core.permissions import Role, load_policy
from app.core.security import Passwords
from app.db.migrations.runner import (
    MigrationError,
    current_revisions,
    migration_plan,
    pending_migrations,
)
from app.db.models.accounts import Status
from app.db.session import make_engine, make_write_session_factory
from app.extensions.loader import ExtensionLoadError, discover_extensions
from app.services.accounts import (
    create_account,
    find_user,
    reset_password,
    set_role,
    set_status,
)
from app.services.credentials import rotate_master_keys


class AccountInput(BaseModel):
    email: Email
    password: Password | None = None


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        # argparse normally echoes rejected input, including accidental secrets.
        self.print_usage(sys.stderr)
        self.exit(2, "inkstage: invalid command arguments; use --help.\n")


def parser() -> argparse.ArgumentParser:
    result = SafeArgumentParser(prog="inkstage", allow_abbrev=False)
    commands = result.add_subparsers(dest="command", required=True)
    for name in (
        "create-admin",
        "create-user",
        "set-role",
        "disable-user",
        "enable-user",
        "reset-password",
    ):
        command = commands.add_parser(name, allow_abbrev=False)
        command.add_argument("--email", required=True)
        if name in {"create-admin", "create-user", "reset-password"}:
            command.add_argument("--password-stdin", action="store_true")
        if name in {"create-user", "set-role"}:
            command.add_argument(
                "--role", required=True, choices=["super_admin", "operator", "user"]
            )
        if name == "create-user":
            command.add_argument("--display-name", default="")
    audit_command = commands.add_parser("audit", allow_abbrev=False)
    audit_commands = audit_command.add_subparsers(dest="audit_command", required=True)
    listing = audit_commands.add_parser("list", allow_abbrev=False)
    listing.add_argument("--limit", type=int, default=50)
    listing.add_argument("--before", type=UUID)
    commands.add_parser("generate-master-key", allow_abbrev=False)
    commands.add_parser("rotate-master-keys", allow_abbrev=False)
    commands.add_parser("openapi", allow_abbrev=False)
    commands.add_parser("migrate", allow_abbrev=False)
    return result


async def execute(
    args: argparse.Namespace, settings: Settings, password: str | None = None
) -> list[dict[str, object]]:
    load_policy(settings.policy_file)
    settings.prepare_data_dir()
    assert settings.database_url is not None
    passwords = Passwords(settings)
    engine = make_engine(settings.database_url)
    output: list[dict[str, object]] = []
    try:
        async with make_write_session_factory(engine).begin() as session:
            if args.command == "rotate-master-keys":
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
            elif args.command == "audit":
                if not 1 <= args.limit <= 1000:
                    raise ValueError("Audit limit must be between 1 and 1000")
                rows = await audit.list_entries(session, args.limit, args.before)
                output = [
                    {
                        "id": str(row.id),
                        "actor_id": str(row.actor_id) if row.actor_id else None,
                        "actor_role": row.actor_role,
                        "action": row.action,
                        "target_type": row.target_type,
                        "target_id": str(row.target_id) if row.target_id else None,
                        "details": row.details,
                        "created_at": row.created_at.isoformat(),
                    }
                    for row in rows
                ]
                audit.record(session, None, "audit.listed", "audit_log", None, {})
            else:
                data = AccountInput(email=args.email.strip().lower(), password=password)
                if args.command in {"create-admin", "create-user"}:
                    assert password is not None
                    profile = ProfileInput(
                        display_name=getattr(args, "display_name", "")
                    )
                    user = await create_account(
                        session,
                        passwords,
                        data.email,
                        password,
                        Role.ADMIN
                        if args.command == "create-admin"
                        else Role(args.role),
                        profile.display_name or "",
                        admin=args.command == "create-admin",
                        locale=settings.default_locale,
                    )
                else:
                    user = await find_user(session, data.email)
                    if args.command == "set-role":
                        await set_role(session, user, Role(args.role))
                    elif args.command in {"disable-user", "enable-user"}:
                        status = (
                            Status.DISABLED
                            if args.command == "disable-user"
                            else Status.ACTIVE
                        )
                        await set_status(session, user, status)
                    elif args.command == "reset-password":
                        assert password is not None
                        await reset_password(session, passwords, user, password)
                output = [{"id": str(user.id), "status": "ok"}]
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

            schema = create_app(include_extension_schema=False).openapi()
        finally:
            Settings.model_config["env_file"] = env_file
        print(json.dumps(schema, indent=2, sort_keys=True))
        return 0
    password = None
    if args.command in {"create-admin", "create-user", "reset-password"}:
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
    except (MasterKeyError, ExtensionLoadError, MigrationError) as exc:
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
