#!/bin/bash
# From repository root. Pass an unused directory, a PDF and optional git ref.
set -euo pipefail
unset PYTHONPATH
dest=$1
pdf=$2
ref=${3:-HEAD}
T=skills/ashare-financial-storytelling/tools
mkdir "$dest"
for round in 1 2; do
  root=$dest/$round
  mkdir "$root"
  git archive "$ref" "$T" skills/ashare-financial-storytelling/templates research/shared | tar -xf - -C "$root"
  cp "$pdf" "$root/filing.pdf"
  if ! (cd "$root"; python -I -c "import sys;sys.path.insert(0,'$T');import start_report;start_report.main()" filing.pdf --work-root work/out --deliver) > "$root/log" 2>&1; then
    tail -15 "$root/log"
  fi
done
if [[ -n "${4:-}" ]]; then
  python research/quality/editorial-generalization/10.11/check_runs.py "$4" "$dest/1/work/out/$4/"* "$dest/2/work/out/$4/"*
else
  python research/quality/editorial-generalization/10.12/examine.py "$dest/1" "$dest/2"
fi
