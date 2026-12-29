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

data = {
    "totals": totals, "byBoro": by_boro, "byClass": by_class, "hist": hist, "levelCounts": level_counts,
    "props": props, "examples": examples,
    "features": [{"name": n, "imp": int(v)} for n, v in zip(fi["Feature"], fi["Importance"])],
    "nFeatures": int(len(pd.read_csv(SRC / "outputs" / "lgbm_feature_importance.csv"))),
    "models": models, "baseline": baseline, "confusion": cm.tolist(),
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text("window.NYC = " + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
print(f"Wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB): {len(props)} properties, examples {examples}")
