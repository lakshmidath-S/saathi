"""Install Saathi's documentation hooks in the current Git checkout."""

from __future__ import annotations

import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ("pre-commit", "pre-merge-commit", "post-commit", "post-merge", "post-checkout", "post-rewrite")
OWNER = b"#!/bin/sh\n# Managed by Saathi documentation hooks.\n"


def install() -> None:
    hook_config = subprocess.run(["git", "config", "--get", "core.hooksPath"],
                                 cwd=ROOT, capture_output=True, check=False)
    if hook_config.returncode == 0:
        raise ValueError("This checkout already uses core.hooksPath. See setup.md for integration.")
    if hook_config.returncode != 1:
        raise ValueError("Could not read the Git hooks configuration.")
    hooks_path = subprocess.check_output(
        ["git", "rev-parse", "--path-format=absolute", "--git-path", "hooks"], cwd=ROOT
    )
    directory = Path(hooks_path.decode("utf-8").strip())
    targets = [directory / hook for hook in HOOKS]
    for target in targets:
        if target.is_symlink() or (target.exists() and not target.read_bytes().startswith(OWNER)):
            raise ValueError(f"Existing hook at {target}. See setup.md for integration.")

    script = (ROOT / "scripts" / "doc_hook.sh").read_text(encoding="utf-8")
    interpreter = shlex.quote(Path(sys.executable).as_posix())
    payload = script.replace("@INSTALLER_PYTHON@", interpreter).encode("utf-8")
    directory.mkdir(parents=True, exist_ok=True)
    for target in targets:
        target.write_bytes(payload)
        target.chmod(0o755)
    print("Installed Saathi documentation hooks.")


if __name__ == "__main__":
    try:
        install()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"Saathi docs: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
