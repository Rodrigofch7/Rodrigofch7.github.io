#!/usr/bin/env bash
# Builds the CV variants. The general one is what the website publishes.
#   ./build.sh            every variant folder that holds a cv.tex
#   ./build.sh general    only the named variants
# Every folder except general/ and shared/ is gitignored, so variant names never reach the public repo.
set -euo pipefail
cd "$(dirname "$0")"
if [ $# -gt 0 ]; then
  VARIANTS=("$@")
else
  VARIANTS=()
  for d in */; do
    d=${d%/}
    case "$d" in shared|letters) continue ;; esac
    [ -f "$d/cv.tex" ] && VARIANTS+=("$d")
  done
fi

for v in "${VARIANTS[@]}"; do
  [ -f "$v/cv.tex" ] || { echo "skipping $v (no $v/cv.tex)"; continue; }
  ( cd "$v"
    pdflatex -interaction=nonstopmode -halt-on-error cv.tex >/dev/null
    pdflatex -interaction=nonstopmode -halt-on-error cv.tex >/dev/null   # hyperref needs a 2nd pass
  )
  echo "built $v/cv.pdf ($(pdfinfo "$v/cv.pdf" | awk '/Pages/{print $2}') pages)"
done

# Quality gate: nothing gets published if any document fails.
python3 check.py || { echo "QA failed: fix the documents above before publishing"; exit 1; }

# Only the general variant is published to the public site.
cp general/cv.pdf ../assets/Rodrigo_Franca_Chaves_CV.pdf
echo "published general -> assets/Rodrigo_Franca_Chaves_CV.pdf"
