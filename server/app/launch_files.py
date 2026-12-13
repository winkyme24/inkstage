"""Private, atomic launcher files and a process-lifetime guard."""

import ctypes
import os
import stat
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import wintypes
from functools import cache
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import csv
    import msvcrt
    import subprocess

    _advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _local_free = _kernel.LocalFree
    _local_free.argtypes = [wintypes.HLOCAL]
    _local_free.restype = wintypes.HLOCAL

    class _SecurityAttributes(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.DWORD),
            ("descriptor", wintypes.LPVOID),
            ("inherit", wintypes.BOOL),
        ]

    _from_sddl = _advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    _from_sddl.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPVOID),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _file_security = _advapi.GetKernelObjectSecurity
    _file_security.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _to_sddl = _advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW
    _to_sddl.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(wintypes.DWORD),
    ]
    _create_file = _kernel.CreateFileW
    _create_file.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_SecurityAttributes),
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    _create_file.restype = wintypes.HANDLE

    @cache
    def _private_sddl() -> str:
        # whoami returns the process token's user SID, independent of UI language.
        whoami = Path(os.environ["SYSTEMROOT"]) / "System32" / "whoami.exe"
        try:
            result = subprocess.check_output(
                [str(whoami), "/user", "/fo", "csv", "/nh"],
                creationflags=subprocess.CREATE_NO_WINDOW,
                stderr=subprocess.DEVNULL,
            )
            sid = next(csv.reader(result.decode("mbcs").splitlines()))[-1]
        except (subprocess.SubprocessError, UnicodeError, StopIteration, IndexError):
            raise PermissionError("Cannot identify the current user") from None
        return f"O:{sid}D:P(A;;FA;;;{sid})"

    @contextmanager
    def _private_descriptor() -> Iterator[wintypes.LPVOID]:
        descriptor = wintypes.LPVOID()
        if not _from_sddl(_private_sddl(), 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield descriptor
        finally:
            _local_free(descriptor)

    def _new_private(path: Path) -> int:
        with _private_descriptor() as descriptor:
            attributes = _SecurityAttributes(
                ctypes.sizeof(_SecurityAttributes), descriptor, 0
            )
            handle = _create_file(str(path), 0xC0000000, 0x7, attributes, 1, 0x80, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)

    def _open_existing(path: Path, flags: int, repair: bool) -> int:
        access = 0xC0000000 if flags & os.O_RDWR else 0x80000000
        if repair:
            access |= 0x40000  # WRITE_DAC
            handle = _create_file(
                str(path), access | 0x80000, 0x7, None, 3, 0x00200000, None
            )
            if handle != wintypes.HANDLE(-1).value:
                return msvcrt.open_osfhandle(handle, flags | os.O_BINARY)
        handle = _create_file(str(path), access, 0x7, None, 3, 0x00200000, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        return msvcrt.open_osfhandle(handle, flags | os.O_BINARY)

    _OWNER_AND_DACL = 0x5

    def _canonical_acl(descriptor: wintypes.LPVOID) -> str:
        sddl = wintypes.LPWSTR()
        if not _to_sddl(descriptor, 1, _OWNER_AND_DACL, ctypes.byref(sddl), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            # Windows may flag a protected DACL as processed for auto inheritance.
            # The owner, protection flag and access entries must still match.
            text = sddl.value or ""
            header, separator, acl = text.partition("D:")
            flags, start, entries = acl.partition("(")
            if start:
                flags = flags.replace("AI", "").replace("AR", "")
            return header + separator + flags + start + entries
        finally:
            _local_free(ctypes.cast(sddl, wintypes.HLOCAL))

    @cache
    def _expected_acl() -> str:
        with _private_descriptor() as descriptor:
            return _canonical_acl(descriptor)

    def _file_acl(fd: int) -> str:
        # Compare the owner and protected DACL of the open handle before reading.
        handle = msvcrt.get_osfhandle(fd)
        size = wintypes.DWORD()
        _file_security(handle, _OWNER_AND_DACL, None, 0, ctypes.byref(size))
        descriptor = ctypes.create_string_buffer(size.value)
        if not _file_security(
            handle, _OWNER_AND_DACL, descriptor, size, ctypes.byref(size)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return _canonical_acl(ctypes.cast(descriptor, wintypes.LPVOID))

    def _check_access(fd: int) -> None:
        if _file_acl(fd) != _expected_acl():
            raise PermissionError("File does not have the launcher ACL")

    def _restrict(fd: int) -> None:
        owner = _file_acl(fd).partition("D:")[0]
        change_owner = owner != _expected_acl().partition("D:")[0]
        # An elevated Windows copy can use Administrators as its default owner.
        # Never take ownership of a file belonging to a different individual.
        if change_owner and (
            owner != "O:BA" or not ctypes.windll.shell32.IsUserAnAdmin()
        ):
            raise PermissionError("File is owned by another user")
        with _private_descriptor() as descriptor:
            present, defaulted = wintypes.BOOL(), wintypes.BOOL()
            dacl = wintypes.LPVOID()
            get_dacl = _advapi.GetSecurityDescriptorDacl
            get_dacl.argtypes = [
                wintypes.LPVOID,
                ctypes.POINTER(wintypes.BOOL),
                ctypes.POINTER(wintypes.LPVOID),
                ctypes.POINTER(wintypes.BOOL),
            ]
            if not get_dacl(
                descriptor,
                ctypes.byref(present),
                ctypes.byref(dacl),
                ctypes.byref(defaulted),
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            new_owner = wintypes.LPVOID()
            info = 0x80000004  # PROTECTED_DACL_SECURITY_INFORMATION | DACL
            if change_owner:
                get_owner = _advapi.GetSecurityDescriptorOwner
                get_owner.argtypes = [
                    wintypes.LPVOID,
                    ctypes.POINTER(wintypes.LPVOID),
                    ctypes.POINTER(wintypes.BOOL),
                ]
                if not get_owner(
                    descriptor, ctypes.byref(new_owner), ctypes.byref(defaulted)
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                info |= 1  # OWNER_SECURITY_INFORMATION
            set_security = _advapi.SetSecurityInfo
            set_security.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.LPVOID,
                wintypes.LPVOID,
                wintypes.LPVOID,
                wintypes.LPVOID,
            ]
            result = set_security(
                msvcrt.get_osfhandle(fd), 1, info, new_owner, None, dacl, None
            )
            if result:
                raise ctypes.WinError(result)

    def try_lock(stream: BinaryIO) -> bool:
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.winerror in {33, 36} or exc.errno == 13:
                return False
            raise
        return True
else:
    import fcntl

    def _new_private(path: Path) -> int:
        return os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)

    def _open_existing(path: Path, flags: int, repair: bool) -> int:
        return os.open(path, flags | os.O_NOFOLLOW)

    def _restrict(fd: int) -> None:
        if os.fstat(fd).st_uid != os.getuid():
            raise PermissionError("File is owned by another user")
        os.fchmod(fd, 0o600)

    def _check_access(fd: int) -> None:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise PermissionError("File is not private to the current user")

    def try_lock(stream: BinaryIO) -> bool:
        try:
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True


def _open_regular(path: Path, *, writable: bool = False, repair: bool = False) -> int:
    flags = os.O_RDWR if writable else os.O_RDONLY
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise PermissionError("Expected a regular file")
    fd = _open_existing(path, flags, repair)
    try:
        opened = os.fstat(fd)
        if (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
            raise PermissionError("File changed while opening")
        return fd
    except BaseException:
        os.close(fd)
        raise


def open_private(path: Path, *, writable: bool = False) -> BinaryIO:
    fd = _open_regular(path, writable=writable)
    try:
        _check_access(fd)
        return os.fdopen(fd, "r+b" if writable else "rb")
    except BaseException:
        os.close(fd)
        raise


def open_for_repair(path: Path, *, writable: bool = False) -> BinaryIO:
    return os.fdopen(
        _open_regular(path, writable=writable, repair=True),
        "r+b" if writable else "rb",
    )


def restrict(stream: BinaryIO) -> None:
    fd = stream.fileno()
    if os.fstat(fd).st_nlink != 1:
        raise PermissionError("File has multiple names")
    _restrict(fd)
    _check_access(fd)


def open_guard(path: Path) -> BinaryIO:
    try:
        return os.fdopen(_new_private(path), "r+b")
    except FileExistsError:
        try:
            return open_private(path, writable=True)
        except PermissionError:
            stream = open_for_repair(path, writable=True)
            try:
                if os.fstat(stream.fileno()).st_size:
                    raise PermissionError("Unexpected guard contents")
                restrict(stream)
                return stream
            except BaseException:
                stream.close()
                raise


def sync_directory(directory: Path) -> None:
    if sys.platform != "win32":
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


@contextmanager
def private_temp(
    directory: Path, *, prefix: str = ".inkstage-"
) -> Iterator[tuple[Path, BinaryIO]]:
    # The private file is created with its final permissions before any bytes exist.
    # An ordinary mkstemp inherits the parent DACL on Windows.
    with tempfile.TemporaryDirectory(prefix=prefix, dir=directory) as temporary:
        path = Path(temporary) / "copy"
        with os.fdopen(_new_private(path), "w+b") as stream:
            yield path, stream


def write_private(path: Path, data: bytes, *, replace: bool = False) -> None:
    with private_temp(path.parent) as (temporary, stream):
        _check_access(stream.fileno())
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()
        if replace:
            os.replace(temporary, path)
        elif os.name == "nt":
            os.rename(temporary, path)
        else:
            os.link(temporary, path)
        sync_directory(path.parent)
