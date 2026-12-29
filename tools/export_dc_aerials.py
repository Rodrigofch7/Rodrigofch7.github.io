"""Aerial views of the permit-dated data centers, shown when a map marker is hovered on /data-centers/.

Usage:
    <project>/.venv/bin/python tools/export_dc_aerials.py <path to project-datacenter-urban-effects>

Each facility's street address is geocoded with the U.S. Census Bureau geocoder. Where that finds nothing,
the project's own OpenStreetMap geocodes of the scraped listings are used for the same street address and ZIP
code. A point is kept only if it falls inside the facility's ZIP code (or within 300 m of it), which rules out
geocodes that land in the wrong place. Intersections and listings without a street address get no image.

The imagery is the USGS National Map orthoimagery tile cache (public domain), at its finest cached level
(zoom 16, about 1.8 m per pixel here). Each image is 384 by 256 pixels, about 680 by 450 m, centered on the
geocoded address, which can sit off the building itself.

Writes data-centers/aerial/<code>.jpg and data-centers/data/aerials.js (window.DC_AERIAL = {...}).
"""
import io
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import geopandas as gpd
import pandas as pd
from PIL import Image
from shapely.geometry import Point

SRC = Path(sys.argv[1]).expanduser()
SITE = Path(__file__).resolve().parent.parent
IMG_DIR = SITE / "data-centers" / "aerial"
OUT = SITE / "data-centers" / "data" / "aerials.js"
UA = {"User-Agent": "static-site-build/1.0"}
TILE = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSImageryOnly/MapServer/tile/{z}/{y}/{x}"
Z, W, H = 16, 384, 256

fac = pd.read_csv(SRC / "data" / "chicago_data_centers_impact_scores.csv")
assert len(fac) == 45, len(fac)
zips = gpd.read_file(SRC / "shiny_app" / "Data" / "Chicago.gpkg").to_crs(epsg=26916)
zips["zip"] = zips["Zip Code"].astype(str).str.zfill(5)
osm = gpd.read_parquet(SRC / "data" / "spatial_data" / "centers" / "ChicagoDataCentersWithConstructionDate.parquet")
osm = osm[osm["match_meth"] == "osm_strict"]

ABBR = {"east": "e", "west": "w", "north": "n", "south": "s", "avenue": "ave", "av": "ave", "road": "rd", "street": "st",
        "drive": "dr", "boulevard": "blvd", "parkway": "pkwy", "lane": "ln", "court": "ct", "place": "pl"}


def key(addr):
    """House number and first street-name word, so '840 S. Canal Street' and '840 S Canal St' agree."""
    t = [ABBR.get(w, w) for w in re.sub(r"[^a-z0-9 ]", " ", str(addr).lower()).split()]
    if not t or not re.match(r"^\d+$", t[0]):
        return None
    rest = [w for w in t[1:] if w not in {"e", "w", "n", "s"}]
    return (t[0], rest[0] if rest else "")


osm_by_key = {}
for _, r in osm.iterrows():
    k = key(r["street"])
    if k:
        osm_by_key.setdefault((k, str(r["zip_code"])[:5]), (float(r["latitude"]), float(r["longitude"])))


def state_for(z):
    return {"46": "IN", "53": "WI"}.get(str(z)[:2], "IL")


def census(addr, z):
    q = {"address": f"{addr}, {state_for(z)} {z}", "benchmark": "Public_AR_Current", "format": "json"}
    url = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress?" + urllib.parse.urlencode(q)
    for attempt in range(3):
        try:
            m = json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40).read())["result"]["addressMatches"]
            return (m[0]["coordinates"]["y"], m[0]["coordinates"]["x"]) if m else None
        except Exception:
            time.sleep(2 + attempt * 3)
    return None


def in_zip(lat, lon, z):
    poly = zips.loc[zips["zip"] == z]
    if poly.empty:
        return False
    pt = gpd.GeoSeries([Point(lon, lat)], crs=4326).to_crs(epsg=26916).iloc[0]
    return bool(poly.geometry.iloc[0].buffer(300).contains(pt))


tiles = {}


def tile(x, y):
    if (x, y) not in tiles:
        for attempt in range(3):
            try:
                b = urllib.request.urlopen(urllib.request.Request(TILE.format(z=Z, x=x, y=y), headers=UA), timeout=40).read()
                tiles[(x, y)] = Image.open(io.BytesIO(b)).convert("RGB")
                break
            except Exception:
                time.sleep(2 + attempt * 3)
        else:
            raise RuntimeError(f"tile {x},{y} failed")
    return tiles[(x, y)]


def aerial(lat, lon):
    n = 256 * 2 ** Z
    px = (lon + 180) / 360 * n
    py = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    x0, y0 = int(px - W / 2), int(py - H / 2)
    tx0, ty0, tx1, ty1 = x0 // 256, y0 // 256, (x0 + W) // 256, (y0 + H) // 256
    canvas = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            canvas.paste(tile(tx, ty), ((tx - tx0) * 256, (ty - ty0) * 256))
    return canvas.crop((x0 - tx0 * 256, y0 - ty0 * 256, x0 - tx0 * 256 + W, y0 - ty0 * 256 + H))


IMG_DIR.mkdir(parents=True, exist_ok=True)
out, skipped = {}, []
for _, r in fac.iterrows():
    code, z, addr = r["DataCenter_Code"], str(int(r["Zipcode"])), str(r["Address"]).strip().rstrip(",")
    if not key(addr):
        skipped.append((code, addr, "no street address"))
        continue
    pt, how = census(addr, z), "census"
    if pt is None:
        pt, how = osm_by_key.get((key(addr), z)), "osm"
    if pt is None:
        skipped.append((code, addr, "not geocoded"))
        continue
    if not in_zip(*pt, z):
        skipped.append((code, addr, f"{how} point outside ZIP {z}"))
        continue
    aerial(*pt).save(IMG_DIR / f"{code}.jpg", quality=74, optimize=True, progressive=True)
    out[code] = {"src": f"aerial/{code}.jpg", "lat": round(pt[0], 5), "lon": round(pt[1], 5), "via": how}
    print(f"{code} {how:6s} {pt[0]:.5f},{pt[1]:.5f}  {addr}")

data = {"credit": "Imagery: USGS The National Map orthoimagery (public domain)", "zoom": Z, "facilities": out}
OUT.write_text("window.DC_AERIAL = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
print(f"\n{len(out)} images; skipped {len(skipped)}:")
for s in skipped:
    print("  ", *s)
