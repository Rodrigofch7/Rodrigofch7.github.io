# CV

A general CV, published on the website, plus private variants tailored to particular
applications. All of them share the same facts and differ in framing, emphasis and ordering.

| Folder | Use | Published? |
|---|---|---|
| `general/` | The website, LinkedIn, anyone who asks generically | **Yes**: `assets/Rodrigo_Franca_Chaves_CV.pdf` |
| `shared/` | Macros, contact block, degrees and papers used by every variant | Source only |
| any other folder | A private variant or application letter | **No**: gitignored |

## Build

```bash
./build.sh            # every variant folder with a cv.tex, then copies general/ to assets/
./build.sh general    # only the named variants
```

Requires `pdflatex` with `charter`, `titlesec`, `enumitem`, `tabularx`, `microtype`
(all in TeX Live). Each variant runs pdflatex twice, since hyperref needs the second pass.
`check.py` runs after every build and blocks publication on em dashes, GPA, UK spelling
and page overruns.

## Layout

```
shared/     preamble.tex  header.tex  education.tex  publications.tex
<variant>/  cv.tex  summary.tex
```

`shared/` holds what must never diverge. Each variant owns its `summary.tex` plus the
experience, projects and skills sections inside its `cv.tex`, so a factual correction
(a date, a figure, a job title) has to be applied in every `cv.tex`. Grep before you edit:

```bash
grep -rn "1.1M" */cv.tex
```

Only `general/` is copied into `assets/`. Do not link the private variants from the website.
