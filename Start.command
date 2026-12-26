#!/bin/zsh
set -eu
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ -x .venv/bin/python ]]; then
    exec .venv/bin/python run.py "$@"
fi
exec python3 run.py "$@"
