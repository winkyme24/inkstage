"""在本机交互式试用 Inkstage 的大纲辅助工具。"""

import argparse
import asyncio
import json
import os
import sys
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from getpass import getpass
from html import escape
from ipaddress import ip_address
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Never
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.core.identity.local import SESSION_KEY_HEADER
from app.launch_config import _layout
from app.launch_server import _read_instance, request_handoff

REPOSITORY = Path(__file__).resolve().parents[2]
ACTIVE = {"queued", "running"}
RATINGS = ("会留", "不会留", "错的", "未标记")
OUTLINE_LIMIT = 30_000
TOOLS = {
    "bridge": "补足情节跨度",
    "justify": "让情节成立",
    "ground_emotion": "让情绪落地",
    "enrich_cast": "丰富人物",
}
STATES = {"open": "空缺", "rough": "草案", "fixed": "确定"}
STATUSES = {"succeeded": "成功", "partial": "部分成功", "failed": "失败"}
FIELDS = {
    "title": "标题",
    "state": "状态",
    "body": "正文",
    "purpose": "作用",
    "pinned": "置顶",
    "children": "子节点",
    "entity_ids": "关联人物或势力",
    "entity_names": "未匹配的人名",
    "nodes": "节点",
    "flavour": "风格",
    "holds_because": "为什么成立",
    "draws_on": "沿用的设定",
    "does": "实现的作用",
    "sets_up": "后续铺垫",
    "costs": "代价",
    "conflicts_with": "冲突",
    "why_it_happens": "为何发生",
    "why_it_lasts": "为何持续",
    "cause_kind": "原因类别",
    "name": "名称",
    "kind": "类别",
    "who": "是谁",
    "wants": "想要什么",
    "own_logic": "自身逻辑",
    "methods": "手段",
    "line": "底线",
    "not_a_mask": "独特之处",
    "ties": "关系",
    "how": "关系说明",
    "enters_at": "登场节点",
    "scale": "篇幅",
    "cards": "拟创建的卡片",
    "summary": "简介",
    "text": "内容",
}
VALUES = {
    **STATES,
    "expected": "常规",
    "surprise": "出人意料",
    "character": "人物",
    "faction": "势力",
    "one_arc": "单一弧线",
    "recurring": "反复登场",
    "outside_constraint": "外在限制",
    "own_choice": "主动选择",
    "false_belief": "误信",
    "changed_identity": "身份改变",
    "duty": "责任",
    "other": "其他",
}


class TrialError(Exception):
    """可以安全地显示给试用者的错误。"""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


def local_url(value: object) -> str:
    if not isinstance(value, str):
        raise TrialError("请输入本机 Inkstage 的网址。")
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
        raise TrialError("Inkstage 地址必须是 localhost 或本机环回地址。")
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
        or parsed.username is not None
        or parsed.password is not None
        or port == 0
    ):
        raise TrialError("请输入本机 HTTP 或 HTTPS 地址，不要带账号或路径。")
    return f"{parsed.scheme}://{parsed.netloc}"


def uuid_text(value: Any) -> str:
    if not isinstance(value, str):
        raise TrialError("服务器返回了无效的编号。")
    try:
        return str(UUID(value))
    except ValueError:
        raise TrialError("服务器返回了无效的编号。") from None


def read_outline(path: Path) -> str:
    try:
        with path.expanduser().open(encoding="utf-8-sig", newline="") as stream:
            text = stream.read(OUTLINE_LIMIT + 1)
    except UnicodeError:
        raise TrialError("大纲文件必须使用 UTF-8 编码。") from None
    if len(text) > OUTLINE_LIMIT:
        raise TrialError("大纲超过 30,000 字符，请拆成较短的文件。")
    if not text.strip():
        raise TrialError("大纲文件为空。")
    return text


def quoted(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def output_directory(path: Path) -> Path:
    expanded = path.expanduser()
    resolved = expanded.resolve()
    if Path(os.path.abspath(expanded)).is_relative_to(
        REPOSITORY
    ) or resolved.is_relative_to(REPOSITORY):
        raise TrialError("请选择仓库之外的输出目录。")
    return resolved


def ask(prompt: str) -> str:
    # Only this interactive CLI uses the event loop while waiting for input.
    return input(prompt).strip()


def choose(prompt: str, count: int, *, optional: bool = False) -> int | None:
    while True:
        value = input(prompt).strip()
        if not value and optional:
            return None
        if value.isascii() and value.isdecimal() and len(value) <= len(str(count)):
            number = int(value)
            if 1 <= number <= count:
                return number
        print(f"请输入 1 到 {count} 之间的编号。")


def confirm(prompt: str) -> bool:
    while True:
        answer = input(prompt).strip().lower()
        if answer in {"y", "n"}:
            return answer == "y"
        print("请输入 y 或 n。")


@dataclass
class RunSummary:
    tool: str
    status: str
    error_code: str | None
    count: int
    cost: Decimal
    unknown: int
    ratings: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def counts(self) -> list[int]:
        return [self.ratings.count(index) for index in range(1, 4)] + [
            self.count - len(self.ratings)
        ]


def table_row(cells: list[object]) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


class Summary:
    def __init__(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = date.today().isoformat()
        attempt = 1
        while True:
            suffix = "" if attempt == 1 else f"-{attempt:02d}"
            self.path = directory / f"trial-summary-{stamp}{suffix}.md"
            try:
                with self.path.open("x", encoding="utf-8"):
                    break
            except FileExistsError:
                attempt += 1
        self.runs: list[RunSummary] = []

    def record(self, tool: str, run: dict[str, Any], count: int) -> RunSummary:
        status = run["status"]
        row = RunSummary(
            tool,
            ("partial" if run["partial"] else "succeeded")
            if status == "succeeded"
            else "failed",
            run.get("error_code") or (status if status != "succeeded" else None),
            count,
            Decimal(run["known_cost_usd"]),
            run["unknown_cost_calls"],
        )
        self.runs.append(row)
        self.save()
        return row

    def save(self) -> None:
        lines = [
            "# Inkstage 试用汇总",
            "",
            table_row(
                ["工具", "状态", "方案", *RATINGS, "已知费用（美元）", "费用未知次数"]
            ),
            table_row(["---"] * 9),
        ]
        for number, run in enumerate(self.runs, 1):
            status = f"{STATUSES[run.status]}（{run.status}）"
            if run.error_code:
                status += f"（{run.error_code}）"
            lines.append(
                table_row(
                    [
                        f"{number}. {run.tool}",
                        status,
                        run.count,
                        *run.counts,
                        format(run.cost, "f"),
                        run.unknown,
                    ]
                )
            )
        lines.extend(["", "## 试用者备注", ""])
        for number, run in enumerate(self.runs, 1):
            for note in run.notes:
                lines.append(f"- 第 {number} 次（{run.tool}）{escape(note)}")
        lines.extend(
            [
                "",
                "## 按工具汇总",
                "",
                table_row(
                    [
                        "工具",
                        "次数",
                        "方案",
                        *RATINGS,
                        "已知费用（美元）",
                        "费用未知次数",
                    ]
                ),
                table_row(["---"] * 9),
            ]
        )
        for tool in dict.fromkeys(run.tool for run in self.runs):
            rows = [run for run in self.runs if run.tool == tool]
            counts = [sum(run.counts[index] for run in rows) for index in range(4)]
            lines.append(
                table_row(
                    [
                        tool,
                        len(rows),
                        sum(run.count for run in rows),
                        *counts,
                        format(sum((run.cost for run in rows), Decimal(0)), "f"),
                        sum(run.unknown for run in rows),
                    ]
                )
            )
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            try:
                stream.write("\n".join(lines) + "\n")
                stream.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)


def show_tree(
    nodes: list[dict[str, Any]], *, split: bool = False
) -> list[dict[str, Any]]:
    numbered: list[dict[str, Any]] = []

    def show(node: dict[str, Any], depth: int) -> None:
        numbered.append(node)
        number = "" if split else f"[{len(numbered)}] "
        marks = [STATES.get(node["state"], node["state"])]
        if node.get("pinned"):
            marks.append("★ 置顶")
        if not split and node["position"] is None:
            marks.append("未定位")
        rest = ""
        if split and (body := node.get("body")):
            rest = f"　{quoted(body.splitlines()[0])}"
        print(
            f"{'  ' * depth}{number}{quoted(node['title'])}（{'，'.join(marks)}）{rest}"
        )
        for child in node.get("children", []):
            show(child, depth + 1)

    for node in nodes:
        show(node, 0)
    return numbered


def show_fields(content: dict[str, Any], depth: int = 0) -> None:
    for key, value in content.items():
        label = FIELDS.get(key, key)
        indent = "  " * depth
        if key in {"nodes", "children", "ties", "cards"} and isinstance(value, list):
            print(f"{indent}{label}：")
            for index, item in enumerate(value, 1):
                print(f"{indent}  [{index}]")
                show_fields(item, depth + 2)
        elif isinstance(value, str):
            if key in {"state", "kind", "flavour", "scale", "cause_kind"}:
                value = VALUES.get(value, value)
            if "\n" in value:
                print(f"{indent}{label}：")
                for line in value.splitlines():
                    print(f"{indent}  {line}")
            else:
                print(f"{indent}{label}：{value}")
        else:
            print(f"{indent}{label}：{quoted(value) if value is not None else '无'}")


class Trial:
    def __init__(
        self, client: httpx.AsyncClient, directory: Path, *, poll_interval: float = 2
    ) -> None:
        self.client = client
        self.directory = directory
        self.poll_interval = poll_interval
        self.summary: Summary
        self.locale = "zh-CN"
        self.translations: dict[str, str] = json.loads(
            (REPOSITORY / "server/app/locales/zh-CN.json").read_text(encoding="utf-8")
        )

    async def request(self, method: str, path: str, **kwargs: Any) -> Any:
        response = await self.client.request(
            method,
            path,
            headers={
                "Accept-Language": "zh-CN",
                "Origin": str(self.client.base_url).rstrip("/"),
            },
            **kwargs,
        )
        if response.is_success:
            return response.json() if response.content else None
        try:
            error = response.json()["error"]
            code, message = error["code"], error["message"]
        except (ValueError, KeyError, TypeError):
            raise TrialError(f"服务器返回 HTTP {response.status_code}。") from None
        if self.locale != "zh-CN" and (translated := self.translations.get(code)):
            with suppress(KeyError, ValueError):
                message = translated.format_map(error.get("params", {}))
        raise TrialError(f"{message}（{code}）", code)

    async def open_session(self, token: str) -> None:
        session = await self.request(
            "POST", "/api/local/session", json={"token": token}
        )
        if challenge := session.get("challenge"):
            password = await asyncio.to_thread(getpass, "启动密码：")
            session = await self.request(
                "POST",
                "/api/local/session/password",
                json={"challenge": challenge, "password": password},
            )
        key = session.get("session_key")
        if not key:
            raise TrialError("无法打开会话，请重新启动墨台。")
        self.client.headers[SESSION_KEY_HEADER] = key
        user = await self.request("GET", "/api/current-user")
        self.locale = user["locale"]
        if user.get("password_change_required"):
            raise TrialError("请先在浏览器中设置新的启动密码，再运行试用脚本。")

    async def choose_project(self) -> str:
        projects: list[dict[str, Any]] = []
        while True:
            page = await self.request(
                "GET", "/api/projects", params={"limit": 100, "offset": len(projects)}
            )
            projects.extend(page)
            if len(page) < 100:
                break
        print("请选择试用项目。")
        for index, project in enumerate(projects, 1):
            print(f"[{index}] {quoted(project['name'])}")
        create = len(projects) + 1
        print(f"[{create}] 新建项目")
        number = choose("项目编号：", create)
        if number == create:
            while not (name := ask("新项目名称：")):
                print("请输入项目名称。")
            project = await self.request(
                "POST",
                "/api/projects",
                json={"name": name, "writing_language": "zh-Hans"},
            )
        else:
            assert number is not None
            project = projects[number - 1]
        return uuid_text(project["id"])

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
                print("正在等待模型答复……", flush=True)
                await asyncio.sleep(self.poll_interval)
                current = await self.request("GET", path)
            if not isinstance(current, dict):
                raise TrialError("服务器返回了无效的试用记录。")
            return current
        except asyncio.CancelledError:
            # The run may have been queued just as the interrupt arrived.
            with suppress(TrialError, httpx.HTTPError):
                if path is None:
                    current = await start
                    path = f"{prefix}/{uuid_text(current['id'])}"
                await self.request("POST", f"{path}/cancel")
                print("已请求取消本次运行。")
                if hasattr(self, "summary"):
                    detail = await self.request("GET", path)
                    count = sum(item["kind"] == "option" for item in detail["items"])
                    self.summary.record(tool, detail, count)
            raise

    async def adopt(
        self, project: str, run: dict[str, Any], item: dict[str, Any]
    ) -> None:
        path = (
            f"/api/projects/{project}/assist/runs/{uuid_text(run['id'])}"
            f"/items/{uuid_text(item['id'])}/adopt"
        )
        content = item["content"]
        body = {"nodes": content["nodes"]}
        if "cards" in content:
            body["cards"] = content["cards"]
        try:
            await self.request("POST", path, json=body)
        except TrialError as error:
            if error.code != "assist.outline_changed":
                raise
            print(error)
            if not confirm("接受周围节点的变化并重试采纳吗？(y/n) "):
                return
            await self.request("POST", path, json={**body, "accept_changes": True})
        print("已采纳。")

    async def tree(self, project: str) -> dict[str, Any]:
        result: dict[str, Any] = await self.request(
            "GET", f"/api/projects/{project}/outline/nodes", params={"bodies": True}
        )
        return result

    async def import_outline(self, project: str, *, can_skip: bool) -> None:
        prompt = "大纲文本文件路径"
        if can_skip:
            prompt += "（直接回车跳过）"
        while True:
            path = ask(f"{prompt}：").strip('"')
            if not path and can_skip:
                return
            if not path:
                print("请输入文件路径。")
                continue
            try:
                text = read_outline(Path(path))
            except (TrialError, OSError) as error:
                print(
                    str(error)
                    if isinstance(error, TrialError)
                    else "无法读取大纲文件。"
                )
                continue
            break
        run = await self.run(project, "import_outline", {}, {"text": text})
        options = [item for item in run["items"] if item["kind"] == "option"]
        row = self.summary.record("import_outline", run, len(options))
        self.show_status(row)
        if row.status != "failed" and len(options) == 1:
            print("大纲切分预览")
            show_tree(options[0]["content"]["nodes"], split=True)
            if confirm("采纳这个切分吗？(y/n) "):
                await self.adopt(project, run, options[0])

    def show_status(self, row: RunSummary) -> None:
        partial = "是" if row.status == "partial" else "否"
        print(f"运行状态：{STATUSES[row.status]}。部分返回：{partial}。")
        if row.error_code:
            message = self.translations.get(row.error_code, "运行未完成。")
            print(f"错误：{message}（{row.error_code}）")

    async def display_option(
        self, project: str, item: dict[str, Any], titles: dict[str, str]
    ) -> None:
        content = item["content"]
        names = {
            f"new:{i}": card["name"] for i, card in enumerate(content.get("cards", []))
        }
        rendered_nodes = []
        for node in content["nodes"]:
            people = []
            for ref in node.get("entity_ids", []):
                if ref not in names:
                    try:
                        entity = await self.request(
                            "GET", f"/api/projects/{project}/entities/{uuid_text(ref)}"
                        )
                    except TrialError as error:
                        if error.code != "not_found":
                            raise
                        names[ref] = ref
                    else:
                        names[ref] = entity["name"]
                people.append(names[ref])
            rendered_nodes.append({**node, "entity_ids": people})
        view = {**content, "nodes": rendered_nodes}
        if (enters := view.get("enters_at")) in titles:
            view["enters_at"] = titles[enters]
        show_fields(view)

    async def assist(
        self, project: str, tool: str, nodes: list[dict[str, Any]]
    ) -> None:
        anchor, inputs = tool_inputs(tool, nodes)
        run = await self.run(project, tool, anchor, inputs)
        options = [item for item in run["items"] if item["kind"] == "option"]
        row = self.summary.record(tool, run, len(options))
        self.show_status(row)
        if tool == "enrich_cast":
            for item in run["items"]:
                if item["kind"] == "answer":
                    print(f"人物阵容的缺口：{item['content']['text']}")
        titles = {node["id"]: node["title"] for node in nodes}
        for index, item in enumerate(options, 1):
            print(f"\n方案 [{index}]")
            await self.display_option(project, item, titles)
            rating = choose("评分（1 会留 / 2 不会留 / 3 错的）：", 3)
            assert rating is not None
            row.ratings.append(rating)
            self.summary.save()
            note = ask("本条备注（可留空，请勿摘录大纲或方案）：")
            if note:
                row.notes.append(f"方案 {index}：{note}")
                self.summary.save()
        if options and run["status"] == "succeeded":
            accepted = choose(
                "要采纳哪一个方案？输入编号，直接回车跳过：",
                len(options),
                optional=True,
            )
            if accepted is not None:
                await self.adopt(project, run, options[accepted - 1])

    async def session(self, token: str) -> None:
        print("请把大纲和试用结果留在本机，勿放进代码仓库。")
        print(f"输出目录：{self.directory}")
        await self.open_session(token)
        project = await self.choose_project()
        tree = await self.tree(project)
        self.summary = Summary(self.directory)
        self.summary.save()
        try:
            try:
                await self.import_outline(
                    project, can_skip=bool(tree["tree"] or tree["unplaced"])
                )
            except TrialError as error:
                print(error)
            await self.menu(project)
        finally:
            self.summary.save()
            print(f"可分享的试用汇总：{self.summary.path}")

    async def menu(self, project: str) -> None:
        tree = await self.tree(project)
        nodes = show_tree(tree["tree"] + tree["unplaced"])
        while True:
            for index, (tool, label) in enumerate(TOOLS.items(), 1):
                print(f"[{index}] {label}（{tool}）")
            print("[5] 重新显示脉络树\n[6] 结束试用")
            number = choose("菜单编号：", 6)
            if number == 6:
                return
            try:
                if number == 5:
                    tree = await self.tree(project)
                    nodes = show_tree(tree["tree"] + tree["unplaced"])
                else:
                    assert number is not None
                    await self.assist(project, tuple(TOOLS)[number - 1], nodes)
            except (TrialError, httpx.HTTPError) as error:
                print(
                    error
                    if isinstance(error, TrialError)
                    else "连接服务器失败，请重试。"
                )


def select_node(
    nodes: list[dict[str, Any]], prompt: str, *, optional: bool = False
) -> dict[str, Any] | None:
    if not nodes:
        if optional:
            return None
        raise TrialError("脉络树为空，请先导入大纲。")
    number = choose(prompt, len(nodes), optional=optional)
    return nodes[number - 1] if number is not None else None


def select_span(nodes: list[dict[str, Any]], *, one_end: bool) -> dict[str, Any]:
    suffix = "（可留空）" if one_end else ""
    start = select_node(nodes, f"起点编号{suffix}：", optional=one_end)
    end = select_node(nodes, f"终点编号{suffix}：", optional=one_end)
    parent = start or end
    if parent is None:
        raise TrialError("请至少选择一个端点。")
    if any(node is not None and node["position"] is None for node in (start, end)):
        raise TrialError("跨度端点必须是已定位的节点。")
    if start is not None and end is not None and start["parent_id"] != end["parent_id"]:
        raise TrialError("跨度的两个端点必须同属一个父节点。")
    return {
        "parent_id": parent["parent_id"],
        "after_id": start["id"] if start else None,
        "before_id": end["id"] if end else None,
    }


def tool_inputs(
    tool: str, nodes: list[dict[str, Any]]
) -> tuple[dict[str, Any], dict[str, Any]]:
    if tool == "bridge":
        anchor = select_span(nodes, one_end=True)
    elif tool == "enrich_cast":
        whole = choose("选择范围（1 整个大纲 / 2 指定跨度）：", 2) == 1
        anchor = {} if whole else select_span(nodes, one_end=False)
    else:
        node = select_node(nodes, "节点编号：")
        assert node is not None
        anchor = {"node_id": node["id"]}
        if tool == "justify":
            while not (need := input("什么必须成立？").strip()):
                print("请输入必须成立的情况。")
            return anchor, {"need": need}
        if not (node.get("purpose") or "").strip():
            raise TrialError("该节点没有填写作用，无法运行让情绪落地。")
    note = input("给模型的备注（可留空）：").strip()
    return anchor, {"note": note} if note else {}


class ChineseParser(argparse.ArgumentParser):
    def format_help(self) -> str:
        return super().format_help().replace("usage: ", "用法：", 1)

    def error(self, message: str) -> Never:
        raise TrialError("参数无效。请用 --help 查看用法。")


def parser() -> argparse.ArgumentParser:
    result = ChineseParser(
        description=__doc__,
        usage="%(prog)s [--server 地址] [--out 目录] [--help]",
        add_help=False,
    )
    options = result.add_argument_group("可选参数")
    options.add_argument("-h", "--help", action="help", help="显示用法并退出")
    options.add_argument(
        "--server", metavar="地址", help="本机 Inkstage 地址，默认使用启动器的地址"
    )
    options.add_argument(
        "--out",
        type=Path,
        default=Path("~/inkstage-trial"),
        metavar="目录",
        help="汇总文件目录，默认 ~/inkstage-trial",
    )
    return result


async def execute(args: argparse.Namespace) -> None:
    config, _, _ = _layout()
    instance = _read_instance(config / "launch.lock")
    if instance is None:
        raise TrialError("请先用启动器打开墨台。")
    origin = local_url(instance.public_url)
    if args.server and local_url(args.server) != origin:
        raise TrialError("请输入启动器显示的墨台地址。")

    def handoff() -> tuple[str | None, str] | None:
        with httpx.Client(timeout=2, trust_env=False) as client:
            return request_handoff(instance, client)

    proof = await asyncio.to_thread(handoff)
    if proof is None or proof[0] is None:
        raise TrialError("无法从启动器取得会话，请从本机启动墨台。")
    directory = output_directory(args.out)
    async with httpx.AsyncClient(
        base_url=origin, trust_env=False, follow_redirects=False
    ) as client:
        await Trial(client, directory).session(proof[0])


def main() -> int:
    try:
        asyncio.run(execute(parser().parse_args()))
    except KeyboardInterrupt:
        print("试用已中断。")
        return 130
    except EOFError:
        print("输入已结束。")
        return 1
    except TrialError as error:
        print(error, file=sys.stderr)
    except httpx.HTTPError:
        print("无法连接本机 Inkstage，请检查服务器地址和运行状态。", file=sys.stderr)
    except (OSError, ValueError, InvalidOperation):
        print("无法读取输入、处理服务器答复或保存汇总。", file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
