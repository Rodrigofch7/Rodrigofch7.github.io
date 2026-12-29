"""Export the data behind /data-centers/ from the Data Centers Next Door project.

Usage:
    <project>/.venv/bin/python tools/export_datacenters.py <path to project-datacenter-urban-effects>

Uses the project's own outputs: the 45 facilities with a first operation permit
(data/chicago_data_centers_impact_scores.csv), ZIP-level metrics and polygons (shiny_app/Data/Chicago.gpkg),
yearly Zillow values (data/housing_and_data_centers_data/zillow_yearly_estimates_chicago_metro.csv), and the
boundary files the Shiny app drew.

Two corrections relative to the Shiny app:
  * Facility counts per ZIP come from the 45 permit-dated facilities, the set every other figure uses.
    The app's map counted a separate set of 34 geocoded listings, which overlaps the 45 in only 8 ZIPs.
  * Each facility's home value change is shown next to the metro median ZIP change over the same two
    years, so a general market rise is not read as a change around the facility. The composite
    "impact score" is not exported: the design is descriptive.

The ZIP polygons come from the project's ChicagoMetroArea.parquet, in which ZIP codes on the edge of the study
area are clipped to it: 68 of the 660 keep less than half their area and 35 less than 1%. Their ACS and Zillow
figures describe the whole ZIP code. Twelve clip to nothing at the 10 m output precision and are drawn without a shape.

Writes data-centers/data/dc.js (window.DC = {...}) so the page also opens from a local folder.
"""
import json
import sys
from pathlib import Path

import re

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
assert in_metro.sum() == 376, in_metro.sum()


def metro_change(y):
    """Median two-year change across the Chicago metro's ZIPs, year before to year after."""
    b, a = str(y - 1), str(y + 1)
    if b not in years or a not in years:
        return None
    ch = (yearly.loc[in_metro, a] / yearly.loc[in_metro, b] - 1).dropna()
    return float(ch.median())


# ── Facilities ───────────────────────────────────────────────────────────────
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
        "address": str(r["Address"]).strip().rstrip(","), "zip": str(z), "county": r["CountyName"],
        "year": y, "before": before and round(before), "after": after and round(after),
        "change": None if ch is None else round(ch, 4),
        "metro": None if metro_change(y) is None else round(metro_change(y), 4),
        "hcBefore": None if pd.isna(r["HC_Score_Before"]) else round(float(r["HC_Score_Before"]), 3),
        "hcAfter": None if pd.isna(r["HC_Score_After"]) else round(float(r["HC_Score_After"]), 3),
    })

counts = fac.groupby(fac["Zipcode"].astype(int)).size()
outside = [z for z in counts.index if not in_metro.get(z, False)]
print("Facility ZIPs outside the Chicago metro:", outside)

# ── ZIP polygons and metrics ─────────────────────────────────────────────────
METRICS = {
    "Home values": ["Median Home Value (2010)", "Median Home Value (2019)", "Median Home Value (2024)"],
    "Housing costs": ["Household Cost Score (2007\u20132011)", "Household Cost Score (2019\u20132023)",
                      "Household Cost Score (2020\u20132024)"],
    "Electricity": ["Electricity: % Paying Above $50/month", "Electricity: % Paying Above $150/month",
                    "Electricity: % Paying $250+/month"],
    "Water and sewer": ["Water & Sewer: % Paying Above $125/year", "Water & Sewer: % Paying Above $500/year",
                        "Water & Sewer: % Paying $1,000+/year"],
    "Residents": ["Median Household Income", "Population Density (per sq km)", "Poverty Rate (%)",
                  "Unemployment Rate (%)", "Renter-Occupied Share (%)", "Broadband Adoption Rate (%)"],
}
# Plain names for the page; the source column stays the key in the export comments above.
LABEL = {
    "Median Home Value (2010)": "Median home value, 2010", "Median Home Value (2019)": "Median home value, 2019",
    "Median Home Value (2024)": "Median home value, 2024",
    "Household Cost Score (2007\u20132011)": "Housing cost score, 2007 to 2011",
    "Household Cost Score (2019\u20132023)": "Housing cost score, 2019 to 2023",
    "Household Cost Score (2020\u20132024)": "Housing cost score, 2020 to 2024",
    "Electricity: % Paying Above $50/month": "Households paying over $50 a month for electricity (%)",
    "Electricity: % Paying Above $150/month": "Households paying over $150 a month for electricity (%)",
    "Electricity: % Paying $250+/month": "Households paying $250 or more a month for electricity (%)",
    "Water & Sewer: % Paying Above $125/year": "Households paying over $125 a year for water and sewer (%)",
    "Water & Sewer: % Paying Above $500/year": "Households paying over $500 a year for water and sewer (%)",
    "Water & Sewer: % Paying $1,000+/year": "Households paying $1,000 or more a year for water and sewer (%)",
    "Median Household Income": "Median household income", "Population Density (per sq km)": "Residents per sq km",
    "Poverty Rate (%)": "Poverty rate (%)", "Unemployment Rate (%)": "Unemployment rate (%)",
    "Renter-Occupied Share (%)": "Renter-occupied homes (%)", "Broadband Adoption Rate (%)": "Broadband adoption (%)",
}
cols = [c for g in METRICS.values() for c in g]
missing = [c for c in cols if c not in zips.columns]
assert not missing, missing

zips["zip"] = zips["Zip Code"].astype(str).str.zfill(5)
zips["fac"] = zips["zip"].astype(int).map(counts).fillna(0).astype(int)
assert zips["fac"].sum() == 45 - int((~fac["Zipcode"].astype(int).isin(zips["zip"].astype(int))).sum())
for c in cols + ["Total Population"]:
    zips[c] = pd.to_numeric(zips[c], errors="coerce")
# A median household income of 0 is a suppressed ACS estimate (all 23 cases are ZIPs with tiny populations).
zips.loc[zips["Median Household Income"] <= 0, "Median Household Income"] = np.nan
zips["metro"] = zips["Zip Code"].astype(int).map(in_metro).fillna(False).astype(bool)

geo = zips[["zip", "City", "County", "State", "metro", "fac", "Total Population", "INTPTLAT20", "INTPTLON20"] + cols + ["geometry"]].copy()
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
             "fac": int(row["fac"]), "pop": r(row["Total Population"], 0),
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
    "scraped": 124,
    "metroZips": int(zips["metro"].sum()),
    "metricGroups": [{"group": g, "idx": [cols.index(c) for c in cs]} for g, cs in METRICS.items()],
    "metrics": [LABEL[c] for c in cols],
    "money": [i for i, c in enumerate(cols) if "Home Value" in c or "Income" in c],
    "zips": {"type": "FeatureCollection", "features": features},
    "outlines": {"Cook County": outline("cook_county.gpkg", 0.002), "Chicago": outline("chicagoproper.gpkg", 0.001)},
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("window.DC = " + json.dumps(data, separators=(",", ":"), ensure_ascii=False) + ";\n", encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB): {len(facilities)} facilities, {len(features)} ZIPs, "
      f"{int(zips['fac'].sum())} facilities inside the 660 ZIPs, {int((zips['fac'] > 0).sum())} ZIPs with one")
