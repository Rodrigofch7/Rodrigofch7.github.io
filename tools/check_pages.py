"""Check every page of the site in a headless browser before committing.

    python3 -m http.server 8765 --bind 127.0.0.1          # from the repository root, in another terminal
    uv run --with playwright==1.61.0 python tools/check_pages.py [path/to/axe.min.js]

For each page, in the dark and light themes at 375, 768 and 1440 px: no console or script errors, no failed
requests (OpenStreetMap tiles excepted), no horizontal overflow, and the page's own fonts loaded from this site.
Then each page opens from file:// without errors, and lists any request to a host other than this site.

With an axe-core build (`npm pack axe-core` and take package/axe.min.js), it also runs the WCAG 2.2 AA and
best-practice rules at 1440 and 375 px in both themes. Exits non-zero on any problem.
"""
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BASE = "http://127.0.0.1:8765/"
PAGES = {"": ["Public Sans", "Source Serif 4"], "nyc-property-tax/": ["Source Sans 3"],
         "data-centers/": ["DM Sans", "DM Serif Display"], "terms/": ["Public Sans", "Source Serif 4"],
         "404.html": ["Public Sans"]}
AXE = Path(sys.argv[1]).read_text() if len(sys.argv) > 1 else None
problems, hosts = [], set()

with sync_playwright() as p:
    b = p.chromium.launch()
    for theme in ("dark", "light"):
        for w in (375, 768, 1440):
            ctx = b.new_context(viewport={"width": w, "height": 900}, reduced_motion="reduce")
            ctx.add_init_script(f"try{{localStorage.setItem('theme','{theme}')}}catch(e){{}}")
            pg = ctx.new_page()
            errs = []
            pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.on("requestfailed", lambda r: errs.append("failed: " + r.url) if "openstreetmap" not in r.url else None)
            pg.on("request", lambda r: hosts.add(r.url.split("/")[2]) if r.url.startswith("http") and not r.url.startswith(BASE) else None)
            for path, fonts in PAGES.items():
                errs.clear()
                pg.goto(BASE + path, wait_until="networkidle")
                pg.wait_for_timeout(400)
                tag = f"[{theme} {w}] /{path}"
                sw = pg.evaluate("document.documentElement.scrollWidth")
                if sw > w:
                    problems.append(f"{tag}: page is {sw}px wide")
                loaded = pg.evaluate("(fs) => Promise.all(fs.map(f => document.fonts.load('16px \"' + f + '\"').then(r => r.length > 0)))", fonts)
                if not all(loaded):
                    problems.append(f"{tag}: fonts not loaded {dict(zip(fonts, loaded))}")
                problems += [f"{tag}: {e}" for e in errs]
                if AXE and w in (375, 1440):
                    pg.add_script_tag(content=AXE)
                    res = pg.evaluate("""async () => (await axe.run(document, {resultTypes: ['violations'], runOnly: {type: 'tag',
                        values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa', 'best-practice']}})).violations
                        .map(v => v.id + ' (' + v.nodes.length + '): ' + v.help + ' at ' + v.nodes[0].target.join(' '))""")
                    problems += [f"{tag}: axe {r}" for r in res]
            ctx.close()
    ctx = b.new_context(viewport={"width": 1280, "height": 900})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.on("console", lambda m: errs.append(m.text) if m.type == "error" and "openstreetmap" not in m.text else None)
    for path in ("index.html", "nyc-property-tax/index.html", "data-centers/index.html", "terms/index.html"):
        errs.clear()
        pg.goto((ROOT / path).as_uri())
        pg.wait_for_timeout(1200)
        problems += [f"file:// {path}: {e}" for e in errs]
    b.close()

print("Third-party hosts requested:", ", ".join(sorted(hosts)) or "none")
print("\n".join(problems) if problems else "All pages clean.")
sys.exit(1 if problems else 0)
