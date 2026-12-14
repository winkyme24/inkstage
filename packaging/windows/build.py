"""Assemble the offline Windows x64 archive from the repository and its locks."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request
import zipfile
from collections import Counter
from collections.abc import Iterator
from email.parser import BytesParser
from pathlib import Path
from typing import Any

from layout import BUILD, ENTRIES, FILES, METADATA, PAYLOAD_PREFIX

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PYTHON_ASSET = (
    "cpython-3.12.16+20261211-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
)
PYTHON_RELEASE = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261211/"
)
PYTHON_SHA256 = "7e10570ab4d0c7b21560f86ddf8b2214f4192a9ec4428c57b8250adab68755cd"
NOTICE_ASSET = "cpython-3.12.16+20261211-x86_64-pc-windows-msvc-pgo-full.tar.zst"
NOTICE_SHA256 = "613f47f3b8b8631f705b31381b27ddfa53edd9c9b744b0fa50dc1bd9dd285016"
SERVER_ARCHIVE = "server/app.zip"
# Leave several hundred files for migrations and dependency updates over a year.
MAX_PACKAGE_FILES = 2700


def run(*args: str, cwd: Path = ROOT, capture: bool = False) -> bytes:
    return (
        subprocess.run(
            args, cwd=cwd, check=True, stdout=subprocess.PIPE if capture else None
        ).stdout
        or b""
    )


def verified_archive(cache: Path, asset: str, expected: str) -> Path:
    archive = cache / asset
    if not archive.is_file():
        temporary = archive.with_suffix(".download")
        url = PYTHON_RELEASE + asset.replace("+", "%2B")
        with urllib.request.urlopen(url, timeout=60) as response:
            with temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
        temporary.replace(archive)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != expected:
            raise SystemExit(f"The pinned archive {asset} failed SHA-256 verification.")
    return archive


def unpack_python(cache: Path, destination: Path) -> None:
    archive = verified_archive(cache, PYTHON_ASSET, PYTHON_SHA256)
    with tarfile.open(archive, mode="r:gz") as bundle:
        bundle.extractall(destination, filter="data")
    if not (destination / "python/python.exe").is_file():
        raise SystemExit("Python archive is missing its Windows interpreter.")


def license_files(directory: Path) -> Iterator[Path]:
    for path in directory.iterdir():
        if path.is_file() and path.name.upper().startswith(
            ("LICENSE", "LICENCE", "COPYING", "NOTICE")
        ):
            yield path


def python_licenses(site: Path, destination: Path) -> dict[Path, list[str]]:
    natives = {}
    supplements = {
        path.name: path for path in (HERE / "wheel-licenses").iterdir() if path.is_dir()
    }
    for distribution in sorted(site.glob("*.dist-info")):
        info = BytesParser().parsebytes((distribution / "METADATA").read_bytes())
        target = destination / distribution.name.removesuffix(".dist-info")
        target.mkdir(parents=True)
        license_dir = distribution / "licenses"
        copies = set(license_files(distribution))
        copies.update(path for path in license_dir.rglob("*") if path.is_file())
        for name in info.get_all("License-File", []):
            relative = Path(name)
            if relative.anchor or ".." in relative.parts:
                raise SystemExit(f"Unsafe licence path in {distribution.name}")
            source = license_dir / relative
            if not source.is_file():
                source = distribution / relative
            copies.add(source)
        if not copies:
            raise SystemExit(f"No licence file in {distribution.name}")
        notices = []
        for source in sorted(copies):
            if not source.resolve().is_relative_to(distribution.resolve()):
                raise SystemExit(f"Unsafe licence file in {distribution.name}")
            target_file = target / source.relative_to(distribution)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target_file)
            notices.append(target_file.relative_to(destination.parent).as_posix())
        if supplement := supplements.pop(target.name, None):
            for source in sorted(supplement.glob("LICENSE.*.txt")):
                target_file = target / source.name
                shutil.copyfile(source, target_file)
                notices.append(target_file.relative_to(destination.parent).as_posix())
        with (distribution / "RECORD").open(encoding="utf-8", newline="") as record:
            for name, *_ in csv.reader(record):
                path = (site / name).resolve()
                if path.suffix.lower() in {".dll", ".pyd"}:
                    if path in natives:
                        raise SystemExit(f"Multiple wheels claim {name}")
                    natives[path] = notices
    if supplements:
        raise SystemExit(
            f"Review the native licence inventory for {', '.join(supplements)}"
        )
    shutil.copyfile(
        HERE / "wheel-licenses/README.md",
        destination.parent / "Bundled wheel components.md",
    )
    return natives


def native_licenses(package: Path, cache: Path, wheels: dict[Path, list[str]]) -> None:
    archive = verified_archive(cache, NOTICE_ASSET, NOTICE_SHA256)
    runtime: dict[str, list[str]] = json.loads(
        (HERE / "runtime-licenses.json").read_bytes()
    )
    root = package / "Licenses/Python runtime"
    root.mkdir(parents=True)
    for name in sorted({name for notices in runtime.values() for name in notices}):
        if name == "LICENSE.runtime.txt":
            content = (package / "python/LICENSE.txt").read_bytes()
        else:
            content = run(
                "tar.exe", "-xOf", str(archive), f"python/licenses/{name}", capture=True
            )
        if not content.strip():
            raise SystemExit(f"Empty Python runtime licence {name}")
        (root / name).write_bytes(content)

    inventory = {}
    for path in sorted(package.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in {".dll", ".pyd"}:
            continue
        relative = path.relative_to(package).as_posix()
        if wheel := wheels.get(path.resolve()):
            inventory[relative] = ", ".join(wheel)
        elif notices := runtime.get(relative):
            inventory[relative] = ", ".join(
                f"Python runtime/{name}" for name in notices
            )
        else:
            raise SystemExit(f"Shipped native file has no named licence: {relative}")
    (package / "Licenses/Native files.txt").write_text(
        "".join(f"{binary}: {notices}\n" for binary, notices in inventory.items()),
        encoding="utf-8",
    )


def install_python_dependencies(package: Path, scratch: Path) -> None:
    python = package / "python/python.exe"
    site = package / "python/Lib/site-packages"
    requirements = scratch / "requirements.txt"
    run(
        "uv",
        "export",
        "--locked",
        "--no-dev",
        "--no-emit-project",
        "--output-file",
        str(requirements),
        cwd=ROOT / "server",
        capture=True,
    )
    run(
        "uv",
        "pip",
        "install",
        "--python",
        str(python),
        "--target",
        str(site),
        "--require-hashes",
        "--only-binary",
        ":all:",
        "-r",
        str(requirements),
    )
    # CPython's site module interprets this relative to site-packages after relocation.
    (site / "inkstage.pth").write_text(f"../../../{SERVER_ARCHIVE}\n", encoding="ascii")


def web_dependencies(tree: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    for name, package in tree.get("dependencies", {}).items():
        yield name, package
        yield from web_dependencies(package)


def build_web(package: Path) -> None:
    web = ROOT / "web"
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise SystemExit("Install the version of pnpm named in web/package.json.")
    expected = json.loads((web / "package.json").read_bytes())["packageManager"]
    if run(pnpm, "--version", capture=True).decode().strip() != expected.split("@")[1]:
        raise SystemExit(f"Use {expected} to build the web application.")
    run(pnpm, "install", "--frozen-lockfile", cwd=web)
    run(pnpm, "build", cwd=web)
    shutil.copytree(
        web / "dist", package / "server/web", ignore=shutil.ignore_patterns("*.map")
    )

    trees = json.loads(
        run(
            pnpm,
            "list",
            "--prod",
            "--depth",
            "Infinity",
            "--json",
            cwd=web,
            capture=True,
        )
    )
    packages = dict(
        ((name, entry["version"]), Path(entry["path"]))
        for tree in trees
        for name, entry in web_dependencies(tree)
    )
    vite = web / "node_modules/vite"
    # Vite contributes the module preload shim to the shipped JS.
    packages["vite", json.loads((vite / "package.json").read_bytes())["version"]] = vite
    for (name, version), source in sorted(packages.items()):
        target = (
            package / "Licenses/Web packages" / f"{name.replace('/', '-')}-{version}"
        )
        target.mkdir(parents=True)
        copies = list(license_files(source))
        if not copies:
            raise SystemExit(f"No licence file in {name}@{version}")
        for notice in copies:
            shutil.copyfile(notice, target / notice.name)


def copy_tracked_server(package: Path) -> None:
    # Do not copy ignored configuration or database files from a developer checkout.
    paths = run("git", "ls-files", "-z", "server/app", "server/config", capture=True)
    for name in paths.decode("utf-8").split("\0"):
        if name and Path(name).name != "ruff.toml":
            destination = package / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
    for name in ("alembic.ini", "pyproject.toml"):
        shutil.copyfile(ROOT / "server" / name, package / "server" / name)
    for name in (
        "policy.yaml",
        "models.example.yaml",
        "pricing.example.yaml",
        "pricing.yaml",
        "presets.yaml",
    ):
        if not (package / "server/config" / name).is_file():
            raise SystemExit(
                f"The package is missing the default configuration {name}."
            )


def trim_python(package: Path) -> None:
    python = package / "python"
    lib = python / "Lib"
    site = lib / "site-packages"
    folders = [
        lib / "ensurepip",
        lib / "idlelib",
        lib / "test",
        lib / "turtledemo",
        site / "pip",
        site / "include",
        site / "alembic/testing",
        site / "sqlalchemy/testing",
        python / "include",
        python / "libs",
        python / "tcl/nmake",
    ]
    folders.extend(site.glob("pip-*.dist-info"))
    for pattern in ("tk*/demos", "tix*/demos"):
        folders.extend((python / "tcl").glob(pattern))
    folders.extend(path for path in lib.rglob("tests") if path.is_dir())
    for path in folders:
        if not path.resolve().is_relative_to(package.resolve()):
            raise SystemExit(f"Cannot trim outside the package: {path.name}")
        if path.is_dir():
            shutil.rmtree(path)
    for path in (python / "DLLs").glob("_test*.pyd"):
        path.unlink()
    (python / "DLLs/_ctypes_test.pyd").unlink(missing_ok=True)
    for path in (python / "Scripts").glob("pip*.exe"):
        path.unlink()
    for path in (site / "bin").glob("*.exe"):
        path.unlink()
    # Alembic imports the dialect implementations eagerly. Provisioning modules
    # are used by SQLAlchemy's test harness and can be dropped independently.
    for path in (site / "sqlalchemy/dialects").glob("*/provision.py"):
        path.unlink()
    for pattern in ("tcl*/msgs/*.msg", "tk*/msgs/*.msg"):
        for path in (python / "tcl").glob(pattern):
            if path.stem.split("_", 1)[0] not in {"en", "zh", "root"}:
                path.unlink()
    for wheel in ("asyncpg", "greenlet", "sqlalchemy"):
        for path in (site / wheel).rglob("*"):
            if path.is_file() and path.suffix in {
                ".asm",
                ".c",
                ".cmd",
                ".cpp",
                ".h",
                ".hpp",
                ".obj",
                ".pxd",
                ".pxi",
                ".pyx",
            }:
                path.unlink()
    for pattern in ("*.pyi", "*.pyc"):
        for path in lib.rglob(pattern):
            path.unlink()


def compile_python(package: Path) -> None:
    # Retain source for tracebacks and Alembic. Strip staging paths from code objects.
    run(
        str(package / "python/python.exe"),
        "-I",
        "-m",
        "compileall",
        "-q",
        "-f",
        "-j",
        "2",
        "--invalidation-mode",
        "unchecked-hash",
        "-s",
        str(package),
        str(package / "python/Lib"),
        str(package / "server/app"),
    )


def add_module(bundle: zipfile.ZipFile, file: Path, relative: Path) -> Path:
    cache = file.parent / "__pycache__" / f"{file.stem}.cpython-312.pyc"
    bundle.write(file, relative.as_posix())
    bundle.write(cache, relative.with_suffix(".pyc").as_posix())
    return cache


def archive_modules(source: Path, output: Path, on_disk: set[str]) -> None:
    """Pack modules next to their importable bytecode. ZIP_STORED permits early boot."""
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as bundle:
        for item in sorted(source.iterdir()):
            if item.name in on_disk:
                continue
            if item.is_dir() and (
                item.name.endswith(".dist-info") or (item / "__init__.py").is_file()
            ):
                if not item.resolve().is_relative_to(source.resolve()):
                    raise SystemExit(f"Cannot pack outside the package: {item.name}")
                for file in sorted(item.rglob("*")):
                    if "__pycache__" in file.parts:
                        continue
                    relative = file.relative_to(source)
                    if file.is_file() and file.suffix == ".py":
                        add_module(bundle, file, relative)
                    else:
                        bundle.write(file, relative.as_posix())
                shutil.rmtree(item)
            elif item.is_file() and item.suffix == ".py":
                cache = add_module(bundle, item, Path(item.name))
                item.unlink()
                cache.unlink()


def archive_server(package: Path) -> None:
    server = package / "server"
    migrations = server / "app/db/migrations"
    modules = [
        path.relative_to(server)
        for path in sorted((server / "app").rglob("*.py"))
        if path != migrations / "env.py"
        and not path.is_relative_to(migrations / "versions")
    ]
    with zipfile.ZipFile(package / SERVER_ARCHIVE, "w", zipfile.ZIP_STORED) as archive:
        # zipimport needs directory entries for implicit namespace packages.
        for directory in sorted(
            {parent for path in modules for parent in path.parents} - {Path(".")}
        ):
            archive.mkdir(directory.as_posix())
        for relative in modules:
            module = server / relative
            cache = add_module(archive, module, relative)
            cache.unlink()
            module.unlink()


def compact_python(package: Path) -> None:
    python = package / "python"
    lib = python / "Lib"
    site = lib / "site-packages"
    # Native extensions, CA certificates and Alembic templates need real paths.
    native = {
        path.relative_to(site).parts[0]
        for path in site.rglob("*")
        if path.suffix.lower() in {".pyd", ".dll"}
    }
    archive_modules(site, site / "packages.zip", native | {"alembic", "certifi"})
    with (site / "inkstage.pth").open("a", encoding="ascii") as pth:
        pth.write("packages.zip\n")
    archive_modules(
        lib, python / "python312.zip", {"site-packages", "os.py", "tkinter", "venv"}
    )


def write_wrappers(root: Path, payload: Path) -> None:
    essentials = (
        "python/python.exe",
        "python/python312.dll",
        "python/python312.zip",
        "python/vcruntime140.dll",
        "python/vcruntime140_1.dll",
        SERVER_ARCHIVE,
        "entry.py",
        METADATA,
    )
    guard = [f'set "INKSTAGE_PAYLOAD=%~dp0{payload.name}"']
    for name in essentials:
        windows = name.replace("/", "\\")
        size = (payload / name).stat().st_size
        guard += [
            f'if not exist "%INKSTAGE_PAYLOAD%\\{windows}" goto incomplete',
            f'for %%I in ("%INKSTAGE_PAYLOAD%\\{windows}") '
            f'do if not "%%~zI"=="{size}" goto incomplete',
        ]
    failure = (
        "\n:incomplete\nchcp 65001 >nul\n"
        'echo 墨台文件夹不完整："%~dp0"\n'
        "echo 请先把整个压缩包解压到一个新文件夹，再双击启动。\n"
        'echo This Inkstage folder is incomplete: "%~dp0"\n'
        "echo Extract the ZIP to a new folder first, then double-click Start.\n"
        "pause\nexit /b 1\n"
    )
    for source, name in FILES.items():
        if not source.endswith(".cmd"):
            shutil.copyfile(HERE / source, root / name)
            continue
        wrapper = (HERE / source).read_text(encoding="utf-8")
        wrapper = wrapper.replace("%~dp0python", r"%INKSTAGE_PAYLOAD%\python")
        wrapper = wrapper.replace("%~dp0entry.py", r"%INKSTAGE_PAYLOAD%\entry.py")
        wrapper = wrapper.replace(
            "setlocal\n", "setlocal\n" + "\n".join(guard) + "\n", 1
        )
        (root / name).write_text(wrapper + failure, encoding="utf-8", newline="\r\n")


def build(output: Path, cache: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    version = tomllib.loads(
        (ROOT / "server/pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    revision = run("git", "rev-parse", "HEAD", capture=True).decode("ascii").strip()
    with tempfile.TemporaryDirectory(prefix="inkstage-build-") as scratch_path:
        scratch = Path(scratch_path)
        root = scratch / "Inkstage"
        package = root / f"{PAYLOAD_PREFIX}{revision[:12]}"
        package.mkdir(parents=True)
        unpack_python(cache, package)
        install_python_dependencies(package, scratch)
        trim_python(package)
        wheels = python_licenses(
            package / "python/Lib/site-packages", package / "Licenses/Python packages"
        )
        copy_tracked_server(package)
        build_web(package)
        shutil.copyfile(HERE / "entry.py", package / "entry.py")
        (root / BUILD).write_text(f"Inkstage {version}\n{revision}\n", encoding="utf-8")
        native_licenses(package, cache, wheels)
        compile_python(package)
        compact_python(package)
        archive_server(package)
        shutil.copyfile(ROOT / "LICENSE", root / "LICENSE")
        files = {
            path.relative_to(package).as_posix(): path.stat().st_size
            for path in sorted(package.rglob("*"))
            if path.is_file()
        }
        (package / METADATA).write_text(
            json.dumps(
                {"build_id": revision, "entries": ENTRIES, "files": files},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        write_wrappers(root, package)
        inventory = package_inventory(root, package)
        count = inventory.total()
        if count > MAX_PACKAGE_FILES:
            raise SystemExit(
                f"The Windows package has {count} files. "
                f"The limit is {MAX_PACKAGE_FILES}."
            )
        print(
            "Runtime Python SHA-256:",
            PYTHON_SHA256,
            flush=True,
        )
        archive = output / f"Inkstage-{version}+{revision[:12]}-Windows-x64.zip"
        with tempfile.TemporaryDirectory(
            prefix=".inkstage-zip-", dir=output
        ) as staging:
            staged = Path(
                shutil.make_archive(
                    str(Path(staging) / "package"), "zip", scratch, "Inkstage"
                )
            )
            staged.replace(archive)
    print(f"Package ZIP bytes: {archive.stat().st_size}", flush=True)
    print(f"Package files: {count}", flush=True)
    print("Package file inventory:", flush=True)
    for group, files in inventory.most_common():
        print(f"  {group}: {files}")
    return archive


def package_inventory(root: Path, payload: Path) -> Counter[str]:
    inventory: Counter[str] = Counter()
    for file in sorted(root.rglob("*")):
        if not file.is_file():
            continue
        if file.parent == root:
            inventory["Launcher and release files"] += 1
            continue
        parts = file.relative_to(payload).parts
        if parts[:3] == ("python", "Lib", "site-packages"):
            group = f"Wheels/{parts[3]}"
        elif parts[:2] == ("python", "tcl"):
            group = f"Tcl/{parts[2]}"
        else:
            group = "/".join(parts[:2])
        inventory[group] += 1
    return inventory


def main() -> None:
    if os.name != "nt":
        raise SystemExit("Build this package on Windows.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--cache", type=Path, default=Path(tempfile.gettempdir()))
    args = parser.parse_args()
    build(args.output.resolve(), args.cache.resolve())


if __name__ == "__main__":
    main()
