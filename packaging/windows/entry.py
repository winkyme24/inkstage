"""Only the Windows console and folder picker live in this package entry point."""

import ctypes
import msvcrt
import sys
from ctypes import wintypes
from pathlib import Path


def disable_quick_edit() -> None:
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


def backup_folder() -> str:
    import tkinter
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    try:
        return filedialog.askdirectory(parent=root, title="Inkstage", mustexist=True)
    finally:
        root.destroy()


def main() -> int:
    from app.launch import main as launch
    from app.launch_messages import say

    args = sys.argv[1:]
    if args[:1] == ["start"]:
        disable_quick_edit()
    if args == ["backup"]:
        folder = backup_folder()
        if not folder:
            return 0
        args.extend(("--to", folder))
    build = Path(__file__).with_name("版本信息 (Build).txt")
    try:
        _, build_id = build.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        say("build_missing")
        return 1
    return launch(args, build_id=build_id)


if __name__ == "__main__":
    raise SystemExit(main())
