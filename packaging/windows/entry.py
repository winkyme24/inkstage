"""Only the Windows console and folder picker live in this package entry point."""

import ctypes
import sys
from ctypes import wintypes


def disable_quick_edit() -> None:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = (wintypes.DWORD,)
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.GetConsoleMode.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.GetConsoleMode.restype = wintypes.BOOL
    kernel.SetConsoleMode.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.SetConsoleMode.restype = wintypes.BOOL
    handle = kernel.GetStdHandle(-10)  # STD_INPUT_HANDLE
    mode = wintypes.DWORD()
    if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
        extended_flags, quick_edit = 0x80, 0x40
        kernel.SetConsoleMode(handle, (mode.value | extended_flags) & ~quick_edit)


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

    args = sys.argv[1:]
    if args[:1] == ["start"]:
        disable_quick_edit()
    if args == ["backup"]:
        folder = backup_folder()
        if not folder:
            return 0
        args.extend(("--to", folder))
    return launch(args)


if __name__ == "__main__":
    raise SystemExit(main())
