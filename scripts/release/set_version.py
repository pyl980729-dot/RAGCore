#!/usr/bin/env python3
from __future__ import annotations

import argparse
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = REPO_ROOT / "ragcore" / "_version.py"
# ragcore-cli is released in lockstep with ragcore: same version, and
# ragcore pins exactly that version of it.
CLI_VERSION_FILE = REPO_ROOT / "ragcore-cli" / "ragcore_cli" / "_version.py"
PYPROJECT_FILE = REPO_ROOT / "pyproject.toml"
CLI_PIN_PATTERN = r'^(\s*)"ragcore-cli==[^"]*",$'


def normalize_core_version(raw_version: str) -> str:
    if raw_version.startswith("v") and len(raw_version) > 1:
        return raw_version[1:]
    return raw_version


def update_assignment(
    content: str, name: str, value: str, path: Path = VERSION_FILE
) -> str:
    pattern = rf'^{name}\s*=\s*"[^"]*"$'
    updated, count = re.subn(
        pattern,
        f'{name} = "{value}"',
        content,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(f"Could not update {name} in {path}")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description="Update RAGCore version constants.")
    parser.add_argument(
        "--core-version",
        required=True,
        help="Core package version. A leading 'v' is stripped automatically.",
    )
    parser.add_argument(
        "--api-version",
        help="Optional API compatibility version override.",
    )
    args = parser.parse_args()

    core_version = normalize_core_version(args.core_version)
    content = VERSION_FILE.read_text(encoding="utf-8")
    content = update_assignment(content, "__version__", core_version)
    if args.api_version is not None:
        content = update_assignment(content, "__api_version__", args.api_version)

    cli_content = CLI_VERSION_FILE.read_text(encoding="utf-8")
    cli_content = update_assignment(
        cli_content, "__version__", core_version, CLI_VERSION_FILE
    )

    pyproject = PYPROJECT_FILE.read_text(encoding="utf-8")
    pyproject, count = re.subn(
        CLI_PIN_PATTERN,
        rf'\g<1>"ragcore-cli=={core_version}",',
        pyproject,
        count=1,
        flags=re.MULTILINE,
    )
    if count != 1:
        raise ValueError(f"Could not update the ragcore-cli pin in {PYPROJECT_FILE}")

    VERSION_FILE.write_text(content, encoding="utf-8")
    CLI_VERSION_FILE.write_text(cli_content, encoding="utf-8")
    PYPROJECT_FILE.write_text(pyproject, encoding="utf-8")

    print(f"Updated {VERSION_FILE}")
    print(f"Updated {CLI_VERSION_FILE}")
    print(f"Updated {PYPROJECT_FILE} (ragcore-cli=={core_version})")
    print(f"__version__={core_version}")
    if args.api_version is not None:
        print(f"__api_version__={args.api_version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
