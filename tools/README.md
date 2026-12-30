# Maintaining the site

How to update rodrigofch7.github.io and its two dashboards without breaking what already works. Written for
whoever does the next update, including coding agents.

## What lives where

| Path | What it is |
|---|---|
| `index.html` | The homepage. One file, no build step; styles and scripts are inline. |
| `404.html`, `terms/` | Error page; terms, privacy and credits. |
| `nyc-property-tax/`, `data-centers/` | The two dashboards. Each `index.html` holds its own styles and chart code. |
| `*/data/*.js` | Dashboard data, written by the exporters below. **Never edit by hand.** |
| `data-centers/aerial/` | Aerial images for the map tooltips, written by `export_dc_aerials.py`. |
| `assets/dashboards.css`, `assets/dashboards.js` | Shared by both dashboards: layout, theme toggle, tooltips, `Dash.table`. |
| `assets/fonts/` | Self-hosted fonts (latin subsets) and their licenses. One stylesheet per page family. |
| `assets/vendor/` | D3, pinned. |
| `assets/` (media) | CV PDF, videos, posters, thumbnails, logos, headshot, social card. |
| `cv/` | LaTeX source of the published CV (`general/`, `shared/`). Every other folder in `cv/` is private and gitignored. |
| `tools/` | Exporters, the page checker and the video recorder. |

## Rules that apply to every change

- **Fetch first.** The homepage is sometimes edited directly on github.com, so `git fetch` and fast-forward
  before touching anything. Expect conflicts in the hero section.
- **The public surfaces must agree:** the homepage, the CV PDF in `assets/`, the dashboards, the GitHub profile
  README (a separate repository) and the two project READMEs. A changed fact is changed in all of them.
- **Numbers come from code.** Every figure on a dashboard is written by an exporter that checks it against the
  source with `assert`. If an assert fails, the inputs changed: find out why. Never edit the assert to make it pass,
  and never type a number into a page that no file backs.
- **Writing:** no em dashes, US spelling, complete sentences. Team projects credit the team.
- **No third-party requests** beyond the OpenStreetMap tiles on the Data Centers map. Fonts, scripts and media are
  served from this site, and the privacy section of `terms/` says so. Adding an embed, analytics, a CDN or web fonts
  from another host means updating `terms/` first, and may require a consent banner.
- Pages load their data with `<script src>` (`window.NYC = {...}`), not `fetch`, so they also open from a local folder.

## Updating a dashboard

### NYC Property Tax

```bash
<nyc repo>/.venv/bin/python tools/export_nyc.py <nyc repo>     # about a minute
```

- `<nyc repo>` is a clone of `Rodrigofch7/nyc_property_taxes_local`. It also needs
  `data/assessment_wide.parquet`, which is not committed: build it with the repo's pipeline (its README).
- Recomputes the labels with `classifying_data.py`'s method, checks them row for row against the committed
  `data/processed_labeled_data.parquet` and against the published counts (1,110,445 properties; 245,256 over,
  227,273 under, 12,886 unknown), then writes `nyc-property-tax/data/nyc.js`.
- The lookup sample is 1,000 properties and always includes the 100 from the first version of the dashboard.

### Data Centers Next Door

```bash
<dc repo>/.venv/bin/python tools/export_datacenters.py <dc repo>
<dc repo>/.venv/bin/python tools/export_dc_aerials.py <dc repo>    # only when facilities or addresses change
```

- `<dc repo>` is a clone of `Rodrigofch7/data-centers-urban-effects`. It also needs
  `data/energy and water data/nhgis_energy_water_wide.csv`, which is not committed because the NHGIS terms do not
  allow redistribution: download the extract and build the file as that repo's README describes.
- The ZIP measures are rebuilt from raw sources (see the exporter's docstring for why the team's gpkg is not used).
  ACS tables come from the Census Bureau's bulk summary files, cached in `~/.cache/rodrigofch7-site/acs/`.
  The Census API now requires a key, and the bulk files do not.
- The street map uses OpenStreetMap's standard tiles. Their policy requires the visible attribution in the map
  corner and allows light use like this. CARTO's tiles now require an API key.

## Checking before a commit

```bash
python3 -m http.server 8765 --bind 127.0.0.1                    # repository root, separate terminal
uv run --with playwright==1.61.0 python tools/check_pages.py [axe.min.js]
```

Covers every page in both themes at 375, 768 and 1440 px: console errors, failed requests, horizontal overflow,
fonts, `file://` loading, third-party hosts and, with an axe-core build, WCAG 2.2 AA. It must print
"All pages clean." Then look at screenshots of whatever changed: the checker cannot see overlapping labels.

Also grep the changed files for em dashes (`grep -nP '\x{2014}'`).

## Re-recording the videos

Re-record whenever a dashboard's look or labels change, since the videos on the homepage show them.

```bash
uv run --with playwright==1.61.0 python tools/record_dashboards.py nyc <workdir>
uv run --with playwright==1.61.0 python tools/record_dashboards.py dc  <workdir>
```

The script addresses controls by id and visible label, so a renamed control means editing its steps. Look at
the poster and a contact sheet of frames, keep each video under 1 MB (raise the CRF in the script if needed),
copy the four files into `assets/`, and bump `?v=` on their four URLs in `index.html`.

## The CV

```bash
./cv/build.sh general     # builds only the published CV, runs cv/check.py, copies the PDF to assets/
```

`cv/check.py` blocks em dashes, GPA, UK spelling and page overruns. The published CV is two pages. A new private
variant is just a new folder with a `cv.tex`: `build.sh` finds it and `.gitignore` already hides it.

## Publishing

GitHub Pages serves the `main` branch, so a push is a deploy. Push only when the owner asks. Confirm the live
site within a minute or two, for example `curl -s https://rodrigofch7.github.io/terms/ | grep '<title>'`.
