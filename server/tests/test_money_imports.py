import subprocess
import sys
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from app.core.config import SERVER_DIR
from app.db.types import nusd_to_usd_str, usd_to_nusd


@pytest.mark.parametrize(
    "value",
    [0, 1, -1, 1_000_000_000, 12_300_000, 2**63 - 1, -(2**63)],
)
def test_money_roundtrip(value: int) -> None:
    assert usd_to_nusd(Decimal(nusd_to_usd_str(value))) == value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0.00000000049", 0),
        ("0.0000000005", 1),
        ("-0.0000000005", -1),
        ("1.0000000005", 1_000_000_001),
        ("-1.0000000005", -1_000_000_001),
    ],
)
def test_half_up(value: str, expected: int) -> None:
    assert usd_to_nusd(Decimal(value)) == expected


def test_money_independent_of_decimal_context() -> None:
    with localcontext() as context:
        context.prec = 3
        assert usd_to_nusd(Decimal("123456789.123456789")) == 123456789123456789
        assert nusd_to_usd_str(123456789123456789) == "123456789.123456789"


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_money_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        usd_to_nusd(Decimal(value))


@pytest.mark.parametrize("sdk", ["openai", "anthropic"])
def test_banned_import(tmp_path: Path, sdk: str) -> None:
    source = tmp_path / "forbidden.py"
    source.write_text(f"import {sdk}\n", encoding="utf-8")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--config",
            str(SERVER_DIR / "pyproject.toml"),
            "--select",
            "TID251",
            str(source),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert "TID251" in result.stdout


def test_provider_directory_is_only_exception() -> None:
    for filename, expected in [
        ("app/ai/providers/example.py", 0),
        ("app/ai/router.py", 1),
        ("app/services/example.py", 1),
    ]:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--select",
                "TID251",
                "--stdin-filename",
                filename,
                "-",
            ],
            input="import openai\n",
            cwd=SERVER_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == expected, result.stdout


def test_cli_help() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.cli", "--help"],
        cwd=SERVER_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "usage: inkstage" in result.stdout
