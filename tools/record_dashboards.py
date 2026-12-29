"""Record the dashboard demo videos and posters shown on the website's project cards.

    python3 -m http.server 8765 --bind 127.0.0.1          # from the repository root, in another terminal
    uv run --with playwright==1.61.0 python tools/record_dashboards.py nyc <workdir>
    uv run --with playwright==1.61.0 python tools/record_dashboards.py dc  <workdir>

Writes <workdir>/video_<name>.mp4 (1280x720, H.264, no audio, under 1 MB) and <workdir>/poster_<name>.jpg (900x506),
named as in assets/. Check them, copy them into assets/, and bump the ?v= query on the four URLs in index.html so
browsers drop the cached copies.

Frames come from the Chrome DevTools screencast, which sends a frame only when the page repaints. They are resampled
to a steady 24 fps by holding the latest frame. A drawn cursor is injected for the recording only. If a page's
controls or labels change, update the steps below: they address elements by id and by visible label.
"""
import base64
import json
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

which, work = sys.argv[1], Path(sys.argv[2])
BASE = "http://127.0.0.1:8765/"
NAMES = {"nyc": ("nyc-property-tax/", "video_nyc_property_taxes.mp4", "poster_nyc.jpg", 32),
         "dc": ("data-centers/", "video_data_centers.mp4", "poster_datacenters.jpg", 33)}
path, video_name, poster_name, crf = NAMES[which]
raw = work / f"raw-{which}"
cfr = work / f"cfr-{which}"
for d in (raw, cfr):
    d.mkdir(parents=True, exist_ok=True)
    for f in d.glob("*"):
        f.unlink()

CURSOR = r"""
(() => {
  const install = () => {
    if (document.getElementById('__cur')) return;
    const c = document.createElement('div'); c.id = '__cur';
    c.innerHTML = '<svg width="22" height="22" viewBox="0 0 22 22"><path d="M3 2 L3 18 L7.5 14 L10.5 20.5 L13 19.4 L10 13 L16 13 Z" fill="#fff" stroke="#111" stroke-width="1.4" stroke-linejoin="round"/></svg>';
    Object.assign(c.style, {position:'fixed', left:'0', top:'0', zIndex: 2147483647, pointerEvents:'none', transform:'translate(-100px,-100px)', transition:'none'});
    document.documentElement.appendChild(c);
    addEventListener('pointermove', e => { c.style.transform = `translate(${e.clientX - 3}px, ${e.clientY - 2}px)`; }, true);
    addEventListener('pointerdown', () => { c.firstChild.style.transform = 'scale(0.86)'; }, true);
    addEventListener('pointerup', () => { c.firstChild.style.transform = ''; }, true);
  };
  if (document.readyState === 'loading') addEventListener('DOMContentLoaded', install); else install();
})();
"""

SMOOTH = """(args) => new Promise(res => {
  const [target, ms] = args, y0 = scrollY, y1 = typeof target === 'number' ? target
    : Math.max(0, document.querySelector(target).getBoundingClientRect().top + scrollY - 70);
  const t0 = performance.now(), ease = t => t < .5 ? 4*t*t*t : 1 - Math.pow(-2*t + 2, 3) / 2;
  const step = now => { const t = Math.min(1, (now - t0) / ms); scrollTo(0, y0 + (y1 - y0) * ease(t)); t < 1 ? requestAnimationFrame(step) : res(); };
  requestAnimationFrame(step);
})"""

MARKER = """(z) => { const g = [...document.querySelectorAll('#map-chart g.dc')].find(e => e.__data__.properties.zip === z);
  const r = g.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }"""

frames, poster_at = [], []
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1, color_scheme="dark")
    ctx.add_init_script(CURSOR)
    ctx.add_init_script("try{localStorage.setItem('theme','dark')}catch(e){}")
    pg = ctx.new_page()
    pg.goto(BASE + path, wait_until="networkidle")
    pg.add_style_tag(content="html{scroll-behavior:auto !important}")
    pg.wait_for_timeout(500)
    pg.mouse.move(1000, 600)

    cdp = ctx.new_cdp_session(pg)

    def on_frame(ev):
        f = raw / f"{len(frames):05d}.jpg"
        f.write_bytes(base64.b64decode(ev["data"]))
        frames.append((ev["metadata"]["timestamp"], f.name))
        try:
            cdp.send("Page.screencastFrameAck", {"sessionId": ev["sessionId"]})
        except Exception:
            pass

    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": 1280, "maxHeight": 720, "everyNthFrame": 1})
    t_start = time.time()
    pg.mouse.move(1001, 600)  # forces a first frame
    wait = pg.wait_for_timeout
    scroll = lambda target, ms: pg.evaluate(SMOOTH, [target, ms])
    poster = lambda: poster_at.append(time.time() - t_start)

    def glide(sel, dx=0.5, dy=0.5, steps=24, nth=0):
        box = pg.locator(sel).nth(nth).bounding_box()
        pg.mouse.move(box["x"] + box["width"] * dx, box["y"] + box["height"] * dy, steps=steps)

    if which == "nyc":
        wait(1400)
        scroll("#finding", 1000); wait(1000)
        scroll("#lookup", 1100); wait(200)
        glide("#examples button", 0.5, 0.5, 20, nth=2); wait(200)
        pg.locator("#examples button").nth(2).click(); wait(400)
        scroll("#tiles-h", 900); wait(900)
        glide("#hist-prop-chart circle", 0.5, 0.5, 22, nth=6); wait(500); poster(); wait(500)
        scroll(".dict", 1200); wait(300)
        for i in (0, 2, 5):
            glide(".feat", 0.4, 0.5, 18, nth=i); wait(900)
    else:
        wait(1300)
        scroll("#map .controls", 1300); wait(400)
        glide("#metric", 0.6, 0.5, 20); wait(300)
        pg.select_option("#metric", label="Electricity bills of $150 or more a month (%)"); wait(800)
        # Zoom toward the Pilsen data centers until street and neighborhood names show, then hover the marker.
        # Small Ctrl+wheel steps read as a trackpad pinch, which the map zooms at full speed (about 1.4x a step).
        for _ in range(7):
            x, y = pg.evaluate(MARKER, "60608")
            pg.mouse.move(x - 8, y - 16, steps=3)
            pg.keyboard.down("Control"); pg.mouse.wheel(0, -25); pg.keyboard.up("Control")
            wait(140)
        wait(1300)
        x, y = pg.evaluate(MARKER, "60608")
        pg.mouse.move(x, y, steps=18); wait(1200); poster(); wait(1100)
        pg.mouse.move(60, 400, steps=8); wait(200)
        scroll("#rankings figure", 1200); wait(400)
        glide("#rk .rk-track[data-i='0'] path.pt", 0.5, 0.5, 22, nth=14); wait(1500)

    wait(300)
    cdp.send("Page.stopScreencast")
    duration = time.time() - t_start
    b.close()

fps = 24
ts0 = frames[0][0]
n_out = int(duration * fps)
j = 0
for k in range(n_out):
    t = ts0 + k / fps
    while j + 1 < len(frames) and frames[j + 1][0] <= t:
        j += 1
    (cfr / f"{k:05d}.jpg").symlink_to((raw / frames[j][1]).resolve())

video, poster_file = work / video_name, work / poster_name
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(fps), "-i", str(cfr / "%05d.jpg"),
                "-c:v", "libx264", "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", "-an", str(video)], check=True)
k = min(n_out - 1, int(poster_at[0] * fps)) if poster_at else n_out // 2
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", str(cfr / f"{k:05d}.jpg"),
                "-vf", "scale=900:506", "-q:v", "4", str(poster_file)], check=True)
print(json.dumps({"video": str(video), "bytes": video.stat().st_size, "seconds": round(n_out / fps, 1),
                  "poster": str(poster_file), "poster_frame": k}))
