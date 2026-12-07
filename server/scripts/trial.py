"""Run the Inkstage outline trial against an API on this machine."""

import argparse
import asyncio
import json
import os
import re
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from getpass import getpass
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx

TRIAL_DIR = Path(__file__).resolve().parents[2] / "data" / "trial"
DEFAULT_URL = "http://127.0.0.1:8000"
COOKIE = "inkstage_session"
TOOLS = ("bridge", "justify", "ground_emotion", "enrich_cast")
ACTIVE = {"queued", "running"}
RATINGS = ("keep", "no", "wrong")
RATING_LINE = "Rating: [ ] keep  [ ] no  [ ] wrong"
RATING_PATTERN = re.compile(
    r"Rating: \[([ xX])\] keep  \[([ xX])\] no  \[([ xX])\] wrong"
)
RUN_FILENAME = re.compile(r"(\d+)-(bridge|justify|ground_emotion|enrich_cast)\.md")
OPTION_HEADING = re.compile(r"### Option (\d+)")
OUTLINE_LIMIT = 30_000


class TrialError(Exception):
    """An expected error that is safe to display without a traceback."""


def local_url(value: object) -> str:
    if not isinstance(value, str):
        raise TrialError("The local Inkstage URL must be a string.")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        loopback = host == "localhost" or (
            host is not None and ip_address(host).is_loopback
        )
    except ValueError:
        loopback = False
    if not loopback:
        raise TrialError("Use a local Inkstage URL on localhost or a loopback IP.")
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or port == 0
    ):
        raise TrialError("Use a local HTTP(S) origin without credentials or a path.")
    return f"{parsed.scheme}://{parsed.netloc}"


def uuid_text(value: Any) -> str:
    if not isinstance(value, str):
        raise TrialError("Expected an Inkstage ID.")
    try:
        return str(UUID(value))
    except ValueError:
        raise TrialError("Expected an Inkstage ID.") from None


def read_json(path: Path, *, default: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is not None:
            return default
        raise TrialError(
            f"{path.name} is missing. Run the setup command first."
        ) from None
    except (UnicodeError, ValueError):
        raise TrialError(f"{path.name} is not valid JSON.") from None
    if not isinstance(data, dict):
        raise TrialError(f"{path.name} must contain a JSON object.")
    return data


def replace_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        temp = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def read_outline(path: Path) -> str:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            text = stream.read(OUTLINE_LIMIT + 1)
    except UnicodeError:
        raise TrialError("The outline file must be UTF-8.") from None
    if len(text) > OUTLINE_LIMIT:
        raise TrialError("The outline file exceeds 30,000 characters.")
    if not text.strip():
        raise TrialError("The outline file is empty.")
    return text


def quoted(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


@dataclass(frozen=True)
class RunFile:
    tool: str
    project_id: str
    run_id: str
    known_cost: Decimal
    unknown_calls: int
    ratings: list[str]

    @classmethod
    def read(cls, path: Path) -> "RunFile":
        lines = path.read_text(encoding="utf-8").split("\n")
        if len(lines) < 7 or not lines[0].startswith("# "):
            raise TrialError("The run file header is invalid.")
        tool = lines[0][2:]
        if tool not in TOOLS:
            raise TrialError("The run file names an unknown tool.")
        prefixes = ("Project: ", "Run: ", "Known cost (USD): ", "Unknown-cost calls: ")
        if any(
            not line.startswith(prefix)
            for prefix, line in zip(prefixes, lines[1:5], strict=True)
        ):
            raise TrialError("The run file metadata is invalid.")
        project, run, cost, unknown = (
            line.removeprefix(prefix)
            for prefix, line in zip(prefixes, lines[1:5], strict=True)
        )
        if not re.fullmatch(r"\d+(?:\.\d{1,9})?", cost) or not re.fullmatch(
            r"\d+", unknown
        ):
            raise TrialError("The run file cost is invalid.")
        ratings: list[str] = []
        rating: str | None = None
        for line in lines[5:]:
            heading = OPTION_HEADING.fullmatch(line)
            if heading and int(heading[1]) == len(ratings) + 1:
                ratings.append("unrated")
                rating = None
            elif (
                ratings and rating is None and (match := RATING_PATTERN.fullmatch(line))
            ):
                ticks = [
                    label
                    for label, mark in zip(RATINGS, match.groups(), strict=True)
                    if mark.strip()
                ]
                ratings[-1] = ticks[0] if len(ticks) == 1 else "unrated"
                rating = ratings[-1]
        return cls(
            tool,
            uuid_text(project),
            uuid_text(run),
            Decimal(cost),
            int(unknown),
            ratings,
        )


@dataclass
class Totals:
    runs: int = 0
    known_cost: Decimal = Decimal(0)
    unknown_calls: int = 0
    ratings: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys((*RATINGS, "unrated"), 0)
    )

    def add(self, run: RunFile) -> None:
        self.runs += 1
        self.known_cost += run.known_cost
        self.unknown_calls += run.unknown_calls
        for rating in run.ratings:
            self.ratings[rating] += 1


def runs_dir(root: Path) -> Path:
    directory = root / "runs"
    if directory.resolve() != root.resolve() / "runs":
        raise TrialError("The trial runs directory must be inside data/trial.")
    return directory


def report(root: Path) -> None:
    totals: dict[str, Totals] = {}
    for path in sorted(runs_dir(root).glob("*.md")):
        if not RUN_FILENAME.fullmatch(path.name):
            continue
        if path.is_symlink():
            raise TrialError("Run files must be stored inside the trial directory.")
        run = RunFile.read(path)
        totals.setdefault(run.tool, Totals()).add(run)
    print(
        "| Tool | Runs | Options | Keep | No | Wrong | Unrated |"
        " Known cost (USD) | Unknown-cost calls |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for tool, row in sorted(totals.items()):
        cells = [
            tool,
            row.runs,
            sum(row.ratings.values()),
            *row.ratings.values(),
            format(row.known_cost, "f"),
            row.unknown_calls,
        ]
        print("| " + " | ".join(map(str, cells)) + " |")


def render_run(tool: str, run: dict[str, Any], titles: list[str]) -> str:
    lines = [
        f"# {tool}",
        f"Project: {uuid_text(run['project_id'])}",
        f"Run: {uuid_text(run['id'])}",
        f"Known cost (USD): {Decimal(run['known_cost_usd']):f}",
        f"Unknown-cost calls: {int(run['unknown_cost_calls'])}",
        "",
        f"Status: {run['status']}",
        f"Partial: {str(run['partial']).lower()}",
        f"Anchor: {', '.join(quoted(title) for title in titles) or 'Whole outline'}",
        "",
    ]
    if run.get("error_code"):
        lines.extend([f"Error code: {run['error_code']}", ""])
    number = 0
    for item in run["items"]:
        option = item["kind"] == "option"
        if option:
            number += 1
        lines.extend([f"### Option {number}" if option else f"### {item['kind']}", ""])
        # Indent the JSON so model text cannot become a heading or a rating line.
        lines.extend(
            f"    {line}"
            for line in json.dumps(item, indent=2, ensure_ascii=False).split("\n")
        )
        if option:
            lines.extend(["", RATING_LINE, "Note:"])
        lines.append("")
    return "\n".join(lines) + "\n"


def write_run(root: Path, tool: str, text: str) -> Path:
    directory = runs_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    number = 1 + max(
        (
            int(match[1])
            for file in directory.iterdir()
            if (match := RUN_FILENAME.fullmatch(file.name))
        ),
        default=0,
    )
    while True:
        path = directory / f"{number:02d}-{tool}.md"
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            number += 1
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
        return path


class Trial:
    def __init__(
        self,
        root: Path,
        client: httpx.AsyncClient,
        url: str,
        config: dict[str, Any],
        *,
        poll_interval: float = 2,
    ) -> None:
        self.root = root
        self.client = client
        self.url = url
        self.config = config
        self.poll_interval = poll_interval

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.client.request(method, path, **kwargs)
        if not response.is_success:
            try:
                error = response.json()["error"]
                code, message = error["code"], error["message"]
            except (ValueError, KeyError, TypeError):
                raise TrialError(
                    f"Inkstage returned HTTP {response.status_code}."
                ) from None
            raise TrialError(f"{code}: {message}")
        return response.json() if response.content else None

    async def login(self, email: str, password: str) -> None:
        await self.request(
            "POST", "/api/auth/login", json={"email": email, "password": password}
        )
        cookie = next(
            (cookie for cookie in self.client.cookies.jar if cookie.name == COOKIE),
            None,
        )
        if cookie is None or cookie.value is None:
            raise TrialError("Inkstage did not return a session cookie.")
        if cookie.secure and urlsplit(self.url).scheme != "https":
            raise TrialError(
                "Use HTTPS or configure the local HTTP server with "
                "INKSTAGE_COOKIE_SECURE=false."
            )
        if (self.config.get("url"), self.config.get("email")) != (self.url, email):
            self.config.pop("project_id", None)
        self.config.update(url=self.url, email=email)
        replace_json(
            self.root / "session",
            {"url": self.url, "email": email, "cookie": cookie.value},
        )
        self.save_config()

    def restore_session(self) -> None:
        path = self.root / "session"
        if not path.exists():
            raise TrialError("Run login first.")
        session = read_json(path)
        cookie = session.get("cookie")
        if (
            session.get("url") != self.url
            or session.get("email") != self.config.get("email")
            or not isinstance(cookie, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie)
        ):
            raise TrialError(
                "The saved session belongs to a different server or account. "
                "Run login again."
            )
        self.client.cookies.set(COOKIE, cookie)

    def save_config(self) -> None:
        replace_json(self.root / "config.json", self.config)

    def project_id(self) -> str:
        if not self.config.get("project_id"):
            raise TrialError("Import an outline first.")
        return uuid_text(self.config["project_id"])

    async def run(
        self, project: str, tool: str, anchor: dict[str, Any], inputs: dict[str, Any]
    ) -> dict[str, Any]:
        prefix = f"/api/projects/{project}/assist/runs"
        start = asyncio.create_task(
            self.request(
                "POST",
                prefix,
                json={"tool": tool, "anchor": anchor, "input": inputs},
            )
        )
        path = None
        try:
            current = await asyncio.shield(start)
            path = f"{prefix}/{uuid_text(current['id'])}"
            while current["status"] in ACTIVE:
                await asyncio.sleep(self.poll_interval)
                current = await self.request("GET", path)
            if not isinstance(current, dict):
                raise TrialError("Inkstage returned an invalid run.")
            return current
        except asyncio.CancelledError:
            # The run may have been queued just as the interrupt arrived.
            with suppress(TrialError, httpx.HTTPError):
                if path is None:
                    current = await start
                    path = f"{prefix}/{uuid_text(current['id'])}"
                await self.request("POST", f"{path}/cancel")
            raise

    async def adopt(self, project: str, run: dict[str, Any], option: int) -> None:
        options = [item for item in run["items"] if item["kind"] == "option"]
        if run["status"] != "succeeded" or not 1 <= option <= len(options):
            raise TrialError("That option is unavailable for adoption.")
        item = options[option - 1]
        content = item["content"]
        await self.request(
            "POST",
            f"/api/projects/{project}/assist/runs/{uuid_text(run['id'])}/items/{uuid_text(item['id'])}/adopt",
            json={
                "nodes": content["nodes"],
                **({"cards": content["cards"]} if "cards" in content else {}),
            },
        )

    async def import_outline(self, path: Path, name: str | None, language: str) -> None:
        text = read_outline(path)
        project = await self.request(
            "POST",
            "/api/projects",
            json={"name": name or path.stem, "writing_language": language},
        )
        identifier = uuid_text(project["id"])
        run = await self.run(identifier, "import_outline", {}, {"text": text})
        if run["status"] != "succeeded":
            code = run.get("error_code") or run["status"]
            raise TrialError(
                f"Import {code}. Project {identifier}, run {uuid_text(run['id'])}."
            )
        await self.adopt(identifier, run, 1)
        self.config["project_id"] = identifier
        self.save_config()
        print(identifier)

    async def tree(self) -> None:
        project = self.project_id()
        tree = await self.request("GET", f"/api/projects/{project}/outline/nodes")
        index: dict[str, Any] = {}

        def show(node: dict[str, Any], depth: int = 0) -> None:
            number = f"#{len(index) + 1}"
            title = node["title"]
            index[number] = {
                "id": uuid_text(node["id"]),
                "title": title,
                "parent_id": node["parent_id"],
            }
            pin = ", pinned" if node["pinned"] else ""
            state = node["state"]
            placement = ", unplaced" if node["position"] is None else ""
            print(f"{'  ' * depth}{number} [{state}{pin}{placement}] {quoted(title)}")
            for child in node["children"]:
                show(child, depth + 1)

        for node in tree["tree"] + tree["unplaced"]:
            show(node)
        replace_json(self.root / "nodes.json", {"project_id": project, "nodes": index})

    async def assist(self, args: argparse.Namespace) -> None:
        project = self.project_id()
        tool = args.command
        anchor: dict[str, Any] = {}
        titles = []
        if tool != "enrich_cast":
            index = read_json(self.root / "nodes.json", default={})
            if index.get("project_id") != project:
                raise TrialError("Run tree first to generate numbers for this project.")
            nodes = index["nodes"]
            numbers = [args.start, args.end] if tool == "bridge" else [args.node]
            if any(number not in nodes for number in numbers):
                raise TrialError(
                    "Unknown node number. Run tree and quote numbers such as '#1'."
                )
            selected = [nodes[number] for number in numbers]
            titles = [node["title"] for node in selected]
            if tool == "bridge":
                left, right = selected
                if left["parent_id"] != right["parent_id"]:
                    raise TrialError("Choose two bridge ends under the same parent.")
                anchor = {
                    "parent_id": left["parent_id"],
                    "after_id": left["id"],
                    "before_id": right["id"],
                }
            else:
                anchor = {"node_id": selected[0]["id"]}
        if tool == "justify":
            inputs = {"need": args.need}
        else:
            inputs = {"note": args.note} if args.note is not None else {}
        run = await self.run(project, tool, anchor, inputs)
        print(write_run(self.root, tool, render_run(tool, run, titles)))

    async def adopt_file(self, path: Path, option: int) -> None:
        directory = runs_dir(self.root).resolve()
        if path.parent == Path("."):
            path = directory / path.name
        if (
            path.is_symlink()
            or path.resolve().parent != directory
            or not RUN_FILENAME.fullmatch(path.name)
        ):
            raise TrialError("Choose a run file inside data/trial/runs.")
        record = RunFile.read(path)
        run = await self.request(
            "GET", f"/api/projects/{record.project_id}/assist/runs/{record.run_id}"
        )
        if run["tool"] != record.tool:
            raise TrialError("The run file does not match the Inkstage run.")
        await self.adopt(record.project_id, run, option)
        print(record.run_id)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description=__doc__,
        epilog=(
            "Quote node numbers, for example '#1'. "
            "For a trial that keeps manuscripts on this machine, "
            "use a local model configured in Inkstage as well."
        ),
    )
    commands = result.add_subparsers(dest="command", required=True)
    commands.add_parser("login").add_argument(
        "--url", help=f"Local API origin (default {DEFAULT_URL})"
    )
    imported = commands.add_parser("import")
    imported.add_argument("file", type=Path)
    imported.add_argument("--name")
    imported.add_argument(
        "--language", default="zh-Hans", help="Writing language (default zh-Hans)"
    )
    commands.add_parser("tree")
    bridge = commands.add_parser("bridge")
    bridge.add_argument("start")
    bridge.add_argument("end")
    bridge.add_argument("--note")
    justify = commands.add_parser("justify")
    justify.add_argument("node")
    justify.add_argument("--need", required=True)
    emotion = commands.add_parser("ground_emotion")
    emotion.add_argument("node")
    emotion.add_argument("--note")
    commands.add_parser("enrich_cast").add_argument("--note")
    commands.add_parser("report")
    adopt = commands.add_parser("adopt")
    adopt.add_argument("run_file", type=Path)
    adopt.add_argument("option", type=int)
    return result


def login_details(config: dict[str, Any]) -> tuple[str, str]:
    email = input("Email: ").strip() or config.get("email")
    if not isinstance(email, str) or not email:
        raise TrialError("Email is required.")
    return email, getpass("Password: ")


async def dispatch(args: argparse.Namespace, trial: Trial) -> None:
    if args.command == "login":
        await trial.login(*login_details(trial.config))
        return
    trial.restore_session()
    if args.command == "import":
        await trial.import_outline(args.file, args.name, args.language)
    elif args.command == "tree":
        await trial.tree()
    elif args.command == "adopt":
        await trial.adopt_file(args.run_file, args.option)
    else:
        await trial.assist(args)


async def execute(args: argparse.Namespace) -> None:
    if args.command == "report":
        report(TRIAL_DIR)
        return
    config = read_json(TRIAL_DIR / "config.json", default={})
    url = local_url(getattr(args, "url", None) or config.get("url") or DEFAULT_URL)
    async with httpx.AsyncClient(
        base_url=url, trust_env=False, follow_redirects=False
    ) as client:
        await dispatch(args, Trial(TRIAL_DIR, client, url, config))


def main() -> int:
    try:
        asyncio.run(execute(parser().parse_args()))
    except KeyboardInterrupt:
        return 130
    except TrialError as exc:
        print(exc, file=sys.stderr)
    except (
        OSError,
        UnicodeError,
        EOFError,
        httpx.HTTPError,
        ValueError,
        InvalidOperation,
    ) as exc:
        print(f"Trial command failed ({type(exc).__name__}).", file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
