"""NyayaQuant prediction engine.

Reads artifacts produced by scripts/build_dataset.py + scripts/train.py:
  artifacts/cases.parquet   one row per case (see build_dataset.py for schema)
  artifacts/win_model.txt   LightGBM multiclass model (lose/settle/win for complainant)
  artifacts/meta.json       dropdown lists, stats, category levels, model AUC
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ART = Path(__file__).resolve().parent.parent / "artifacts"
MIN_COHORT = 250          # widen the comparison cohort until it has at least this many cases
RECOVERY_ON_WIN = 0.70    # share of claim actually collected after a win (enforcement haircut)
RECOVERY_ON_SETTLE = 0.55 # share of claim typically recovered via compromise
LEGAL_COST_SHARE = 0.06   # legal costs as share of claim, spread over the life of the case
BID_MARGIN = 0.30         # funder's required margin below fair value
# case types where a "settlement" usually means the money is actually paid (compounding under s.138, MACT awards)
RECOVERY_OVERRIDES = {
    "Cheque bounce (NI Act s.138)": (0.80, 0.85),  # (on win, on settle); courts can award up to 2x the cheque
    "Motor Vehicles Act cases": (0.85, 0.75),
    "Land acquisition compensation": (0.90, 0.80),
}

FEATURES = ["case_group", "state", "district", "court", "judge", "filing_year",
            "female_petitioner", "female_defendant"]
CATEGORICAL = ["case_group", "state", "district", "court", "judge"]
CLASSES = ["lose", "settle", "win"]


@dataclass
class Engine:
    cases: pd.DataFrame
    meta: dict
    model: object | None
    cnr_pos: pd.Series | None = None
    cutoff: pd.Timestamp | None = None
    prefix4: pd.DataFrame | None = None
    prefix6: pd.Series | None = None

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls) -> "Engine":
        cases = pd.read_parquet(ART / "cases.parquet")
        meta = json.loads((ART / "meta.json").read_text())
        model = None
        if (ART / "win_model.txt").exists():
            try:
                import lightgbm as lgb
                model = lgb.Booster(model_file=str(ART / "win_model.txt"))
            except Exception as e:  # e.g. macOS without libomp: fall back to cohort statistics
                print(f"[engine] LightGBM model not loaded ({type(e).__name__}: {e}); using cohort odds")
        for c in CATEGORICAL:  # keep every value for filtering; model levels are applied per query
            cases[c] = cases[c].astype("category")
        eng = cls(cases, meta, model)
        eng._build_cnr_index()
        eng.sample_cnr()  # warm the demo sampling pools
        return eng

    def _build_cnr_index(self) -> None:
        c = self.cases
        cnr = c.cnr.astype(str)
        self.cnr_pos = pd.Series(np.arange(len(c)), index=cnr)
        self.cnr_pos = self.cnr_pos[~self.cnr_pos.index.duplicated()]
        # snapshot date = the date pending cases were censored at in build_dataset.py
        pend = ~c.disposed
        self.cutoff = (c.filing[pend] + pd.to_timedelta(c.days[pend], unit="D")).max()
        p4 = pd.DataFrame({"p": cnr.str[:4], "state": c.state.astype(str), "district": c.district.astype(str)})
        self.prefix4 = p4.groupby("p")[["state", "district"]].agg(lambda s: s.mode().iat[0])
        p6 = pd.DataFrame({"p": cnr.str[:6], "court": c.court.astype(str)})
        self.prefix6 = p6.groupby("p")["court"].agg(lambda s: s.mode().iat[0])

    # ------------------------------------------------------------------ cohorts
    def cohort(self, q: dict) -> tuple[pd.DataFrame, str, str]:
        """Most specific slice of history with enough cases: court > district > state > India."""
        df = self.cases[self.cases.case_group == q["case_group"]]
        levels = [
            ("court", lambda d: d[(d.state == q.get("state")) & (d.district == q.get("district")) & (d.court == q.get("court"))],
             f"{q.get('court')}, {q.get('district')}"),
            ("district", lambda d: d[(d.state == q.get("state")) & (d.district == q.get("district"))],
             f"{q.get('district')} district"),
            ("state", lambda d: d[d.state == q.get("state")], f"{q.get('state')}"),
        ]
        for name, f, label in levels:
            if name == "court" and not q.get("court"):
                continue
            if name == "district" and not q.get("district"):
                continue
            if name == "state" and not q.get("state"):
                continue
            sub = f(df)
            if len(sub) >= MIN_COHORT:
                return sub, name, label
        return df, "national", "All India"

    # ------------------------------------------------------------------ duration
    def kaplan_meier(self, df: pd.DataFrame) -> dict:
        t = (df["days"].to_numpy() / 365.25)
        e = df["disposed"].to_numpy().astype(bool)
        order = np.argsort(t)
        t, e = t[order], e[order]
        uniq = np.unique(t[e])
        # vectorised KM on a grid of event times (thinned for payload size)
        at_risk = len(t) - np.searchsorted(t, uniq, side="left")
        events = np.searchsorted(t[e], uniq, side="right") - np.searchsorted(t[e], uniq, side="left")
        surv = np.cumprod(1 - events / at_risk)
        horizon = float(t.max()) if len(t) else 0.0
        grid = np.linspace(0, horizon, 80)
        idx = np.searchsorted(uniq, grid, side="right") - 1
        s_grid = np.where(idx >= 0, surv[np.clip(idx, 0, None)], 1.0)

        def p_by(years):
            if years > horizon:
                return None
            i = np.searchsorted(uniq, years, side="right") - 1
            return float(1 - (surv[i] if i >= 0 else 1.0))

        below = np.where(surv <= 0.5)[0]
        median = float(uniq[below[0]]) if len(below) else None
        # restricted mean time to resolution (area under S) – used for discounting
        steps = np.diff(np.concatenate([[0], uniq, [horizon]]))
        rmst = float(np.sum(steps * np.concatenate([[1.0], surv])))
        return {
            "km": [[round(float(a), 3), round(float(b), 4)] for a, b in zip(grid, s_grid)],
            "median_years": median, "p1": p_by(1.0), "p3": p_by(3.0),
            "rmst_years": rmst, "horizon_years": horizon, "n": int(len(t)),
        }

    # ------------------------------------------------------------------ outcomes
    def odds(self, q: dict, cohort: pd.DataFrame) -> dict:
        decided = cohort[cohort.outcome.isin(CLASSES)]
        emp = decided.outcome.value_counts(normalize=True).reindex(CLASSES).fillna(0)
        method = "empirical"
        probs = emp.to_numpy()
        if self.model is not None:
            row = self._feature_row(q, cohort)
            p = self.model.predict(row)[0]
            # blend model with empirical cohort rate (shrink towards observed history)
            w = min(1.0, len(decided) / 2000) * 0.5
            probs = (1 - w) * p + w * emp.to_numpy()
            method = f"LightGBM (AUC {self.meta.get('auc', '—')}) + cohort"
        lose, settle, win = (float(x) for x in probs / probs.sum())
        if q.get("side") == "accused":
            win, lose = lose, win
        return {"win": win, "settle": settle, "lose": lose, "n_disposed": int(len(decided)), "method": method}

    def _feature_row(self, q: dict, cohort: pd.DataFrame) -> pd.DataFrame:
        row = {
            "case_group": q["case_group"], "state": q.get("state"), "district": q.get("district"),
            "court": q.get("court"), "judge": None,
            "filing_year": float(self.meta.get("latest_filing_year", 2018)),
            "female_petitioner": float(cohort.female_petitioner.mean()) if len(cohort) else np.nan,
            "female_defendant": float(cohort.female_defendant.mean()) if len(cohort) else np.nan,
        }
        df = pd.DataFrame([row])
        for c in CATEGORICAL:
            df[c] = pd.Categorical(df[c], categories=self.meta["levels"][c])
        return df[FEATURES]

    def drivers(self, q: dict) -> list[dict]:
        """Explain the odds as 'this slice vs its parent' differences in complainant win-rate."""
        g = self.cases[(self.cases.case_group == q["case_group"]) & self.cases.outcome.isin(CLASSES)]

        def rate(d):
            return (d.outcome == "win").mean() if len(d) >= 60 else None

        out = []
        nat = rate(g)
        sign = -1 if q.get("side") == "accused" else 1
        st = g[g.state == q.get("state")] if q.get("state") else None
        if st is not None and rate(st) is not None and nat is not None:
            out.append({"label": f"{q['state']} vs all-India for this case type", "effect": sign * (rate(st) - nat)})
        if q.get("district") and st is not None:
            di = st[st.district == q["district"]]
            if rate(di) is not None and rate(st) is not None:
                out.append({"label": f"{q['district']} vs rest of {q['state']}", "effect": sign * (rate(di) - rate(st))})
                if q.get("court"):
                    co = di[di.court == q["court"]]
                    if rate(co) is not None:
                        out.append({"label": f"{q['court']} vs district average", "effect": sign * (rate(co) - rate(di))})
        settle = (g.outcome == "settle").mean() if len(g) else 0
        if settle > 0.15:
            out.append({"label": f"{settle:.0%} of these cases end in compromise – a settlement path exists", "effect": 0.0001})
        return sorted(out, key=lambda d: -abs(d["effect"]))[:4]

    # ------------------------------------------------------------------ judges
    def judges(self, q: dict, cohort: pd.DataFrame, level: str) -> tuple[list[dict], str]:
        d = cohort[cohort.judge.notna()]
        if level == "national" or d.empty:
            return [], "no judge data"
        decided = d[d.outcome.isin(CLASSES)]
        avg = (decided.outcome == "win").mean() if len(decided) else np.nan
        rows = []
        for j, grp in d.groupby("judge", observed=True):
            dec = grp[grp.outcome.isin(CLASSES)]
            if len(grp) < 25 or len(dec) < 10:
                continue
            wr = (dec.outcome == "win").mean()
            if q.get("side") == "accused":
                wr = (dec.outcome == "lose").mean()
            base = avg if q.get("side") != "accused" else (decided.outcome == "lose").mean()
            rows.append({
                "judge": str(j), "position": str(grp.judge_position.mode().iat[0]) if grp.judge_position.notna().any() else "—",
                "cases": int(len(grp)), "median_years": float(grp[grp.disposed].days.median() / 365.25) if grp.disposed.any() else None,
                "win_rate": float(wr), "vs_avg": float(wr - base),
            })
        rows.sort(key=lambda r: -r["cases"])
        return rows[:8], f"busiest judges · {level} cohort"

    # ------------------------------------------------------------------ similar
    def similar(self, q: dict, cohort: pd.DataFrame, n: int = 8) -> list[dict]:
        d = cohort[cohort.disposed & cohort.outcome.isin(CLASSES)].copy()
        if d.empty:
            return []
        # rank: same court first, then same district, then most recent decisions
        d["_score"] = (d.court == q.get("court")).astype(int) * 2 + (d.district == q.get("district")).astype(int)
        d = d.sort_values(["_score", "decision"], ascending=[False, False])
        # pick comparables in proportion to how these cases actually end, most relevant first
        mix = d.outcome.value_counts(normalize=True)
        quota = {k: max(1, round(v * n)) for k, v in mix.items() if v >= 0.05}
        d = pd.concat([d[d.outcome == k].head(c) for k, c in quota.items()]).sort_values(
            ["_score", "decision"], ascending=[False, False]).head(n)
        flip = {"win": "lose", "lose": "win", "settle": "settle"}
        return [{
            "cnr": r.cnr, "court": f"{r.court}, {r.district}", "filed": str(r.filing.date()),
            "decided": str(r.decision.date()), "days": int(r.days),
            "outcome": flip[r.outcome] if q.get("side") == "accused" else r.outcome,
            "disposition": r.disposition,
        } for r in d.itertuples()]

    # ------------------------------------------------------------------ valuation
    @staticmethod
    def valuation(q: dict, odds: dict, dur: dict) -> dict:
        claim = float(q.get("claim") or 0)
        r = float(q.get("rate") or 0.18)
        t = dur["median_years"] if dur["median_years"] is not None else max(dur["rmst_years"], dur["horizon_years"])
        disc = (1 + r) ** (-t)
        if q.get("side") == "accused":
            # value of the exposure = expected payout if we lose / settle, discounted
            liability = claim * (odds["lose"] * 1.0 + odds["settle"] * RECOVERY_ON_SETTLE) * disc
            return {
                "claim": claim, "fair": liability, "bid": liability * (1 + BID_MARGIN), "discount": liability / claim if claim else 0,
                "expected_years": t, "labels": ["EXPOSURE", "EXPECTED LIABILITY", "INSURANCE PREMIUM", "LIABILITY / EXPOSURE"],
                "formula": f"Expected liability = claim × (P(lose) {odds['lose']:.0%} + P(settle) {odds['settle']:.0%} × {RECOVERY_ON_SETTLE:.0%}) "
                           f"÷ (1+{r:.0%})^{t:.1f}y.  Bid = cost to insure this risk.",
            }
        rw, rs = RECOVERY_OVERRIDES.get(q.get("case_group"), (RECOVERY_ON_WIN, RECOVERY_ON_SETTLE))
        gross = claim * (odds["win"] * rw + odds["settle"] * rs)
        fair = gross * disc - claim * LEGAL_COST_SHARE
        fair = max(fair, 0.0)
        bid = fair * (1 - BID_MARGIN)
        return {
            "claim": claim, "fair": fair, "bid": bid, "discount": 1 - bid / claim if claim else 0, "expected_years": t,
            "labels": ["CLAIM", "FAIR VALUE TODAY", "NYAYAQUANT BID", "IMPLIED DISCOUNT"],
            "formula": f"Fair = claim × (P(win) {odds['win']:.0%} × {rw:.0%} recovery + P(settle) {odds['settle']:.0%} × {rs:.0%}) "
                       f"÷ (1+{r:.0%})^{t:.1f}y − {LEGAL_COST_SHARE:.0%} costs.  Bid = fair − {BID_MARGIN:.0%} margin.",
        }

    # ------------------------------------------------------------------ CNR lookup
    @staticmethod
    def _km_curve(df: pd.DataFrame):
        t = np.sort(df["days"].to_numpy() / 365.25)
        e = df["disposed"].to_numpy().astype(bool)[np.argsort(df["days"].to_numpy(), kind="stable")]
        uniq = np.unique(t[e])
        at_risk = len(t) - np.searchsorted(t, uniq, side="left")
        te = t[e]
        events = np.searchsorted(te, uniq, side="right") - np.searchsorted(te, uniq, side="left")
        surv = np.cumprod(1 - events / at_risk)
        horizon = float(t.max()) if len(t) else 0.0

        def S(x: float) -> float | None:
            if x > horizon:
                return None
            i = np.searchsorted(uniq, x, side="right") - 1
            return float(surv[i]) if i >= 0 else 1.0
        return S, uniq, surv, horizon

    def remaining(self, cohort: pd.DataFrame, elapsed: float) -> dict:
        """For a case still pending after `elapsed` years: how much longer, given it has lasted this long."""
        S, uniq, surv, horizon = self._km_curve(cohort)
        st = S(elapsed)
        out = {"elapsed_years": elapsed, "already_resolved_share": None, "p_next_1": None, "p_next_3": None,
               "median_remaining_years": None, "horizon_years": horizon}
        if st is None or st <= 0:
            return out
        out["already_resolved_share"] = 1 - st  # share of similar cases that were already over by this age
        for k, yrs in (("p_next_1", 1.0), ("p_next_3", 3.0)):
            s2 = S(elapsed + yrs)
            out[k] = None if s2 is None else 1 - s2 / st
        later = np.where((uniq > elapsed) & (surv <= st / 2))[0]
        out["median_remaining_years"] = float(uniq[later[0]] - elapsed) if len(later) else None
        return out

    def judge_card(self, judge: str | None, case_group: str, cohort: pd.DataFrame) -> dict | None:
        if not judge:
            return None
        g = self.cases[(self.cases.judge == judge) & (self.cases.case_group == case_group)]
        if len(g) < 10:
            return None
        dec = g[g.outcome.isin(CLASSES)]
        cdec = cohort[cohort.outcome.isin(CLASSES)]
        wr = float((dec.outcome == "win").mean()) if len(dec) else None
        base = float((cdec.outcome == "win").mean()) if len(cdec) else None
        return {
            "judge": judge, "cases": int(len(g)), "decided": int(len(dec)),
            "median_years": float(g[g.disposed].days.median() / 365.25) if g.disposed.any() else None,
            "win_rate": wr, "vs_avg": (wr - base) if wr is not None and base is not None else None,
        }

    def lookup_cnr(self, raw: str) -> dict:
        cnr = re.sub(r"[^A-Z0-9]", "", (raw or "").upper())
        if len(cnr) != 16 or not cnr[:4].isalpha() or not cnr[4:].isdigit():
            return {"found": False, "cnr": cnr, "error":
                    "A CNR is 16 characters: 4 letters (state + district) then 12 digits, e.g. MHPU040097872011."}
        pos = self.cnr_pos.get(cnr)
        if pos is None:
            dec = {"filing_year": int(cnr[-4:])}
            if cnr[:4] in self.prefix4.index:
                dec |= self.prefix4.loc[cnr[:4]].to_dict()
                if cnr[:6] in self.prefix6.index:
                    dec["court"] = str(self.prefix6.loc[cnr[:6]])
            return {"found": False, "cnr": cnr, "decoded": dec, "error":
                    "This CNR isn't in our 4.28M-case sample (it may be a different case type, a High Court case, "
                    "or filed after 2018). We decoded its court from the number. Pick the case type to price it."}

        r = self.cases.iloc[int(pos)]
        q = {"case_group": str(r.case_group), "state": str(r.state), "district": str(r.district),
             "court": str(r.court), "side": "complainant"}
        cohort, level, label = self.cohort(q)
        decided = bool(r.disposed)
        file = {
            "cnr": cnr, "case_group": q["case_group"], "case_type": str(r.get("case_type", "") or ""),
            "state": q["state"], "district": q["district"], "court": q["court"],
            "judge": None if pd.isna(r.judge) else str(r.judge),
            "judge_position": None if pd.isna(r.judge_position) else str(r.judge_position),
            "filed": str(r.filing.date()), "status": "DECIDED" if decided else "PENDING",
            "decided": str(r.decision.date()) if decided else None,
            "disposition": (r.disposition or None) if decided else None, "outcome": r.outcome if decided else None,
            "snapshot": str(self.cutoff.date()),
        }
        S, *_ = self._km_curve(cohort)
        if decided:
            yrs = float(r.days) / 365.25
            s = S(yrs)
            timeline = {"took_years": yrs, "faster_than_share": None if s is None else s}
        else:
            elapsed = float((self.cutoff - r.filing).days) / 365.25
            timeline = self.remaining(cohort, elapsed)
        return {"found": True, "cnr": cnr, "file": file, "query": q, "cohort": {"level": level, "label": label},
                "timeline": timeline, "judge": self.judge_card(file["judge"], q["case_group"], cohort)}

    def sample_cnr(self, pending: bool | None = None) -> str:
        """Random real CNR for demos: judge-linked, in a court the UI can select. Pools are cached."""
        if not hasattr(self, "_pools"):
            c = self.cases
            courts = {x for v in self.meta["courts"].values() for x in v}
            ok = c.judge.notna() & c.court.astype(str).isin(courts)
            self._pools = {
                None: c.loc[ok, "cnr"].to_numpy(),
                True: c.loc[ok & ~c.disposed, "cnr"].to_numpy(),
                False: c.loc[ok & c.disposed & c.outcome.isin(CLASSES), "cnr"].to_numpy(),
            }
        pool = self._pools[pending]
        if not len(pool):
            pool = self.cases.cnr.to_numpy()
        return str(pool[np.random.randint(len(pool))])

    # ------------------------------------------------------------------ public
    def predict(self, q: dict) -> dict:
        cohort, level, label = self.cohort(q)
        dur = self.kaplan_meier(cohort)
        odds = self.odds(q, cohort)
        judges, scope = self.judges(q, cohort, level)
        return {
            "cohort": {"level": level, "label": label, "n": int(len(cohort))},
            "duration": dur, "odds": odds, "drivers": self.drivers(q),
            "judges": judges, "judges_scope": scope,
            "similar": self.similar(q, cohort),
            "valuation": self.valuation(q, odds, dur),
        }
