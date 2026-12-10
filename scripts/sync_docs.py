"""Refresh the generated sections of the repository's four Markdown guides."""

from __future__ import annotations

import argparse
import hashlib
import io
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from doc_facts import render_facts

ROOT = Path(__file__).resolve().parents[1]
DOCS = ("README.md", "setup.md", "AGENTS.md", "decision.md")
START = "<!-- saathi-docs:start -->"
END = "<!-- saathi-docs:end -->"
JOURNAL = "<!-- saathi-docs:commit-history -->"
IST = timezone(timedelta(hours=5, minutes=30))


def git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=ROOT, input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def git_paths(*args: str) -> list[str]:
    return [path for path in git(*args).decode("utf-8", errors="surrogateescape").split("\0") if path]


def is_source(path: str) -> bool:
    return path in {"requirements.txt", "workers.json", "Saathi.bat", ".gitignore"} or (
        "/" not in path and Path(path).suffix in {".py", ".js", ".ts", ".sh"}
    ) or (
        path.startswith(("saathi/", "frontend/", "tests/", "scripts/", ".githooks/"))
        and Path(path).suffix not in {".md", ".pyc"}
        and not path.startswith(("frontend/dist/", "frontend/node_modules/"))
    )


def working_bytes(path: str) -> bytes:
    file = ROOT / path
    if file.is_symlink() or not file.resolve().is_relative_to(ROOT) or not file.is_file():
        raise ValueError(f"Expected a regular repository file at {path}")
    return file.read_bytes()


def normalized(content: bytes) -> bytes:
    return content.replace(b"\r\n", b"\n")


def index_contents(paths: list[str]) -> dict[str, bytes]:
    entries = {}
    wanted = set(paths)
    for line in git_paths("ls-files", "--stage", "-z"):
        metadata, path = line.split("\t", 1)
        if path not in wanted:
            continue
        mode, blob, stage = metadata.split()
        if stage != "0" or not mode.startswith("100"):
            raise ValueError(f"Resolve conflicts or use a regular file at {path}")
        entries[path] = blob
    ids = [entries[path].encode("ascii") for path in paths]
    if not ids:
        return {}
    data = io.BytesIO(git("cat-file", "--batch", data=b"\n".join(ids) + b"\n"))
    contents = {}
    for path in paths:
        _, kind, size = data.readline().split()
        if kind != b"blob":
            raise ValueError(f"Expected an indexed file at {path}")
        contents[path] = data.read(int(size))
        data.read(1)
    return contents


def date_stamp() -> str:
    return datetime.now(IST).strftime("%A %d/%m/%Y at %H:%M IST")


def update_block(document: str, body: str, stamp: str) -> str:
    if START not in document and END not in document:
        document = f"{document.rstrip()}\n\n## Generated repository facts\n\n{START}\n{END}\n"
    if document.count(START) != 1 or document.count(END) != 1:
        raise ValueError("Expected one pair of generated section markers.")
    before, block = document.split(START)
    old, after = block.split(END, 1)
    previous = old.lstrip("\n")
    if previous.startswith("*Refreshed ") and previous.partition("\n\n")[2] == body + "\n":
        return document
    return f"{before}{START}\n*Refreshed {stamp}.*\n\n{body}\n{END}{after}"


def append_commit(document: str, stamp: str, digest: str, changes: list[str]) -> str:
    if not changes:
        return document
    parent = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=ROOT,
                            stdout=subprocess.PIPE, check=False).stdout.decode().strip()
    marker = f"<!-- staged-source:{parent or 'initial'}:{digest} -->"
    if marker in document:
        return document
    if JOURNAL not in document:
        document += (
            "\n## Recorded source changes\n\n"
            "Git hooks add a dated record of staged source changes. Add the reasoning for significant "
            "changes to the decision entries above.\n\n" + JOURNAL + "\n"
        )
    # Summarize by repository area. Keep arbitrary filenames out of Markdown.
    areas = sorted({path.split("/", 1)[0] if "/" in path else "root files" for path in changes})
    label = "file" if len(changes) == 1 else "files"
    return (f"{document.rstrip()}\n\n"
            f"- Staged {stamp} · source \x60{digest[:12]}\x60 · {len(changes)} {label} in "
            f"{', '.join(areas)}. {marker}\n")


def refresh(*, staged: bool, check: bool = False) -> int:
    tracked = set(git_paths("ls-files", "-z", "--cached"))
    if staged:
        missing = [name for name in DOCS if name not in tracked]
        if missing:
            raise ValueError("Stage the documentation files once before using the commit hook: " + ", ".join(missing))
        paths = sorted(path for path in tracked if is_source(path))
    else:
        available = tracked | set(git_paths("ls-files", "-z", "--others", "--exclude-standard"))
        paths = sorted(path for path in available if is_source(path) and (ROOT / path).is_file())

    indexed = index_contents([*paths, *DOCS]) if staged else {}

    snapshot = {}
    fingerprint = hashlib.sha256()
    for path in paths:
        source = normalized(indexed[path] if staged else working_bytes(path))
        snapshot[path] = source
        fingerprint.update(path.encode("utf-8", errors="surrogateescape") + b"\0" + hashlib.sha256(source).digest())
    digest = fingerprint.hexdigest()
    facts = render_facts(lambda name: snapshot[name].decode("utf-8"), paths)
    facts["decision.md"] = "The source fingerprint identifies the code described by the generated sections in this checkout."
    stamp = date_stamp()
    changes = ([path for path in git_paths("diff", "--cached", "--name-only", "--no-renames", "-z")
                if is_source(path)] if staged else [])
    edits = []
    for name in DOCS:
        old_bytes = indexed[name] if staged else working_bytes(name)
        old = normalized(old_bytes).decode("utf-8")
        body = f"Source fingerprint · \x60{digest[:12]}\x60\n\n{facts[name]}"
        new = update_block(old, body, stamp)
        if name == "decision.md":
            new = append_commit(new, stamp, digest, changes)
        if new != old:
            edits.append((name, old_bytes, new.encode("utf-8")))
    if not edits:
        return 0
    if check:
        print("Documentation needs refresh: " + ", ".join(name for name, _, _ in edits))
        return 1

    if staged:
        entries = []
        for name, _, new in edits:
            object_id = git("hash-object", "-w", "--stdin", data=new).strip()
            entries.append(b"100644 " + object_id + b"\t" + name.encode() + b"\0")
        git("update-index", "-z", "--index-info", data=b"".join(entries))

    changed_during_refresh = []
    for name, old, new in edits:
        file = ROOT / name
        if not file.is_file() or file.is_symlink():
            continue
        current = working_bytes(name)
        if normalized(current) != normalized(old):
            changed_during_refresh.append(name)
            continue
        file.write_bytes(new.replace(b"\n", b"\r\n") if b"\r\n" in current else new)
    print("Refreshed documentation: " + ", ".join(name for name, _, _ in edits))
    if changed_during_refresh and not staged:
        print("Refresh again to include recent edits: " + ", ".join(changed_during_refresh))
        return 1
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="refresh only the documentation in the Git index")
    mode.add_argument("--check", action="store_true", help="exit nonzero when the working docs need a refresh")
    mode.add_argument("--watch", action="store_true", help="refresh working docs while editing")
    args = parser.parse_args()
    while True:
        try:
            result = refresh(staged=args.staged, check=args.check)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            print(f"Saathi docs: {exc}", file=sys.stderr)
            if not args.watch:
                return 1
        else:
            if not args.watch:
                return result
        try:
            time.sleep(2)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
