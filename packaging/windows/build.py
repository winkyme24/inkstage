"""Assemble the offline Windows x64 archive from the repository and its locks."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import urllib.request
from collections.abc import Iterator
from email.parser import BytesParser
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PYTHON_ASSET = (
    "cpython-3.12.16+20261211-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
)
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/"
    "download/20261211/" + PYTHON_ASSET.replace("+", "%2B")
)
PYTHON_SHA256 = "7e10570ab4d0c7b21560f86ddf8b2214f4192a9ec4428c57b8250adab68755cd"


def run(*args: str, cwd: Path = ROOT, capture: bool = False) -> bytes:
    return (
        subprocess.run(
            args, cwd=cwd, check=True, stdout=subprocess.PIPE if capture else None
        ).stdout
        or b""
    )


def unpack_python(cache: Path, destination: Path) -> None:
    archive = cache / PYTHON_ASSET
    if not archive.is_file():
        temporary = archive.with_suffix(".download")
        with urllib.request.urlopen(PYTHON_URL, timeout=60) as response:
            with temporary.open("wb") as output:
                shutil.copyfileobj(response, output)
        temporary.replace(archive)
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != PYTHON_SHA256:
            raise SystemExit("The pinned Python archive failed SHA-256 verification.")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r:gz") as bundle:
            bundle.extractall(destination, filter="data")
    if not (destination / "python/python.exe").is_file():
        raise SystemExit("Python archive is missing its Windows interpreter.")


def license_files(directory: Path) -> Iterator[Path]:
    for path in directory.iterdir():
        if path.is_file() and path.name.upper().startswith(
            ("LICENSE", "LICENCE", "COPYING", "NOTICE")
        ):
            yield path


def python_licenses(site: Path, destination: Path) -> None:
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
        for source in sorted(copies):
            if not source.resolve().is_relative_to(distribution.resolve()):
                raise SystemExit(f"Unsafe licence file in {distribution.name}")
            target_file = target / source.relative_to(distribution)
            target_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target_file)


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
    python_licenses(site, package / "Licenses/Python packages")
    # CPython's site module interprets this relative to site-packages after relocation.
    (site / "inkstage.pth").write_text("../../../server\n", encoding="ascii")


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
    shutil.copytree(web / "dist", package / "server/web")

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
        if name:
            destination = package / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
    for name in ("alembic.ini", "pyproject.toml"):
        shutil.copyfile(ROOT / "server" / name, package / "server" / name)
    for name in (
        "policy.yaml",
        "models.example.yaml",
        "pricing.example.yaml",
        "presets.yaml",
    ):
        if not (package / "server/config" / name).is_file():
            raise SystemExit(
                f"The package is missing the default configuration {name}."
            )


def build(output: Path, cache: Path) -> Path:
    output.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    version = tomllib.loads(
        (ROOT / "server/pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]
    with tempfile.TemporaryDirectory(prefix="inkstage-build-") as scratch_path:
        scratch = Path(scratch_path)
        package = scratch / "Inkstage"
        package.mkdir()
        unpack_python(cache, package)
        install_python_dependencies(package, scratch)
        copy_tracked_server(package)
        build_web(package)
        for name in (
            "Start Inkstage.cmd",
            "Back up.cmd",
            "Restore Inkstage.cmd",
            "Reset password.cmd",
            "Read me.txt",
            "Read me.zh-CN.txt",
            "entry.py",
        ):
            shutil.copyfile(HERE / name, package / name)
        shutil.copyfile(ROOT / "LICENSE", package / "LICENSE")
        print(
            "Runtime Python SHA-256:",
            PYTHON_SHA256,
            flush=True,
        )
        archive = output / f"Inkstage-{version}-Windows-x64.zip"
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
    return archive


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
