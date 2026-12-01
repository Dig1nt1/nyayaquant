"""Train the win/settle/lose model and write artifacts/meta.json.

Run after build_dataset.py:  python scripts/train.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.engine import CATEGORICAL, CLASSES, FEATURES  # noqa: E402

ART = ROOT / "artifacts"
MIN_LEVEL_COUNT = 30  # rarer categories collapse to "other" (unseen at inference too)

df = pd.read_parquet(ART / "cases.parquet")
print(f"cases: {len(df):,}")

levels = {}
for c in CATEGORICAL:
    vc = df[c].value_counts()
    levels[c] = sorted(vc[vc >= MIN_LEVEL_COUNT].index.astype(str).tolist())
    df[c] = pd.Categorical(df[c].astype("string"), categories=levels[c])

dec = df[df.outcome.isin(CLASSES)].copy()
y = dec.outcome.map({k: i for i, k in enumerate(CLASSES)}).to_numpy()
X = dec[FEATURES].copy()
X["filing_year"] = X.filing_year.astype(float)

# time-based split: train on older filings, test on the most recent filing year
test_mask = (dec.filing_year >= dec.filing_year.max() - 1).to_numpy()
Xtr, Xte, ytr, yte = X[~test_mask], X[test_mask], y[~test_mask], y[test_mask]
print(f"decided: {len(dec):,}  train {len(Xtr):,}  test {len(Xte):,}")

params = dict(objective="multiclass", num_class=3, learning_rate=0.08, num_leaves=63,
              min_data_in_leaf=80, feature_fraction=0.9, bagging_fraction=0.8, bagging_freq=1,
              cat_smooth=20, cat_l2=10, max_cat_to_onehot=8, verbose=-1, seed=7)
dtr = lgb.Dataset(Xtr, ytr, categorical_feature=CATEGORICAL)
dte = lgb.Dataset(Xte, yte, categorical_feature=CATEGORICAL, reference=dtr)
model = lgb.train(params, dtr, num_boost_round=600, valid_sets=[dte],
                  callbacks=[lgb.early_stopping(40, verbose=False)])

p = model.predict(Xte, num_iteration=model.best_iteration)
auc_win = roc_auc_score(yte == 2, p[:, 2])
macro = roc_auc_score(yte, p, multi_class="ovr")
acc = (p.argmax(1) == yte).mean()
base = (yte == np.bincount(ytr).argmax()).mean()
print(f"AUC(win vs rest) {auc_win:.3f}  macro-AUC {macro:.3f}  acc {acc:.3f} (majority baseline {base:.3f})  "
      f"best_iter {model.best_iteration}")

# refit on everything with the chosen number of rounds
model = lgb.train(params, lgb.Dataset(X, y, categorical_feature=CATEGORICAL),
                  num_boost_round=max(model.best_iteration, 50))
model.save_model(str(ART / "win_model.txt"))

# ---------------------------------------------------------------- meta for the UI
groups = df.case_group.value_counts()
case_groups = [g for g in groups.index.astype(str) if groups[g] >= 500]
states = sorted(df.state.dropna().astype(str).unique().tolist())
districts = {s: sorted(g.district.dropna().astype(str).unique().tolist())
             for s, g in df.groupby("state", observed=True)}
cc = df.groupby(["state", "district", "court"], observed=True).size()
courts: dict[str, list[str]] = {}
for (s, d, c), n in cc.items():
    if n >= 50:
        courts.setdefault(f"{s}|{d}", []).append(str(c))
for k in courts:
    courts[k].sort()

meta = {
    "case_groups": case_groups, "states": states, "districts": districts, "courts": courts,
    "levels": levels, "auc": round(float(auc_win), 2), "macro_auc": round(float(macro), 3),
    "latest_filing_year": int(df.filing_year.max()),
    "stats": {
        "n_cases": int(len(df)), "n_disposed": int(df.disposed.sum()),
        "n_judges": int(df.judge.nunique()), "n_courts": int(cc.shape[0]),
        "years": f"{int(df.filing_year.min())}–{int(df.filing_year.max())}",
        "auc": round(float(auc_win), 2),
    },
}
(ART / "meta.json").write_text(json.dumps(meta))
print("wrote win_model.txt + meta.json")
