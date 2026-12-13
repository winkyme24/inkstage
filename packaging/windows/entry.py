"""Only the Windows console and folder picker live in this package entry point."""

import json
import re
import sys
from pathlib import Path


def disable_quick_edit() -> None:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetConsoleMode.restype = wintypes.BOOL
    kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.SetConsoleMode.restype = wintypes.BOOL
    try:
        # The console can still use Quick Edit when stdin is redirected.
        with open("CONIN$", "rb") as console:
            handle = msvcrt.get_osfhandle(console.fileno())
            mode = wintypes.DWORD()
            if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
                extended_flags, quick_edit = 0x80, 0x40
                kernel.SetConsoleMode(
                    handle, (mode.value | extended_flags) & ~quick_edit
                )
    except OSError:
        # A non-interactive call may have no console.
        pass


def backup_folder(title: str) -> str:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    try:
        return filedialog.askdirectory(parent=root, title=title, mustexist=True)
    finally:
        root.destroy()


def main() -> int:
    payload = Path(__file__).resolve().parent
    root = payload.parent
    manifest = payload / "inkstage-package.json"
    other_payloads = any(
        path != payload and re.fullmatch(r"build-[a-f0-9]{12}", path.name)
        for path in root.iterdir()
    )
    if other_payloads or (root / "python").exists() or (root / "server").exists():
        print(f"此文件夹里有其他版本的墨台：{root}。请把压缩包解压到新的空文件夹。")
        print(
            f"This folder contains another Inkstage build: {root}. "
            "Extract to a new empty folder."
        )
        return 1

    incomplete = manifest
    try:
        package = json.loads(manifest.read_text(encoding="utf-8"))
        build_id = package["build_id"]
        if payload.name != f"build-{build_id[:12]}":
            raise ValueError
        for name, size in package["files"].items():
            incomplete = payload / name
            if incomplete.stat().st_size != size:
                raise ValueError
    except (OSError, ValueError, KeyError, TypeError):
        print(
            f"墨台文件夹不完整：{root}，缺少或未完整解压 {incomplete.name}。"
            "请重新解压到新的空文件夹。"
        )
        print(
            f"This Inkstage folder is incomplete: {root}. "
            "Extract the whole ZIP into a new empty folder."
        )
        return 1

    from app.launch_messages import EntryNames, message, say, use_entry_names

    entries = EntryNames(**package["entries"])
    args = sys.argv[1:]
    if args[:1] == ["start"]:
        disable_quick_edit()
    if args == ["backup"]:
        with use_entry_names(entries):
            say("backup_picker")
            folder = backup_folder(message("backup_picker"))
            if not folder:
                say("backup_cancelled")
                return 0
        args.extend(("--to", folder))
    from app.launch import main as launch

    return launch(args, build_id=build_id, entries=entries)


if __name__ == "__main__":
    raise SystemExit(main())
