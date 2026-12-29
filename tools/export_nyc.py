"""Export the data behind /nyc-property-tax/ from the NYC property tax project.

Usage:
    <project>/.venv/bin/python tools/export_nyc.py <path to nyc_property_taxes_local>

Labels are recomputed with the method in python_scripts/classifying_data.py (six peer dimensions,
five-level fallback, minimum group size 10, +/-15% of the peer-group median of assessed value per
square foot, market value in 20 bins). The committed parquet carries an earlier run with 5 market-value
bins; this script reproduces both and checks each against its published counts before writing anything.

Writes nyc-property-tax/data/nyc.js (window.NYC = {...}) so the page also opens from a local folder.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SRC = Path(sys.argv[1]).expanduser()
OUT = Path(__file__).resolve().parent.parent / "nyc-property-tax" / "data" / "nyc.js"

THRESHOLD, MIN_GROUP_SIZE = 0.15, 10
YEARS = [2020, 2021, 2022, 2023, 2024, 2025]
BORO = {1: "Manhattan", 2: "Bronx", 3: "Brooklyn", 4: "Queens", 5: "Staten Island"}
HIER = [
    ["BORO", "BLDG_CLASS", "FINTAXCLASS", "YRBUILT_BIN", "RESAREA_BIN", "MKTVAL_BIN"],
    ["BORO", "BLDG_CLASS", "FINTAXCLASS", "YRBUILT_BIN", "MKTVAL_BIN"],
    ["BORO", "BLDG_CLASS", "FINTAXCLASS", "MKTVAL_BIN"],
    ["BORO", "BLDG_CLASS", "FINTAXCLASS"],
    ["BORO", "BLDG_CLASS"],
]
SHORT = {"overvalued": "o", "undervalued": "u", "fairly_valued": "f", "unknown": "-"}


def add_bins(df, q_mkt):
    """Same binning as classifying_data.py."""
    out = df.copy()
    out["YRBUILT_BIN"] = (out["YRBUILT"].fillna(0) // 10 * 10).astype(int).astype(str)
    ra = out["RESIDENTIAL_AREA_GROSS"].fillna(out["RESIDENTIAL_AREA_GROSS"].median())
    rb = pd.qcut(ra, q=5, duplicates="drop", retbins=True)[1]
    out["RESAREA_BIN"] = pd.cut(ra, bins=rb, labels=["xs", "sm", "md", "lg", "xl"][:len(rb) - 1],
                                include_lowest=True).astype(str)
    mv = out["FINMKTTOT_FY2025"].fillna(out["FINMKTTOT_FY2025"].median())
    mb = pd.qcut(mv, q=q_mkt, duplicates="drop", retbins=True)[1]
    out["MKTVAL_BIN"] = pd.cut(mv, bins=mb, labels=[f"q{i + 1}" for i in range(len(mb) - 1)],
                               include_lowest=True).astype(str)
    return out


def classify(d, value_col):
    """classify_with_fallback from classifying_data.py, also returning the level each row resolved at."""
    vps = d[value_col] / d["GROSS_SQFT"]
    res = pd.Series("unknown", index=d.index)
    level = pd.Series(-1, index=d.index)
    unresolved = d.index.copy()
    for li, cols in enumerate(HIER):
        if len(unresolved) == 0:
            break
        sub, sv = d.loc[unresolved], vps.loc[unresolved]
        keys = [sub[c] for c in cols]
        size = sv.groupby(keys).transform("count")
        med = sv.groupby(keys).transform("median")
        ok = size >= MIN_GROUP_SIZE
        res.loc[unresolved[ok]] = np.select(
            [sv[ok] > med[ok] * (1 + THRESHOLD), sv[ok] < med[ok] * (1 - THRESHOLD)],
            ["overvalued", "undervalued"], default="fairly_valued")
        level.loc[unresolved[ok]] = li
        unresolved = unresolved[~ok]
    return res, level


def label_year(d, col):
    m = d[col].notna() & (d[col] > 0)
    lab = pd.Series("unknown", index=d.index)
    lvl = pd.Series(-1, index=d.index)
    r, l = classify(d[m], col)
    lab[m], lvl[m] = r, l
    return lab, lvl, m


print("Loading parquet ...")
raw = pd.read_parquet(SRC / "data" / "processed_labeled_data.parquet")
assert len(raw) == 1_110_445, len(raw)

# Check 1: 5 market-value bins reproduce the labels stored in the parquet, row for row.
d5 = add_bins(raw, 5)
lab5, _, _ = label_year(d5, "FINACTTOT")
assert (lab5 == raw["target_2026"]).all(), "5-bin reproduction does not match the stored labels"
print("  5 bins reproduce the stored FY2026 labels exactly")

# The method as published: 20 market-value bins.
d = add_bins(raw, 20)
lab26, lvl26, mask26 = label_year(d, "FINACTTOT")
counts = lab26.value_counts().to_dict()
expected = {"fairly_valued": 625_030, "overvalued": 245_256, "undervalued": 227_273, "unknown": 12_886}
assert counts == expected, counts
print("  20 bins reproduce the README counts:", counts)

hist_labels = {}
for y in YEARS:
    hist_labels[y], _, _ = label_year(d, f"FINACTTOT_FY{y}")
    print(f"  FY{y} labeled")

d["label"] = lab26
d["level"] = lvl26
d["vps"] = d["FINACTTOT"] / d["GROSS_SQFT"]
d["boro_name"] = d["BORO"].map(BORO)

# ── Summary figures ──────────────────────────────────────────────────────────
known = d[d["label"] != "unknown"]
totals = {k: int(v) for k, v in counts.items()}
totals["total"] = int(len(d))
totals["labeled"] = int(len(known))

by_boro = []
for code, name in BORO.items():
    s = d[d["BORO"] == code]["label"].value_counts()
    by_boro.append({"boro": name, "o": int(s.get("overvalued", 0)), "f": int(s.get("fairly_valued", 0)),
                    "u": int(s.get("undervalued", 0)), "x": int(s.get("unknown", 0))})

top_cls = known["BLDG_CLASS"].value_counts().head(15).index
by_class = []
for c in top_cls:
    s = known[known["BLDG_CLASS"] == c]["label"].value_counts()
    by_class.append({"cls": c, "o": int(s.get("overvalued", 0)), "f": int(s.get("fairly_valued", 0)),
                     "u": int(s.get("undervalued", 0))})

# Assessed value per sq ft by borough, split by label: labels are relative to peers, not to a citywide level.
hist = {}
for code, name in BORO.items():
    b = known[known["BORO"] == code]
    hi = float(np.nanpercentile(b["vps"], 99))
    edges = np.linspace(0, hi, 41)
    row = {"edges": [round(float(e), 2) for e in edges]}
    for lab, k in (("overvalued", "o"), ("fairly_valued", "f"), ("undervalued", "u")):
        row[k] = np.histogram(b.loc[b["label"] == lab, "vps"].clip(upper=hi), bins=edges)[0].astype(int).tolist()
    hist[name] = row

levels = d.loc[d["level"] >= 0, "level"].value_counts().sort_index()
level_counts = [int(levels.get(i, 0)) for i in range(len(HIER))]

# ── Property sample ──────────────────────────────────────────────────────────
old = json.loads((SRC / "app_deploy" / "sample_properties.json").read_text())
old_bbls = [str(p["BBL"]) for p in old]
d["BBL"] = d["BBL"].astype(str)
pool = d[(d["label"] != "unknown") & ~d["BBL"].isin(old_bbls)]
rng = 2026
parts = [pool[(pool["BORO"] == b) & (pool["label"] == lab)].sample(60, random_state=rng)
         for b in BORO for lab in ("overvalued", "fairly_valued", "undervalued")]
sample = pd.concat([d[d["BBL"].isin(old_bbls)]] + parts)
assert len(sample) == 1000 and sample["BBL"].is_unique, len(sample)

# Peer statistics for each sampled property: its actual labeling group at the level it resolved.
elig = d[mask26]
groupers = {}
for li, cols in enumerate(HIER):
    groupers[li] = elig[elig["level"].isin([*range(li, len(HIER)), -1])].groupby(cols)["vps"]


def peer_stats(row):
    li = int(row["level"])
    if li < 0:
        return None
    key = tuple(row[c] for c in HIER[li])
    g = groupers[li].get_group(key)
    med = float(g.median())
    # The label must follow from these stats, or the export is wrong.
    v = row["vps"]
    lab = "overvalued" if v > med * 1.15 else "undervalued" if v < med * 0.85 else "fairly_valued"
    assert lab == row["label"], (row["BBL"], lab, row["label"])
    return {"lvl": li, "n": int(g.size), "med": round(med, 2),
            "p25": round(float(g.quantile(0.25)), 2), "p75": round(float(g.quantile(0.75)), 2)}


def num(x, nd=0):
    return None if pd.isna(x) else (int(round(float(x))) if nd == 0 else round(float(x), nd))


props = []
for _, r in sample.iterrows():
    labs = "".join(SHORT[hist_labels[y].loc[r.name]] for y in YEARS) + SHORT[r["label"]]
    yb = int(r["YRBUILT"]) if pd.notna(r["YRBUILT"]) and r["YRBUILT"] > 0 else None
    props.append({
        "bbl": r["BBL"], "boro": BORO[int(r["BORO"])], "cls": str(r["BLDG_CLASS"]).strip(),
        "tax": str(r["FINTAXCLASS"]).strip(), "zip": str(r["ZIP_CODE"]).strip(),
        "street": " ".join(str(r["STREET_NAME"]).split()).title() if pd.notna(r["STREET_NAME"]) else "",
        "sqft": num(r["GROSS_SQFT"]), "built": yb, "units": num(r["UNITS"]), "bldgs": num(r["NUM_BLDGS"]),
        "floors": num(r["BLD_STORY"], 1),
        "av": [num(r[f"FINACTTOT_FY{y}"]) for y in YEARS] + [num(r["FINACTTOT"])],
        "lab": labs,
        "group": {"decade": r["YRBUILT_BIN"], "size": r["RESAREA_BIN"], "value": r["MKTVAL_BIN"]},
        "peer": peer_stats(r),
    })

# Example picks: one per label, moderate distance from the median (as the old app chose them).
examples = {}
for lab, target in (("f", 1.0), ("o", 1.3), ("u", 0.8)):
    cands = [p for p in props if p["lab"][-1] == lab and p["peer"] and p["peer"]["n"] >= 30 and p["sqft"]]
    best = min(cands, key=lambda p: abs(p["av"][-1] / p["sqft"] / p["peer"]["med"] - target))
    examples[lab] = best["bbl"]

# ── Method figures, from the project's own files ─────────────────────────────
fi = pd.read_csv(SRC / "outputs" / "lgbm_feature_importance.csv").head(15)
lin = pd.read_csv(SRC / "outputs" / "linear_model_results.csv")
models = [{"model": m, "acc": float(a), "f1": float(f)} for m, a, f in
          zip(lin["Model"], lin["Test Accuracy"], lin["Test F1 Macro"])]
# LightGBM test-set confusion matrix as printed in outputs/lgbm_confusion_matrix.png (commit ff9f84a, the
# 20-bin retrain). Rows are true labels, columns predicted, order under / fair / over.
cm = np.array([[38744, 6597, 114], [6472, 111523, 7011], [159, 6837, 42055]])
acc = np.trace(cm) / cm.sum()
prec, rec = np.diag(cm) / cm.sum(axis=0), np.diag(cm) / cm.sum(axis=1)
f1 = float(np.mean(2 * prec * rec / (prec + rec)))
assert round(acc, 4) == 0.8761 and round(f1, 4) == 0.8672, (acc, f1)  # README.md, Model Performance table
assert cm.sum() == round(0.2 * totals["labeled"]), cm.sum()  # 20% test split of the labeled properties
models.append({"model": "LightGBM", "acc": round(float(acc), 4), "f1": round(f1, 4)})

# Majority-class baseline: always predict "fairly valued". The old app compared LightGBM's macro F1 with this
# baseline's accuracy (0.570); its macro F1 is far lower, since two of the three classes score zero.
share_fair = cm[1].sum() / cm.sum()  # share of "fairly valued" in the test set
assert abs(share_fair - 0.570) < 0.001, share_fair
baseline = {"model": "Majority class", "acc": round(share_fair, 4), "f1": round(2 * share_fair / (share_fair + 1) / 3, 4)}

# ── Feature dictionary ───────────────────────────────────────────────────────
# Plain names and construction for the 15 most-used features, written from python_scripts/feature_engineering.py,
# with distributions computed by that same function over the labeled properties (no sales join, as it adds none
# of these 15). "Assessed value" is FINACTTOT, the final actual assessed value.
FEAT = {
    "SQFT_PER_UNIT": ("Floor area per unit", "Physical", "sqft",
        "Gross floor area divided by the number of units (at least one), capped at 50,000 sq ft."),
    "AGE_X_ASSESS_PER_SQFT": ("Building age × assessed value per sq ft", "Interaction", "num",
        "Building age multiplied by the FY2025 assessed value per square foot of floor area, capped at 1,000,000. "
        "It lets the model read the same assessment level differently in old and new buildings."),
    "ASSESS_VS_BLDG_CLASS_MEDIAN": ("Assessment relative to building class", "Assessment level", "ratio",
        "FY2025 assessed value divided by the median FY2025 assessed value of its building class, capped at 10. "
        "A value of 1 is the class median."),
    "ASSESS_VOLATILITY": ("Volatility of yearly assessment changes", "Trends", "pts",
        "Standard deviation of the five year-over-year changes in assessed value, FY2021 to FY2025. "
        "Each change is capped between −100% and +500%."),
    "ASSESS_VS_ZIP_MEDIAN": ("Assessment relative to ZIP code", "Location", "ratio",
        "FY2025 assessed value divided by the median FY2025 assessed value in its ZIP code, capped at 10. "
        "A value of 1 is the ZIP code median."),
    "COVERAGE_RATIO": ("Floor area to lot area", "Physical", "ratio",
        "Gross floor area divided by lot area, capped at 50: the same idea as the floor area ratio in zoning."),
    "ASSESS_ACCEL_FY2022": ("Change in assessment growth, FY2022", "Trends", "pts",
        "FY2022 year-over-year change in assessed value minus the FY2021 change. Positive when growth sped up."),
    "ZIP_CODE_CODE": ("ZIP code", "Location", "cat",
        "The property’s ZIP code, stored as an integer code with ZIP codes in sorted order. The number has no "
        "magnitude; the trees use it to separate groups of ZIP codes."),
    "LOG_ASSESS_PER_SQFT": ("Assessed value per sq ft (log)", "Assessment level", "log",
        "Natural log of one plus the FY2025 assessed value per square foot of floor area."),
    "ASSESS_ACCEL_FY2024": ("Change in assessment growth, FY2024", "Trends", "pts",
        "FY2024 year-over-year change in assessed value minus the FY2023 change. Positive when growth sped up."),
    "ASSESS_YOY_FY2025": ("Assessment growth, FY2025", "Trends", "pct",
        "Change in assessed value from FY2024 to FY2025, as a share of FY2024, capped between −100% and +500%."),
    "ZIP_ASSESS_STD": ("Spread of assessments in the ZIP code", "Location", "money",
        "Standard deviation of FY2025 assessed values across all properties in the same ZIP code."),
    "ASSESS_YOY_FY2024": ("Assessment growth, FY2024", "Trends", "pct",
        "Change in assessed value from FY2023 to FY2024, as a share of FY2023, capped between −100% and +500%."),
    "LOG_LAND_AREA": ("Lot area (log)", "Physical", "log",
        "Natural log of one plus the lot area in square feet."),
    "BUILDING_AGE": ("Building age", "Physical", "years",
        "2026 minus the year built, kept between 0 and 200 years."),
}
assert list(FEAT) == list(fi["Feature"]), "the top 15 features changed; update the dictionary"

del d5, raw
sys.path.insert(0, str(SRC / "python_scripts"))
from feature_engineering import engineer_features  # noqa: E402

base = pd.read_parquet(SRC / "data" / "processed_labeled_data.parquet")
base = base[(lab26 != "unknown").to_numpy()].copy()
lab_known = lab26[lab26 != "unknown"].to_numpy()
fe, _, _ = engineer_features(base, sales_path=None)
fe = fe[list(FEAT)].copy()
fe["label"] = lab_known
condo = base["BLDG_CLASS"].astype(str).str.startswith("R").to_numpy()
del base
assert len(fe) == totals["labeled"], len(fe)
zero_year = int((fe["BUILDING_AGE"] == 200).sum())
zero_lot = int((fe["COVERAGE_RATIO"] == 50).sum())
no_land = (fe["LOG_LAND_AREA"] == 0).to_numpy()
zero_land, zero_land_condo = int(no_land.sum()), float(condo[no_land].mean())
print(f"  no recorded lot area: {zero_land:,}, of which condominium classes {zero_land_condo:.1%}")
assert zero_land_condo > 0.95, "the lot-area note says nearly all are condominium units"
print(f"  features rebuilt for {len(fe):,} properties; age at the 200 cap: {zero_year:,}; coverage at the 50 cap: {zero_lot:,}")

dictionary = []
for code, (plain, group, kind, how) in FEAT.items():
    x = fe[code].astype(float)
    entry = {"code": code, "name": plain, "group": group, "kind": kind, "how": how,
             "imp": int(fi.loc[fi["Feature"] == code, "Importance"].iloc[0])}
    if kind == "cat":
        entry["n"] = int(x.nunique())
    else:
        lo, hi = (float(v) for v in np.nanpercentile(x, [1, 99]))
        if hi <= lo:
            lo, hi = float(x.min()), float(x.max())
        # Long right tails (99th percentile over four times the median) get log-spaced bins, so the bulk of the
        # distribution is not squeezed into the first few bars.
        med = float(np.nanmedian(x))
        logx = kind != "log" and lo > 0 and med > 0 and hi / med > 4
        edges = np.geomspace(lo, hi, 31) if logx else np.linspace(lo, hi, 31)
        if logx:
            entry["logx"] = True
        entry.update({"edges": [float(f"{e:.6g}") for e in edges],
                      "q": [float(f"{v:.6g}") for v in np.nanpercentile(x, [25, 50, 75])],
                      "out": round(float(((x < lo) | (x > hi)).mean()), 4)})
        for lab, k in (("undervalued", "u"), ("fairly_valued", "f"), ("overvalued", "o")):
            xs = x[fe["label"] == lab].clip(lo, hi)
            entry[k] = np.histogram(xs, bins=edges)[0].astype(int).tolist()
            entry["m" + k] = float(f"{float(np.nanmedian(x[fe['label'] == lab])):.6g}")
    if code == "BUILDING_AGE":
        entry["note"] = (f"{zero_year:,} properties sit at the cap of 200, almost all of them with no recorded year "
                         "built (stored as 0), so the top of the range mostly means unknown age.")
    if code == "COVERAGE_RATIO":
        entry["note"] = (f"{zero_lot:,} properties sit at the cap of 50: condominium units, nearly all recorded with "
                         "no land area.")
    if code == "LOG_LAND_AREA":
        entry["note"] = (f"{zero_land:,} properties have no recorded lot area, so their value is 0 and they fill the "
                         "first bar. Nearly all are condominium units.")
    dictionary.append(entry)
del fe, condo

data = {
    "totals": totals, "byBoro": by_boro, "byClass": by_class, "hist": hist, "levelCounts": level_counts,
    "props": props, "examples": examples,
    "features": dictionary,
    "nFeatures": int(len(pd.read_csv(SRC / "outputs" / "lgbm_feature_importance.csv"))),
    "models": models, "baseline": baseline, "confusion": cm.tolist(),
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("window.NYC = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB): {len(props)} properties, examples {examples}")
