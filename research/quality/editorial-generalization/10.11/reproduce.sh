set -eu
unset PYTHONPATH
T=skills/ashare-financial-storytelling/tools
W="$PWD/work/auto11"
VERSION=$1
shift
for round in 1 2; do
 for c in "$@"; do
  root=$W/$VERSION-$c-$round
  mkdir "$root"
  git archive HEAD "$T" skills/ashare-financial-storytelling/templates research/shared | tar -xf - -C "$root"
  cp "$W/$c.pdf" "$root/filing.pdf"
  (cd "$root"; python -I -c "import sys;sys.path.insert(0,'$T');import start_report; start_report.main()" filing.pdf --work-root work/out --deliver) > "$root/log" 2>&1 || { tail -c780 "$root/log"; continue; }
  tail -1 "$root/log"
 done
done
