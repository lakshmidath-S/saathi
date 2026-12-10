#!/bin/sh
# Managed by Saathi documentation hooks.

hook=${0##*/}
if [ ! -f scripts/sync_docs.py ]; then
    exit 0
fi

case "$hook" in
    pre-commit|pre-merge-commit)
        # Older branches do not include the documentation workflow.
        if ! git cat-file -e :scripts/sync_docs.py 2>/dev/null &&
           ! git cat-file -e :decision.md 2>/dev/null; then
            exit 0
        fi
        set -- --staged
        ;;
    *)
        for file in README.md setup.md AGENTS.md decision.md; do
            [ -f "$file" ] || exit 0
        done
        set --
        ;;
esac

for python_exe in @INSTALLER_PYTHON@ ./venv/bin/python ./venv/Scripts/python.exe python3 python; do
    if "$python_exe" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
        exec "$python_exe" scripts/sync_docs.py "$@"
    fi
done

echo "Saathi documentation hooks need Python 3.10 or newer. See setup.md." >&2
exit 1
