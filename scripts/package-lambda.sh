#!/usr/bin/env bash
set -euo pipefail

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
output=$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve())' "${1:-$repo_dir/build/lambda.zip}")
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

python3 -m pip install --disable-pip-version-check --no-compile --only-binary=:all: \
    --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --abi cp312 \
    --requirement "$repo_dir/src/requirements.txt" --target "$stage"
python3 - "$repo_dir/src" "$stage" "$output" <<'PY'
import shutil
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

source, stage, output = map(Path, sys.argv[1:])
shutil.copytree(
    source, stage, dirs_exist_ok=True,
    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "requirements.txt", ".env*"),
)
output.parent.mkdir(parents=True, exist_ok=True)
with ZipFile(output, "w", ZIP_DEFLATED) as archive:
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            archive.write(path, path.relative_to(stage))
PY
