"""Check that the preview workflows pin Rust 1.97.0, run ``--locked`` and log versions.

Check direct cargo build commands with optional env and NAME=value prefixes, and
that each preview build job echoes the commit SHA, ``rustc -Vv`` and ``cargo -V``
instead of sending them to ``/dev/null`` or only to ``$GITHUB_OUTPUT``.
This static check does not evaluate workflow conditions or shell expressions.

Usage:
  python3 scripts/ci/check_preview_toolchain.py

Exit code 0: all preview workflows satisfy the requirements.
Exit code 1: one or more rules broken.
"""

import re
import shlex
import sys
from pathlib import Path
from typing import Tuple

if __package__:
    from .check_web_workflow import job_block
else:
    from check_web_workflow import job_block

REPO = Path(__file__).resolve().parent.parent.parent
PREVIEW_WF = REPO / ".github" / "workflows" / "fangcun-preview.yml"
MACOS_WF = REPO / ".github" / "workflows" / "fangcun-macos.yml"
JOBS = {PREVIEW_WF.name: "windows-x64", MACOS_WF.name: "build"}
TOOLCHAIN = "dtolnay/rust-toolchain@1.97.0"


def step_lines(block):
    """Read step-level uses, inline run and literal run blocks in these jobs."""
    in_script = False
    for line in block.partition("\n    steps:")[2].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line.startswith("      "):
            break
        if line.startswith("          "):
            if in_script:
                yield "run", line.strip()
            continue
        in_script = False
        field = re.fullmatch(r"      (?:- |  )(uses|run):\s*(.*)", line)
        if field:
            key, value = field.groups()
            if key == "run" and re.fullmatch(r"\|[+-]?\s*(?:#.*)?", value):
                in_script = True
            else:
                quoted = re.fullmatch(r"""(["'])(.*?)\1(?:\s+#.*)?""", value.strip())
                if quoted:
                    value = quoted.group(2)
                elif key == "uses":
                    value = value.partition(" #")[0].strip()
                yield key, value


def commands(line):
    """Split simple commands so an adjacent echo cannot supply --locked."""
    words = shlex.shlex(line, posix=True, punctuation_chars=";&|")
    words.whitespace_split = True
    args = []
    for word in words:
        if word in (";", "&", "&&", "|", "||"):
            yield args
            args = []
        else:
            args.append(word)
    yield args


def unlogged(steps):
    """Log items this job does not print to its build log."""
    runs = [value for key, value in steps if key == "run"]
    echoed = any(
        re.match(r"echo\b", line)
        and ">" not in line
        and re.search(r"\$\(git rev-parse HEAD\)|\$\{\{\s*github\.sha\s*\}\}", line)
        for line in runs
    )
    found = {
        "commit SHA": echoed,
        "rustc -Vv": any(re.fullmatch(r"rustc -Vv", line) for line in runs),
        "cargo -V": any(re.fullmatch(r"cargo -V", line) for line in runs),
    }
    return [name for name, ok in found.items() if not ok]


def check_workflow(path: Path) -> Tuple[bool, str]:
    job = JOBS.get(path.name)
    if not job:
        return False, f"{path.name} has no known preview build job"
    block = job_block(path.read_text(encoding="utf-8"), job)
    steps = list(step_lines(block))
    pinned = built = False
    for key, value in steps:
        if key == "uses":
            if value.startswith("dtolnay/rust-toolchain@"):
                pinned = value == TOOLCHAIN
        elif re.search(r"\bcargo\s+build\b", value):
            try:
                for args in commands(value):
                    start = 1 if args[:1] == ["env"] else 0
                    while start < len(args) and re.match(r"[A-Za-z_][A-Za-z0-9_]*=", args[start]):
                        start += 1
                    args = args[start:]
                    if args[:2] != ["cargo", "build"]:
                        continue
                    if not pinned:
                        return False, f"{path.name} must pin {TOOLCHAIN} before cargo build"
                    options = args[2:args.index("--")] if "--" in args else args[2:]
                    if "--locked" not in options:
                        return False, f"{path.name} has a cargo build without --locked"
                    built = True
            except ValueError as error:
                return False, f"{path.name} cannot parse cargo build: {error}"
    if not built:
        return False, f"{path.name} has no cargo build in {job}"
    missing = unlogged(steps)
    if missing:
        return False, f"{path.name} does not echo {', '.join(missing)} in {job}"
    return True, ""


def main() -> int:
    results = []
    for wf in (PREVIEW_WF, MACOS_WF):
        ok, msg = check_workflow(wf)
        results.append((wf.name, ok, msg))
    failed = [r for r in results if not r[1]]
    if failed:
        for name, ok, msg in failed:
            print(f"FAIL {name}: {msg}", file=sys.stderr)
        return 1
    print("OK: both preview workflows pin Rust 1.97.0, run --locked and log commit, rustc and cargo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
