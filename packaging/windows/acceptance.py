"""Exercise the unpacked Windows artifact with throwaway program and home folders."""

import argparse
import ast
import ctypes
import hashlib
import json
import locale
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from ctypes import wintypes
from http.client import RemoteDisconnected
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit

from build import MAX_PACKAGE_FILES, SERVER_ARCHIVE, write_wrappers
from layout import (
    BACKUP,
    BUILD,
    METADATA,
    PAYLOAD_PREFIX,
    PROXY,
    README_EN,
    README_ZH,
    RESET,
    RESTORE,
    START,
)

TIMEOUT = 180
ROOT = Path(os.environ["SystemRoot"]) if os.name == "nt" else Path()
CMD = ROOT / "System32/cmd.exe"


def payload(program: Path) -> Path:
    marker = program / BUILD
    if not marker.is_file():
        return program
    revision = marker.read_text(encoding="utf-8").splitlines()[1]
    return program / f"{PAYLOAD_PREFIX}{revision[:12]}"


_BROWSER_RECORDER = """
import hashlib
import json
import os
import socket
import sys
from pathlib import Path
from urllib.parse import urlsplit

url = urlsplit(sys.argv[1])
where = ("127.0.0.1", int(os.environ["INKSTAGE_TEST_HANDOFF_PORT"]))
with socket.create_connection(where, timeout=5) as connection:
    connection.sendall(sys.argv[1].encode("ascii"))
record = [f"{url.scheme}://{url.netloc}", url.path,
          hashlib.sha256(url.fragment.encode()).hexdigest()]
with Path(__file__).with_name("browser.jsonl").open("a", encoding="ascii") as output:
    output.write(json.dumps(record) + "\\n")
"""

_BACKUP_PICKER = """
import sys
from pathlib import Path
from runpy import run_path
from tkinter import filedialog

entry, selection = sys.argv[1:]

def pick(*, parent, title, mustexist):
    assert parent.tk.call("info", "patchlevel")
    assert title and mustexist
    assert not selection or Path(selection).is_dir()
    return selection

filedialog.askdirectory = pick
sys.argv = [entry, "backup"]
run_path(entry, run_name="__main__")
"""

_READER_PROBE = """
import ctypes
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

def observe_input(read):
    def read_frame(size):
        if stall.exists():
            pending = marker.with_suffix('.tmp')
            pending.write_text(str(os.getpid()), encoding='ascii')
            pending.replace(marker)
            deadline = time.monotonic() + 60
            while stall.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
        return read(size)
    return read_frame

def observe(event, args):
    if event != 'cpython.run_module':
        return
    if args != ('app.services.manuscript_import.reader_process',):
        return
    assert Path(sys.executable).resolve() == executable
    console_window = ctypes.windll.kernel32.GetConsoleWindow
    console_window.restype = ctypes.c_void_p
    assert not console_window(), 'The reader acquired a console window.'
    sys.stdin = SimpleNamespace(
        buffer=SimpleNamespace(read=observe_input(sys.stdin.buffer.read))
    )

sys.addaudithook(observe)
"""


def console(pid: int, close: bool) -> None:
    """Attach from a detached subprocess so this cannot touch the caller's console."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.AttachConsole.argtypes = (wintypes.DWORD,)
    kernel.AttachConsole.restype = wintypes.BOOL
    kernel.GetConsoleWindow.restype = wintypes.HWND
    kernel.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetConsoleMode.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    if not kernel.AttachConsole(pid):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if close:
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.PostMessageW.argtypes = (
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            )
            user.PostMessageW.restype = wintypes.BOOL
            window = kernel.GetConsoleWindow()
            if not window or not user.PostMessageW(window, 0x0010, 0, 0):  # WM_CLOSE
                raise RuntimeError("Could not close the launcher console.")
            return
        handle = kernel.CreateFileW("CONIN$", 0x80000000, 3, None, 3, 0, None)
        try:
            mode = wintypes.DWORD()
            if not kernel.GetConsoleMode(handle, ctypes.byref(mode)):
                raise ctypes.WinError(ctypes.get_last_error())
            if mode.value & 0x40:
                raise RuntimeError("Quick Edit remains enabled.")
        finally:
            kernel.CloseHandle(handle)
    finally:
        kernel.FreeConsole()


@contextmanager
def offline(programs: list[Path], enabled: bool) -> Iterator[None]:
    """Constrain only the disposable test copies, including their child interpreters."""
    if enabled:
        source = Path(__file__).with_name("network_guard.py")
        for program in programs:
            runtime = payload(program)
            site = runtime / "python/Lib/site-packages"
            shutil.copyfile(source, site / "_inkstage_test_offline.py")
            (site / "inkstage-test-offline.pth").write_text(
                "import _inkstage_test_offline\n", encoding="ascii"
            )
            # Exercise the guard with a synthetic event. It never creates a socket.
            subprocess.run(
                [
                    str(runtime / "python/python.exe"),
                    "-I",
                    "-B",
                    "-c",
                    "import sys\n"
                    "try:\n"
                    "    sys.audit('socket.connect', None, ('192.0.2.1', 80))\n"
                    "except PermissionError:\n"
                    "    sys.exit(0)\n"
                    "sys.exit(1)\n",
                ],
                check=True,
            )
    yield


class Installation:
    def __init__(self, scratch: Path) -> None:
        scratch.mkdir()
        self.scratch = scratch
        self.home = scratch / "Local profile" / "Inkstage"
        self.database = self.home / "data/inkstage.db"
        self.lock = self.home / "config/launch.lock"
        self.browser = scratch / "browser.jsonl"
        self.recorder = scratch / "record_browser.py"
        self.outbound = scratch / "outbound-attempted"
        self.handoff = socket.socket()
        self.handoff.bind(("127.0.0.1", 0))
        self.handoff.listen()
        self.handoff.settimeout(5)
        self.recorder.write_text(_BROWSER_RECORDER, encoding="ascii")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        self.origin = f"http://127.0.0.1:{port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.session_key = ""
        self.env = {
            name: value
            for name, value in os.environ.items()
            if not name.upper().startswith(("INKSTAGE_", "PYTHON", "UV_"))
        }
        self.env.update(
            LOCALAPPDATA=str(self.home.parent),
            APPDATA=str(scratch / "Roaming profile"),
            USERPROFILE=str(scratch / "User profile"),
            PATH=str(ROOT / "System32"),
            INKSTAGE_PORT=str(port),
            INKSTAGE_TEST_OUTBOUND=str(self.outbound),
            INKSTAGE_TEST_HANDOFF_PORT=str(self.handoff.getsockname()[1]),
        )
        self.processes: list[subprocess.Popen[bytes]] = []

    def request(self, path: str, data: dict | None = None, cookie: str = ""):
        headers = {"Origin": self.origin, "Cookie": cookie}
        if cookie:
            headers["X-Inkstage-Session-Key"] = self.session_key
        payload = None
        if data is not None:
            payload = json.dumps(data).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.origin + path, payload, headers)
        return self.opener.open(request, timeout=2)

    def json(self, path: str, data: dict | None = None, cookie: str = "") -> dict:
        with self.request(path, data, cookie) as response:
            return json.load(response)

    def upload(
        self, path: str, cookie: str, name: str, content: bytes, token: str = ""
    ) -> dict:
        boundary = uuid.uuid4().hex
        data = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
            ).encode("ascii")
            + content
            + b"\r\n"
        )
        if token:
            data += (
                f'--{boundary}\r\nContent-Disposition: form-data; name="token"\r\n\r\n'
                f"{token}\r\n"
            ).encode("ascii")
        data += f"--{boundary}--\r\n".encode("ascii")
        request = urllib.request.Request(
            self.origin + path,
            data,
            {
                "Origin": self.origin,
                "Cookie": cookie,
                "X-Inkstage-Session-Key": self.session_key,
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
        )
        with self.opener.open(request, timeout=30) as response:
            assert response.status == (201 if token else 200)
            return json.load(response)

    def entry(
        self, program: Path, name: str, args: str = "", *, pipe_input: bool = False
    ) -> subprocess.Popen[bytes]:
        assert (program / name).is_file()
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = subprocess.SW_HIDE
        log = self.scratch / f"entry-{len(self.processes)}.log"
        python = (payload(program) / "python/python.exe").as_posix()
        browser = f'"{python}" -I -B "{self.recorder.as_posix()}" %s'
        with log.open("wb") as stream:
            process = subprocess.Popen(
                f'"{CMD}" /d /s /c ""{program / name}" {args}"',
                cwd=program,
                env={**self.env, "BROWSER": browser},
                stdin=subprocess.PIPE if pipe_input else None,
                stdout=stream,
                stderr=subprocess.STDOUT,
                startupinfo=startup,
                creationflags=subprocess.CREATE_NEW_CONSOLE,
            )
        self.processes.append(process)
        return process

    def browser_records(self) -> list[list[str]]:
        if not self.browser.is_file():
            return []
        return [
            json.loads(line)
            for line in self.browser.read_text(encoding="ascii").splitlines(
                keepends=True
            )
            if line.endswith("\n")
        ]

    def start(self, program: Path) -> tuple[subprocess.Popen[bytes], dict, float]:
        previous = len(self.browser_records())
        before = time.perf_counter()
        process = self.entry(program, START)
        deadline = before + TIMEOUT
        while time.perf_counter() < deadline and process.poll() is None:
            try:
                if self.lock.is_file() and len(self.browser_records()) > previous:
                    self.json("/api/health")
                    return (
                        process,
                        json.loads(self.lock.read_bytes()),
                        time.perf_counter() - before,
                    )
            except (URLError, OSError):
                pass
            time.sleep(0.05)
        # Launcher output contains no setup token, session or password.
        log = self.scratch / f"entry-{len(self.processes) - 1}.log"
        output = log.read_text(locale.getpreferredencoding(False), errors="replace")
        raise RuntimeError(f"Package startup timed out or exited: {output}")

    def browser_url(self) -> str:
        connection, _ = self.handoff.accept()
        with connection, connection.makefile("rb") as stream:
            connection.settimeout(5)
            url = stream.read(4096).decode("ascii")
        parsed = urlsplit(url)
        assert parsed.netloc == urlsplit(self.origin).netloc and parsed.path == "/"
        digest = hashlib.sha256(parsed.fragment.encode("ascii")).hexdigest()
        assert [self.origin, "/", digest] in self.browser_records()
        assert parsed.fragment.startswith("token=")
        return url

    def first_run(self, *, owner_only: bool = False) -> tuple[str, str | None]:
        script = (
            Path(__file__).resolve().parents[2]
            / "web/scripts/windows-package-setup.mjs"
        )
        result = subprocess.run(
            ["node", str(script)],
            input=json.dumps(
                {
                    "url": self.browser_url(),
                    "ownerOnly": owner_only,
                }
            ),
            encoding="utf-8",
            stdout=subprocess.PIPE,
            check=True,
            timeout=TIMEOUT,
        )
        owner = json.loads(result.stdout)
        return owner["id"], owner["project"]

    def open_session(self) -> str:
        token = urlsplit(self.browser_url()).fragment.removeprefix("token=")
        with self.request("/api/local/session", {"token": token}) as response:
            assert response.status == 200
            self.session_key = json.load(response)["session_key"]
            return response.headers["Set-Cookie"].split(";")[0]

    def backup_from_picker(self, program: Path, folder: Path | None = None) -> str:
        # Drive the launcher around the modal dialog using the shipped Tk runtime.
        runtime = payload(program)
        return subprocess.run(
            [
                str(runtime / "python/python.exe"),
                "-I",
                "-B",
                "-X",
                "utf8",
                "-c",
                _BACKUP_PICKER,
                str(runtime / "entry.py"),
                str(folder) if folder else "",
            ],
            cwd=program,
            env=self.env,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        ).stdout

    @staticmethod
    def console(pid: int, action: str) -> None:
        result = subprocess.run(
            [sys.executable, __file__, "--console", str(pid), action],
            timeout=10,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.DETACHED_PROCESS,
        )
        if result.returncode:
            raise RuntimeError(f"Console {action} failed: {result.stderr}")

    def stop(self, process: subprocess.Popen[bytes], pid: int) -> None:
        self.console(pid, "close")
        process.wait(timeout=15)
        assert not self.lock.exists(), (
            "The launcher did not clean up its lock on close."
        )
        try:
            self.json("/api/health")
        except URLError:
            return
        raise AssertionError("The server still answers after closing its window.")

    def verify_error_pause(
        self, program: Path, name: str, args: str = "--invalid"
    ) -> str:
        process = self.entry(program, name, args, pipe_input=True)
        log = self.scratch / f"entry-{len(self.processes) - 1}.log"
        deadline = time.monotonic() + TIMEOUT
        while not log.stat().st_size and process.poll() is None:
            if time.monotonic() >= deadline:
                raise AssertionError(f"{name} did not report its invalid argument.")
            time.sleep(0.05)
        try:
            process.wait(timeout=0.3)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise AssertionError(f"{name} closed after an error.")
        process.communicate(b"\r\n", timeout=10)
        assert process.returncode == 1
        return log.read_text(encoding="utf-8", errors="replace")

    def cleanup(self) -> None:
        self.handoff.close()
        for process in self.processes:
            if process.poll() is None:
                subprocess.run(
                    [
                        str(ROOT / "System32/taskkill.exe"),
                        "/PID",
                        str(process.pid),
                        "/T",
                        "/F",
                    ],
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                process.wait(timeout=10)


def verify_setup_page(installation: Installation, instance: dict) -> None:
    assert "setup_token" not in instance and "token" not in instance
    origin, path, digest = installation.browser_records()[-1]
    assert origin == installation.origin, "The browser received the wrong origin."
    assert path == "/", "The browser did not receive the home page."
    assert digest != hashlib.sha256(b"").hexdigest(), "No browser handoff fragment."
    assert installation.json("/api/meta")["network_password"] is False
    with installation.request("/") as response:
        assert response.headers.get_content_type() == "text/html"
        page = response.read().decode()
    assert '<div id="root">' in page
    assets = re.findall(r'(?:src|href)="([^"]+)"', page)
    assert any(asset.endswith(".js") for asset in assets)
    for asset in assets:
        url = urlsplit(urljoin(installation.origin, asset))
        assert f"{url.scheme}://{url.netloc}" == installation.origin
        with installation.request(url.path) as response:
            assert response.status == 200 and response.read(1)


def word_sample(text: str) -> bytes:
    output = BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as doc:
        doc.writestr(
            "[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" '
            'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            "</Types>",
        )
        doc.writestr(
            "_rels/.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Target="word/document.xml" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"/>'
            "</Relationships>",
        )
        doc.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Chapter 2</w:t></w:r></w:p>"
            f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>",
        )
    return output.getvalue()


def verify_manuscript(
    installation: Installation, project: str, cookie: str, word: bytes, word_text: str
) -> None:
    root = f"/api/projects/{project}"
    path = f"{root}/manuscript-import"
    plain_text = "A paper kite rose above the station."
    for name, source, kind, expected in (
        ("sample.txt", plain_text.encode(), "text", plain_text),
        ("sample.docx", word, "word", word_text),
    ):
        preview = installation.upload(f"{path}/preview", cookie, name, source)
        assert preview["kind"] == kind
        assert any(expected in excerpt for excerpt in preview["sample"])
        assert preview["report"]["figures"]["difference"] == 0
        receipt = installation.upload(path, cookie, name, source, preview["token"])
        assert receipt["import_id"] == preview["import_id"]
        (scene_id,) = receipt["scene_ids"]
        scene_path = f"{root}/scenes/{scene_id}"
        scene = installation.json(scene_path, cookie=cookie)
        version = installation.json(
            f"{scene_path}/versions/{scene['chosen_version_id']}", cookie=cookie
        )
        assert (
            version["origin"] == "imported" and version["content"]["text"] == expected
        )

    for format_, content_type in (
        (
            "docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ),
        ("epub", "application/epub+zip"),
    ):
        with installation.request(
            f"{root}/outputs/novel/export?format={format_}", cookie=cookie
        ) as response:
            assert response.headers.get_content_type() == content_type
            book = BytesIO(response.read())
        with zipfile.ZipFile(book) as archive:
            assert archive.testzip() is None
            if format_ == "docx":
                body = archive.read("word/document.xml")
            else:
                assert archive.read("mimetype") == b"application/epub+zip"
                assert archive.read("META-INF/container.xml")
                body = b"".join(
                    archive.read(name)
                    for name in archive.namelist()
                    if name.startswith("EPUB/chapter-") and name.endswith(".xhtml")
                )
            assert body.index(plain_text.encode()) < body.index(word_text.encode())
    print(
        "Text and Word imports, scene reads, and Word and EPUB exports passed.",
        flush=True,
    )


def install_reader_probe(runtime: Path, scratch: Path) -> tuple[Path, Path]:
    site = runtime / "python/Lib/site-packages"
    executable = runtime / "python/python.exe"
    stall = scratch / "stall-reader"
    marker = scratch / "reader-pid"
    (site / "_inkstage_test_reader.py").write_text(
        _READER_PROBE
        + f"\nexecutable = Path({ascii(str(executable.resolve()))})\n"
        + f"stall = Path({ascii(str(stall))})\nmarker = Path({ascii(str(marker))})\n",
        encoding="ascii",
    )
    (site / "inkstage-test-reader.pth").write_text(
        "import _inkstage_test_reader\n", encoding="ascii"
    )
    return stall, marker


def close_during_word_preview(
    installation: Installation,
    project: str,
    cookie: str,
    word: bytes,
    process: subprocess.Popen[bytes],
    pid: int,
    stall: Path,
    marker: Path,
) -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL

    def preview() -> None:
        try:
            installation.upload(
                f"/api/projects/{project}/manuscript-import/preview",
                cookie,
                "sample.docx",
                word,
            )
        except (URLError, RemoteDisconnected, ConnectionResetError):
            return
        raise AssertionError("A stalled preview completed during shutdown.")

    with ThreadPoolExecutor(max_workers=1) as requests:
        stall.touch()
        request = requests.submit(preview)
        try:
            deadline = time.monotonic() + 15
            while not marker.is_file():
                assert not request.done(), (
                    "The Word preview ended before the reader started."
                )
                assert time.monotonic() < deadline, "The Word reader did not start."
                time.sleep(0.05)
            reader = kernel.OpenProcess(0x00100000, False, int(marker.read_bytes()))
            if not reader:
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                assert kernel.WaitForSingleObject(reader, 0) == 258  # WAIT_TIMEOUT
                installation.stop(process, pid)
                assert kernel.WaitForSingleObject(reader, 0) == 0, (
                    "The isolated Word reader survived closing the launcher."
                )
            finally:
                kernel.CloseHandle(reader)
        finally:
            stall.unlink()
        request.result()
    print(
        "The bundled reader had no console window and exited on launcher close.",
        flush=True,
    )


def seed_running(installation: Installation, owner: str, project: str) -> str:
    identifier, action = uuid.uuid4().hex, uuid.uuid4().hex
    owner, project = uuid.UUID(owner).hex, uuid.UUID(project).hex
    # Seed the same persisted state as an in-flight request, without any provider call.
    with closing(sqlite3.connect(installation.database)) as connection, connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute(
            "INSERT INTO actions (id, owner_id, project_id, type, status, created_at) "
            "VALUES (?, ?, ?, 'assist.free_question', 'running', CURRENT_TIMESTAMP)",
            (action, owner, project),
        )
        connection.execute(
            "INSERT INTO assist_runs (id, owner_id, project_id, action_id, "
            "tool, status, anchor, input, options, manifest, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, 'free_question', 'running', '{}', '{}', '{}', '{}', "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (identifier, owner, project, action),
        )
    return identifier


def row(path: Path, sql: str, args: tuple[str, ...] = ()) -> tuple:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        result = connection.execute(sql, args).fetchone()
        assert result is not None
        return result


def migration_fixture(program: Path) -> tuple[str, str]:
    """Create the pre-release upgrade fixture. B8 has no previous published ZIP."""
    runtime = payload(program)
    migrations = runtime / "server/app/db/migrations/versions"
    previous = {}
    for file in migrations.glob("*.py"):
        assignments = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in ast.parse(file.read_text(encoding="utf-8")).body
            if isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in {"revision", "down_revision"}
        }
        if "revision" in assignments:
            previous[assignments["revision"]] = assignments["down_revision"]
    (head,) = set(previous) - set(previous.values())
    # Exercise adoption of an owner created before the local identity migration.
    old_revision = "0023"
    assert old_revision in previous
    build_file = program / BUILD
    version, revision = build_file.read_text(encoding="utf-8").splitlines()
    # Distinct full build IDs, with the same on-disk prefix in separate test folders.
    old_build = revision[:12] + "0" * 28
    build_file.write_text(f"{version}\n{old_build}\n", encoding="utf-8")
    manifest = runtime / METADATA
    metadata = json.loads(manifest.read_bytes())
    metadata["build_id"] = old_build
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    write_wrappers(program, runtime)
    return old_revision, head


def files(program: Path) -> set[Path]:
    return {path.relative_to(program) for path in program.rglob("*") if path.is_file()}


def exercise(current: Path, older: Path, scratch: Path, block_outbound: bool) -> None:
    for name in (START, BACKUP, RESTORE, RESET, PROXY, README_EN, README_ZH, BUILD):
        assert (current / name).is_file(), f"Explorer did not preserve {name}"
    runtime = payload(current)
    for omitted in ("ensurepip", "idlelib", "site-packages/pip", "test"):
        assert not (runtime / "python/Lib" / omitted).exists()
    assert not list((runtime / "python/tcl").glob("tk*/demos"))
    assert not list((runtime / "python/DLLs").glob("_test*.pyd"))
    site = runtime / "python/Lib/site-packages"
    for omitted in ("alembic/testing", "sqlalchemy/testing", "include"):
        assert not (site / omitted).exists()
    assert not list((site / "sqlalchemy/dialects").glob("*/provision.py"))
    assert not list((runtime / "python/tcl").glob("tix*/demos"))
    assert not list((runtime / "python/tcl").glob("tk*/msgs/fr.msg"))
    assert list((runtime / "python/tcl").glob("tk*/msgs/zh_cn.msg"))
    with zipfile.ZipFile(runtime / SERVER_ARCHIVE) as app:
        assert "app/launch.pyc" in app.namelist()
        assert "app/services/manuscript_import/reader_process.pyc" in app.namelist()
        assert "app/db/migrations/env.py" not in app.namelist()
    assert not (runtime / "server/app/launch.py").exists()
    assert (runtime / "server/app/db/migrations/env.py").is_file()
    with zipfile.ZipFile(runtime / "python/python312.zip") as stdlib:
        assert "encodings/__init__.pyc" in stdlib.namelist()
    with zipfile.ZipFile(runtime / "python/Lib/site-packages/packages.zip") as wheels:
        assert "anthropic/__init__.pyc" in wheels.namelist()
        assert "openai/__init__.pyc" in wheels.namelist()
        assert any(name.endswith(".dist-info/METADATA") for name in wheels.namelist())
    licences = runtime / "Licenses"
    inventory = dict(
        line.split(": ", 1)
        for line in (licences / "Native files.txt").read_text("utf-8").splitlines()
    )
    assert inventory.keys() == {
        path.as_posix()
        for path in files(runtime)
        if path.suffix.lower() in {".dll", ".pyd"}
    }
    for notices in inventory.values():
        assert all((licences / notice).stat().st_size for notice in notices.split(", "))
    index = runtime / "server/web/index.html"
    assert index.is_file()
    assert {
        "policy.yaml",
        "models.example.yaml",
        "pricing.example.yaml",
        "pricing.yaml",
        "presets.yaml",
    } <= {file.name for file in (runtime / "server/config").iterdir()}
    old_revision, head_revision = migration_fixture(older)
    fresh = Installation(scratch / "新用户 home")
    upgrade = Installation(scratch / "升级 home")
    try:
        unextracted = scratch / "未解压 Zip entry"
        unextracted.mkdir()
        shutil.copyfile(current / START, unextracted / START)
        warning = fresh.verify_error_pause(unextracted, START, "")
        assert (
            "墨台文件夹不完整" in warning
            and "This Inkstage folder is incomplete" in warning
        )
        kept = index.rename(index.with_suffix(".held"))
        try:
            warning = fresh.verify_error_pause(current, START, "")
            assert "This Inkstage folder is incomplete" in warning, warning
            assert str(current.resolve()).casefold() in warning.casefold(), warning
        finally:
            kept.rename(index)
        leftover = current / "server"
        leftover.mkdir()
        try:
            warning = fresh.verify_error_pause(current, START, "")
            assert "contains another Inkstage build" in warning, warning
        finally:
            leftover.rmdir()
        stall, reader_marker = install_reader_probe(runtime, fresh.scratch)
        with offline([current, older], block_outbound):
            originals = {program: files(program) for program in (current, older)}
            primary, instance, elapsed = fresh.start(current)
            print(
                f"Cold start to health and browser request: {elapsed:.2f} seconds",
                flush=True,
            )
            verify_setup_page(fresh, instance)
            duplicate = fresh.entry(current, START)
            assert duplicate.wait(timeout=TIMEOUT) == 0
            assert primary.poll() is None and len(fresh.browser_records()) == 2
            first, second = fresh.browser_records()
            assert first[:2] == second[:2] and first[2] != second[2]
            assert json.loads(fresh.lock.read_bytes())["pid"] == instance["pid"]
            fresh.console(instance["pid"], "mode")
            assert fresh.json("/api/health")["status"] == "ok"
            version = fresh.json("/api/meta")["version"]

            setup_marker = fresh.home / "config/setup-completed"
            assert setup_marker.is_file()
            owner, project = fresh.first_run()
            assert setup_marker.is_file()
            assert project is not None
            cookie = fresh.open_session()
            word_text = "A brass bell rang beside the river."
            word = word_sample(word_text)
            verify_manuscript(fresh, project, cookie, word, word_text)
            identifier = seed_running(fresh, owner, project)
            close_during_word_preview(
                fresh,
                project,
                cookie,
                word,
                primary,
                instance["pid"],
                stall,
                reader_marker,
            )
            assert row(
                fresh.database,
                "SELECT status FROM assist_runs WHERE id=?",
                (identifier,),
            ) == ("interrupted",)

            restarted, next_instance, _ = fresh.start(current)
            restarted_cookie = fresh.open_session()
            assert (
                fresh.json("/api/current-user", cookie=restarted_cookie)["id"] == owner
            )
            backup_dir = fresh.scratch / "备份 copies"
            backup_dir.mkdir()
            cancellation = fresh.backup_from_picker(current)
            assert "Nothing was saved" in cancellation or "没有保存备份" in cancellation
            assert not list(backup_dir.iterdir())
            fresh.backup_from_picker(current, backup_dir)
            (backup,) = backup_dir.glob("*.db")
            assert row(backup, "PRAGMA integrity_check") == ("ok",)
            assert row(backup, "SELECT id FROM users") == (uuid.UUID(owner).hex,)
            fresh.json(
                "/api/projects",
                {"name": "Later", "writing_language": "en"},
                cookie=restarted_cookie,
            )
            assert fresh.entry(current, RESET, "--help").wait(timeout=TIMEOUT) == 0
            assert fresh.entry(current, PROXY, "--help").wait(timeout=TIMEOUT) == 0
            fresh.stop(restarted, next_instance["pid"])
            assert (
                fresh.entry(current, RESTORE, f'--from "{backup}"').wait(
                    timeout=TIMEOUT
                )
                == 0
            )
            assert row(fresh.database, "SELECT count(*) FROM projects") == (1,)
            (safety,) = fresh.database.parent.glob(
                "restore-safety-*/restore-safety-*/inkstage.db"
            )
            assert row(safety, "SELECT count(*) FROM projects") == (2,)
            for name in (START, BACKUP, RESTORE, RESET, PROXY):
                fresh.verify_error_pause(current, name)

            old_process, old_instance, _ = upgrade.start(older)
            assert upgrade.json("/api/meta")["version"] == version
            assert instance["build_id"] != old_instance["build_id"]
            warning = upgrade.verify_error_pause(current, START, "")
            assert (
                "Another Inkstage build is open" in warning
                or "另一个版本的墨台还开着" in warning
            )
            assert old_process.poll() is None and len(upgrade.browser_records()) == 1
            old_owner, _ = upgrade.first_run(owner_only=True)
            upgrade.stop(old_process, old_instance["pid"])
            # Build a pre-0024 database with the packaged migrations.
            subprocess.run(
                [
                    str(payload(older) / "python/python.exe"),
                    "-I",
                    "-B",
                    "-c",
                    "from pathlib import Path\n"
                    "import sys\n"
                    "from alembic import command\n"
                    "from app.core.config import Settings\n"
                    "from app.db.migrations.runner import migration_plan\n"
                    "database = Path(sys.argv[1])\n"
                    "settings = Settings(_env_file=None, data_dir=database.parent, "
                    "database_url=f'sqlite+aiosqlite:///{database.as_posix()}')\n"
                    "config = migration_plan(settings, ())[0].config\n"
                    "command.downgrade(config, sys.argv[2])",
                    str(upgrade.database),
                    old_revision,
                ],
                env=upgrade.env,
                check=True,
                timeout=TIMEOUT,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            assert row(upgrade.database, "SELECT version_num FROM alembic_version") == (
                old_revision,
            )
            new_process, new_instance, _ = upgrade.start(current)
            assert (
                upgrade.json("/api/current-user", cookie=upgrade.open_session())["id"]
                == old_owner
            )
            assert row(upgrade.database, "SELECT version_num FROM alembic_version") == (
                head_revision,
            )
            (before_upgrade,) = (upgrade.home / "data/backups").glob(
                "inkstage-upgrade-*.db"
            )
            assert row(before_upgrade, "SELECT version_num FROM alembic_version") == (
                old_revision,
            )
            upgrade.stop(new_process, new_instance["pid"])
            for program, existing in originals.items():
                assert files(program) == existing, (
                    "Runtime wrote files into the program folder."
                )
            assert not fresh.outbound.exists() and not upgrade.outbound.exists(), (
                "The launcher or server tried to contact a non-loopback address."
            )
    finally:
        fresh.cleanup()
        upgrade.cleanup()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", nargs="?", type=Path)
    parser.add_argument("--block-outbound", action="store_true")
    parser.add_argument("--console", nargs=2)
    args = parser.parse_args()
    if args.console:
        pid, action = args.console
        console(int(pid), action == "close")
        return
    if args.archive is None:
        parser.error("Supply the package ZIP.")
    with tempfile.TemporaryDirectory(prefix="inkstage-test-") as temporary:
        scratch = Path(temporary)
        with zipfile.ZipFile(args.archive) as archive:
            current = scratch / "墨台 新版"
            older = scratch / "墨台 旧版"
            members = [member for member in archive.infolist() if not member.is_dir()]
            assert len(members) <= MAX_PACKAGE_FILES, (
                "The Windows ZIP exceeds the package file budget."
            )
            unpacking = time.perf_counter()
            subprocess.run(
                [
                    str(ROOT / "System32/WindowsPowerShell/v1.0/powershell.exe"),
                    "-NoProfile",
                    "-NonInteractive",
                    "-File",
                    str(Path(__file__).with_name("extract-explorer.ps1").resolve()),
                    str(args.archive.resolve()),
                    str(current),
                    str(len(members)),
                    str(sum(member.file_size for member in members)),
                ],
                check=True,
                timeout=TIMEOUT + 30,
            )
            print(
                f"Explorer extraction: {time.perf_counter() - unpacking:.2f} seconds",
                flush=True,
            )
            archive.extractall(older)
        exercise(current / "Inkstage", older / "Inkstage", scratch, args.block_outbound)
    print("Windows package acceptance passed.", flush=True)


if __name__ == "__main__":
    main()
