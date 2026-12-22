#!/usr/bin/env bash
# Builds every CV variant. The general one is what the website publishes.
set -euo pipefail
cd "$(dirname "$0")"
VARIANTS=(general anthropicfellows dsa google kcfed phlfed norc offerwestort duchin cehd consulting research analytics antitrust analysisgroup epic brattle bcgx anthropic keystone coherent wbg nera aurora wharton kelley predoc hra deloitte pa wsp e3 usbank ganongnoel bfihei stigler kowalski idme fair activate cpd hatch quantumblack cepa bfidil furman mathematica predoc2027 growthlab harrisshi boothta tobin icsg macsta luo rff wbdec wbits anthropicaai)

for v in "${VARIANTS[@]}"; do
  [ -d "$v" ] || { echo "skipping $v (not present)"; continue; }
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
