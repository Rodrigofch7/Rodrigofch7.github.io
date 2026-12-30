"""Export the data behind /data-centers/ from the Data Centers Next Door project.

Usage:
    <project>/.venv/bin/python tools/export_datacenters.py <path to project-datacenter-urban-effects>

Uses the project's own files: the 45 facilities with a first operation permit
(data/chicago_data_centers_impact_scores.csv), yearly Zillow values
(data/housing_and_data_centers_data/zillow_yearly_estimates_chicago_metro.csv), the NHGIS extract of ACS utility
bills (data/energy and water data/nhgis_energy_water_wide.csv), ZIP polygons and land areas
(data/spatial_data/cities/ChicagoMetroArea.parquet), shiny_app/Data/Chicago.gpkg (read only to check the rebuilt
measures against it), and the boundary files the Shiny app drew.

Corrections relative to the Shiny app:
  * Facility counts per ZIP come from the 45 permit-dated facilities, the set every other figure uses.
    The app's map counted a separate set of 34 geocoded listings, which overlaps the 45 in only 6 ZIPs.
  * Each facility's home value change is shown next to the metro median ZIP change over the same two
    years, so a general market rise is not read as a change around the facility. The composite
    "impact score" is not exported: the design is descriptive.
  * The ZIP measures are rebuilt from their sources instead of read from Chicago.gpkg, where every column was
    KNN-imputed and then capped at its 1st and 99th percentiles (115 ZIPs had invented home values, and the
    richest suburbs all showed the cap). Missing values stay missing. Before switching, the script checks that
    the team's own formulas reproduce the gpkg wherever no imputation or capping happened.
  * The housing cost score is dropped: its denominator counts every household about twice (the $2,000+ bracket
    is added on top of its parts), so a larger share of high-cost households lowers the score.
  * Poverty uses the population whose poverty status is determined (B17001_001) as its base, not total population.

The ACS 2018-2022 tables for population and poverty come from the Census Bureau's table-based summary file,
downloaded once into ~/.cache/rodrigofch7-site/acs/ (no API key needed).

The ZIP polygons come from the project's ChicagoMetroArea.parquet, in which ZIP codes on the edge of the study
area are clipped to it: 68 of the 660 keep less than half their area and 35 less than 1%. Their ACS and Zillow
figures describe the whole ZIP code. Twelve clip to nothing at the 10 m output precision and are drawn without a shape.

Writes data-centers/data/dc.js (window.DC = {...}) so the page also opens from a local folder.
"""
import json
import sys
from pathlib import Path

import re

import urllib.request

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient

SRC = Path(sys.argv[1]).expanduser()
OUT = Path(__file__).resolve().parent.parent / "data-centers" / "data" / "dc.js"
APP = SRC / "shiny_app" / "Data"

fac = pd.read_csv(SRC / "data" / "chicago_data_centers_impact_scores.csv")
zips = gpd.read_file(APP / "Chicago.gpkg").to_crs(epsg=4326)
yearly = pd.read_csv(SRC / "data" / "housing_and_data_centers_data" / "zillow_yearly_estimates_chicago_metro.csv")

assert len(fac) == 45, len(fac)
assert len(zips) == 660, len(zips)
assert fac["First_Operation_Permit"].between(2000, 2024).all()
assert len(pd.read_csv(SRC / "data" / "chicago_data_centers.csv")) == 124

# What the scrape holds: Data Center Map's Chicago pages repeat listings across pages. The project's file of 124
# rows is one row per standardized street address, plus one row with no address.
scrape = pd.read_csv(SRC / "data" / "housing_and_data_centers_data" / "top_us_cities_datacenters.csv")
scrape = scrape[scrape["scraped_city"].astype(str).str.lower().str.contains("chicago")].drop_duplicates()
listings = len(scrape)
addresses = int(pd.read_csv(SRC / "data" / "chicago_data_centers.csv")["street_standard"].nunique())
assert (listings, addresses) == (186, 123), (listings, addresses)

yearly = yearly.set_index(yearly["ZCTA5CE20"].astype(int))
years = [c for c in yearly.columns if c.isdigit()]


def val(z, y):
    y = str(y)
    if y not in years or z not in yearly.index:
        return None
    v = yearly.at[z, y]
    return None if pd.isna(v) else float(v)


# The project's 660 ZIPs cover the wider region (Rockford, Ottawa, Kankakee, and parts of IA and MI);
# only those Zillow assigns to the Chicago metro form the benchmark.
METRO = "Chicago-Naperville-Elgin, IL-IN-WI"
in_metro = yearly["Metro"] == METRO
assert in_metro.sum() == 380, in_metro.sum()


def metro_change(y):
    """Median two-year change across the Chicago metro's ZIPs, year before to year after."""
    b, a = str(y - 1), str(y + 1)
    if b not in years or a not in years:
        return None
    ch = (yearly.loc[in_metro, a] / yearly.loc[in_metro, b] - 1).dropna()
    return float(ch.median())


# ── Facilities ───────────────────────────────────────────────────────────────
def fix_address(a):
    """Spelling errors in the source listings."""
    return a.replace("Cermark", "Cermak")


facilities = []
for _, r in fac.iterrows():
    z, y = int(r["Zipcode"]), int(r["First_Operation_Permit"])
    before, after = val(z, y - 1), val(z, y + 1)
    # The project's before/after columns must be these same Zillow values.
    for mine, theirs in ((before, r["Housing_Avg_Price_Before_Permit"]), (after, r["Housing_Avg_Price_After_Permit"])):
        assert (mine is None and pd.isna(theirs)) or abs(mine - theirs) < 0.01, (r["DataCenter_Code"], mine, theirs)
    ch = (after / before - 1) if before and after else None
    facilities.append({
        "code": r["DataCenter_Code"], "operator": re.sub(r"\s*/\s*/\s*", " / ", r["Operator"].strip()),
        "address": fix_address(str(r["Address"]).strip().rstrip(",")), "zip": str(z), "county": r["CountyName"],
        "year": y, "before": before and round(before), "after": after and round(after),
        "change": None if ch is None else round(ch, 4),
        "metro": None if metro_change(y) is None else round(metro_change(y), 4),
    })

counts = fac.groupby(fac["Zipcode"].astype(int)).size()
outside = [z for z in counts.index if not in_metro.get(z, False)]
print("Facility ZIPs outside the Chicago metro:", outside)

# ── ZIP polygons and metrics ─────────────────────────────────────────────────
# Five measures, one from each cluster of near-duplicates in the app's 18. Correlations across the 380 metro ZIPs:
# home values 2010, 2019 and 2024 r >= 0.95, and household income follows them (0.86 with 2024); a correctly
# computed housing cost score tracks home value too (about 0.72), so it adds little even once fixed; neighboring
# electricity thresholds 0.74 and 0.86, water thresholds 0.61 and 0.72; poverty with unemployment 0.74 and income
# -0.70. Renter share and broadband sit between 0.6 and 0.7 with kept measures. Among the five kept measures the
# largest correlation is 0.50 (printed below on each run). The middle electricity and water thresholds are kept:
# the lowest ones are near-universal (median 92% and 83%).
METRICS = {
    "Housing": ["home"],
    "Utility bills": ["elec", "water"],
    "Residents": ["density", "poverty"],
}
LABEL = {
    "home": "Typical home value, 2024",
    "elec": "Electricity bills of $150 or more a month (%)",
    "water": "Water and sewer bills of $500 or more a year (%)",
    "density": "Residents per sq km",
    "poverty": "Poverty rate (%)",
}
cols = [c for g in METRICS.values() for c in g]

zips["zip"] = zips["Zip Code"].astype(str).str.zfill(5)
zips["fac"] = zips["zip"].astype(int).map(counts).fillna(0).astype(int)
assert zips["fac"].sum() == 45 - int((~fac["Zipcode"].astype(int).isin(zips["zip"].astype(int))).sum())
zips["metro"] = zips["Zip Code"].astype(int).map(in_metro).fillna(False).astype(bool)


def acs_table(t):
    """One ACS 2018-2022 five-year table for every ZCTA, from the Census Bureau's table-based summary file."""
    cache = Path.home() / ".cache" / "rodrigofch7-site" / "acs"
    f = cache / f"acsdt5y2022-{t}.dat"
    if not f.exists():
        cache.mkdir(parents=True, exist_ok=True)
        url = f"https://www2.census.gov/programs-surveys/acs/summary_file/2022/table-based-SF/data/5YRData/acsdt5y2022-{t}.dat"
        print(f"Downloading {url} ...")
        urllib.request.urlretrieve(url, f)
    d = pd.read_csv(f, sep="|", dtype={"GEO_ID": str}, low_memory=False)
    d = d[d["GEO_ID"].str.startswith("860Z200US")]
    return d.set_index(d["GEO_ID"].str[-5:])


pop_t, pov_t = acs_table("b01003"), acs_table("b17001")
ew = pd.read_csv(SRC / "data" / "energy and water data" / "nhgis_energy_water_wide.csv", dtype={"ZCTA5A": str}).set_index("ZCTA5A")
land = gpd.read_parquet(SRC / "data" / "spatial_data" / "cities" / "ChicagoMetroArea.parquet")
land = land.set_index(land["ZCTA5CE20"].astype(str).str.zfill(5))["ALAND20"].astype(float)


def share(num, den):
    return pd.Series(np.where(den > 0, num / den * 100, np.nan), index=den.index)


zi = zips["zip"]
pop = pd.to_numeric(pop_t["B01003_E001"], errors="coerce").reindex(zi)
pov_base = pd.to_numeric(pov_t["B17001_E001"], errors="coerce").reindex(zi)
pov_below = pd.to_numeric(pov_t["B17001_E002"], errors="coerce").reindex(zi)
e = ew.reindex(zi).apply(pd.to_numeric, errors="coerce")
raw = pd.DataFrame(index=zi)
raw["home"] = [val(int(z), 2024) for z in zi]
raw["elec"] = share(e["elec_150_199_2022"] + e["elec_200_249_2022"] + e["elec_250_plus_2022"], e["elec_charged_2022"])
raw["water"] = share(e["water_500_749_2022"] + e["water_750_999_2022"] + e["water_1000_plus_2022"], e["water_charged_2022"])
raw["density"] = share(pop, land.reindex(zi) / 1e6) / 100
raw["poverty"] = share(pov_below, pov_base)
raw = raw.astype(float)

# The team's formulas must reproduce the gpkg wherever it was neither imputed nor capped.
team = {"home": raw["home"], "elec": raw["elec"], "water": raw["water"], "density": raw["density"],
        "poverty": share(pov_below, pop)}
GPKG = {"home": "Median Home Value (2024)", "elec": "Electricity: % Paying Above $150/month",
        "water": "Water & Sewer: % Paying Above $500/year", "density": "Population Density (per sq km)",
        "poverty": "Poverty Rate (%)"}
# The team's Zillow step dropped every ZIP with a blank City or Metro field (a groupby without dropna=False,
# fixed in the project repo on 30 Dec 2026), so the gpkg holds imputed home values for those 43 ZIPs.
blank_meta = (yearly["City"].isna() | yearly["Metro"].isna()).reindex(zi.astype(int)).fillna(False).to_numpy()
for c, g in GPKG.items():
    shown = pd.to_numeric(zips[g], errors="coerce").to_numpy()
    mine = team[c].to_numpy()
    lo, hi = np.nanpercentile(mine, [1, 99])
    ok = ~np.isnan(mine) & (mine > lo) & (mine < hi)
    if c == "home":
        ok &= ~blank_meta
    tol = 0.02 if c in ("elec", "water", "poverty") else (0.6 if c == "density" else 0.01)
    bad = ok & ~(np.abs(shown - mine) <= tol)
    assert bad.sum() <= 2, (c, int(bad.sum()), list(zi[bad])[:5])
    print(f"  {c}: reproduces the gpkg for {int((ok & ~bad).sum())} ZIPs; missing in the source for {int(np.isnan(mine).sum())}")
for c in cols:
    zips[c] = raw[c].to_numpy()
zips["pop"] = pop.to_numpy()

mz = zips[zips["metro"]]
print("Correlations among the kept measures, metro ZIPs:")
print(mz[cols].corr().round(2).to_string())

# Place names from pgeocode lose internal capitals.
NAMES = {"Dekalb": "DeKalb", "Demotte": "DeMotte", "Depue": "DePue", "Lake In The Hills": "Lake in the Hills",
         "Mc Connell": "McConnell", "Mc Nabb": "McNabb"}


def fix_name(n):
    if not isinstance(n, str):
        return n
    n = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), n)
    for a, b in NAMES.items():
        n = re.sub(rf"\b{a}\b", b, n)
    return n


for c in ("City", "County"):
    zips[c] = zips[c].map(fix_name)

geo = zips[["zip", "City", "County", "State", "metro", "fac", "pop", "INTPTLAT20", "INTPTLON20"] + cols + ["geometry"]].copy()
geo["geometry"] = geo.geometry.simplify(0.0012, preserve_topology=True)


GRID = 1e-4  # output precision in degrees (about 10 m)


def for_d3(geom):
    """Snap to the output grid, drop parts that collapse, and orient for d3-geo.

    d3-geo reads rings by spherical winding: an exterior ring must run clockwise, or the polygon
    becomes its complement and fills the globe. Some ZCTAs in the source are clipped slivers that
    collapse to zero area once rounded, so snapping and orienting happen after rounding, not before.
    """
    geom = shapely.set_precision(geom, GRID)
    parts = geom.geoms if hasattr(geom, "geoms") else [geom]
    polys = [orient(g, sign=-1.0) for g in parts if isinstance(g, Polygon) and g.area > 0]
    if not polys:
        return None
    g = polys[0] if len(polys) == 1 else MultiPolygon(polys)
    rnd = lambda c: [rnd(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], 4), round(c[1], 4)]
    gi = g.__geo_interface__
    return {"type": gi["type"], "coordinates": rnd(gi["coordinates"])}


def r(v, nd):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else round(float(v), nd)


features = []
for _, row in geo.iterrows():
    props = {"zip": row["zip"], "city": row["City"], "county": row["County"], "state": row["State"], "metro": bool(row["metro"]),
             "fac": int(row["fac"]), "pop": r(row["pop"], 0),
             "lat": r(float(row["INTPTLAT20"]), 4), "lon": r(float(row["INTPTLON20"]), 4),
             "m": [r(row[c], 3) for c in cols]}
    features.append({"type": "Feature", "properties": props,
                     "geometry": for_d3(row.geometry)})


def outline(name, tol):
    p = APP / name
    g = gpd.read_file(p).to_crs(epsg=4326).dissolve()
    return for_d3(g.geometry.iloc[0].simplify(tol, preserve_topology=True))


data = {
    "facilities": facilities,
    "listings": listings, "addresses": addresses,
    "metroZips": int(zips["metro"].sum()),
    "metricGroups": [{"group": g, "idx": [cols.index(c) for c in cs]} for g, cs in METRICS.items()],
    "metrics": [LABEL[c] for c in cols],
    "money": [cols.index("home")],
    "zips": {"type": "FeatureCollection", "features": features},
    "outlines": {"Cook County": outline("cook_county.gpkg", 0.002), "Chicago": outline("chicagoproper.gpkg", 0.001)},
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("window.DC = " + json.dumps(data, separators=(",", ":"), ensure_ascii=False) + ";\n", encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB): {len(facilities)} facilities, {len(features)} ZIPs, "
      f"{int(zips['fac'].sum())} facilities inside the 660 ZIPs, {int((zips['fac'] > 0).sum())} ZIPs with one")
