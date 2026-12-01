"""Build artifacts/cases.parquet from the Development Data Lab eCourts dataset.

Inputs (in data/raw/, produced by scripts/fetch_ddl.py):
  acts_sections.csv, judges_clean.csv, keys/*.csv, cases_cases.tar.gz (cases_2010..2018.csv)

Output schema (artifacts/cases.parquet), one row per case:
  cnr, case_group, state, district, court, judge, judge_position, filing_year,
  filing, decision, disposed (bool), days, outcome (win/settle/lose/other/pending),
  disposition, female_petitioner, female_defendant

Data licence: CC BY-NC-SA 4.0, Development Data Lab. Non-commercial use only.
"""
from __future__ import annotations

import re
import sys
import tarfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.compute  # noqa: F401  (enables pa.compute)

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
ART = ROOT / "artifacts"
ART.mkdir(exist_ok=True)
CAP_PER_GROUP_YEAR = int(sys.argv[1]) if len(sys.argv) > 1 else 36_000
SEED = 7
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.0f}s]", *a, flush=True)


# ----------------------------------------------------------------------------- taxonomy
# (label, act regex, section numbers or None, section letter or None). Order = priority.
GROUPS = [
    ("Cheque bounce (NI Act s.138)", r"negotiable", None, None),
    ("Domestic violence (PWDV Act)", r"domestic\s*violence", None, None),
    ("Divorce & matrimonial (Hindu Marriage Act)", r"hindu\s*marriage", None, None),
    ("Narcotics (NDPS Act)", r"narcotic|n\.?d\.?p\.?s", None, None),
    ("Dowry / cruelty (IPC 498A)", "IPC", {498}, None),
    ("Murder (IPC 302)", "IPC", {302}, None),
    ("Cheating / fraud (IPC 420)", "IPC", {420}, None),
    ("Rash driving / road accident (IPC 279, 304A)", "IPC", {279, 337, 338}, None),
    ("Theft (IPC 379-380)", "IPC", {379, 380}, None),
    ("Hurt / assault (IPC 323-325)", "IPC", {323, 324, 325}, None),
    ("Maintenance (CrPC s.125)", "CRPC", {125}, None),
    ("Property & contract suits (Specific Relief Act)", r"specific\s*relief", None, None),
    ("Land acquisition compensation", r"land\s*acquisition", None, None),
    ("Motor Vehicles Act cases", r"motor\s*vehicle", None, None),
    ("Electricity Act cases", r"electricity", None, None),
    ("Arms Act", r"\barms\s*act", None, None),
    ("Excise & prohibition", r"excise|prohibition|abkari", None, None),
    ("Civil suits (CPC)", r"civil\s*procedure", None, None),
]
IPC_RE = r"penal\s*code|\bi\.?\s*p\.?\s*c\b"
CRPC_RE = r"criminal\s*procedure|\bcr\.?\s*p\.?\s*c\b"

# disposition string -> outcome, from the complainant / petitioner's point of view
WIN = {"convicted", "fine", "plead guilty", "confession", "plea bargaining", "allowed", "award",
       "partly decreed", "contest-allowed", "ex-parte", "appeal accepted", "probation", "prison"}
SETTLE = {"compromise", "settled", "compounded", "referred to lok adalat", "disposal in lok adalat", "withdrawn"}
LOSE = {"dismissed", "acquitted", "reject", "258 crpc", "abated", "untrace", "quash", "not press"}
NOT_RESOLVED = {"transferred", "committed", "converted", "remanded", "stayed", "sine die", "p.o. consign", "absconded"}


def ffloat_flag(s: pd.Series) -> pd.Series:
    v = pd.to_numeric(s.astype("string").str.extract(r"^\s*(-?\d+)")[0], errors="coerce")
    return v.where(v >= 0)


# ----------------------------------------------------------------------------- step 1: case -> group
def assign_groups() -> pd.DataFrame:
    acts = pd.read_csv(RAW / "keys/act_key.csv", keep_default_na=False, dtype={"act": "string"})
    acts = acts[acts.act != ""]
    acts["act"] = acts.act.astype(float).astype(int)
    secs = pd.read_csv(RAW / "keys/section_key.csv", keep_default_na=False, dtype={"section": "string"})
    secs = secs[secs.section != ""]
    secs["section"] = secs.section.astype(float).astype(int)
    m = secs.section_s.str.extract(r"^\s*(\d{1,3})\s*-?\s*\(?\s*([A-Za-z])?")
    secs["num"] = pd.to_numeric(m[0], errors="coerce")
    secs["letter"] = m[1].str.upper()

    ipc_codes = set(acts.loc[acts.act_s.str.contains(IPC_RE, case=False, regex=True) &
                             ~acts.act_s.str.contains("ranbir", case=False), "act"])
    crpc_codes = set(acts.loc[acts.act_s.str.contains(CRPC_RE, case=False, regex=True), "act"])

    act_to_prio: dict[int, int] = {}
    sec_rules: list[tuple[int, set[int], set[int], str | None]] = []  # (prio, act codes, section codes)
    for prio, (label, pat, nums, letter) in enumerate(GROUPS):
        if pat in ("IPC", "CRPC"):
            codes = ipc_codes if pat == "IPC" else crpc_codes
            s = secs[secs.num.isin(nums)]
            if 498 in nums:  # 498A specifically
                s = s[(s.letter == "A") | s.letter.isna()]
            if 304 in nums:
                s = s[s.letter == "A"]
            sec_rules.append((prio, codes, set(s.section)))
        else:
            for c in acts.loc[acts.act_s.str.contains(pat, case=False, regex=True), "act"]:
                act_to_prio.setdefault(int(c), prio)
    log(f"act codes mapped: {len(act_to_prio)}; IPC codes {len(ipc_codes)}; CrPC codes {len(crpc_codes)}")

    act_lut = pd.Series(act_to_prio, dtype="float64")
    parts = []
    reader = pd.read_csv(RAW / "acts_sections.csv", usecols=["ddl_case_id", "act", "section"],
                         dtype={"ddl_case_id": "string", "act": "float64", "section": "float64"},
                         chunksize=5_000_000)
    for i, ch in enumerate(reader):
        prio = ch.act.map(act_lut)
        for p, codes, sc in sec_rules:
            hit = ch.act.isin(codes) & ch.section.isin(sc)
            prio = prio.where(~hit | (prio <= p), p)
        ch = ch.assign(prio=prio)[prio.notna()][["ddl_case_id", "prio"]]
        parts.append(ch)
        log(f"acts chunk {i}: kept {len(ch):,}")
    g = pd.concat(parts, ignore_index=True)
    g = g.groupby("ddl_case_id", sort=False)["prio"].min().reset_index()
    g["year"] = g.ddl_case_id.str[-4:].astype(int)
    # cap per (group, filing year) so every group is represented without exploding memory
    g = (g.sample(frac=1.0, random_state=SEED)
           .groupby(["prio", "year"], group_keys=False).head(CAP_PER_GROUP_YEAR))
    g["case_group"] = g.prio.astype(int).map(lambda p: GROUPS[p][0])
    log(f"cases selected: {len(g):,}")
    return g[["ddl_case_id", "case_group"]]


# ----------------------------------------------------------------------------- step 2: case rows
CASE_COLS = ["ddl_case_id", "year", "state_code", "dist_code", "court_no", "cino", "judge_position",
             "female_defendant", "female_petitioner", "type_name", "disp_name", "date_of_filing", "date_of_decision"]
# side proceedings that are not the main case: bail, misc. applications, execution, transfer, appeals/revisions
SIDE_PROCEEDING = (r"bail|\bb\.?a\b|anticipat|misc|\bm\.?a\b|m\.a\.|crma|cri\.?\s*m\.?a|\bmjc|final report|"
                   r"\be\.?p\b|\bex\b|\bexe|execution|\btrf\b|transfer|revision|appeal|\bcra\b|\bcha\b|\bcrl\.?\s*rev")


def load_cases(sel: pd.DataFrame) -> pd.DataFrame:
    want = pa.array(sel.ddl_case_id.astype(str).to_numpy())
    out = []
    col_types = {c: pa.string() for c in CASE_COLS}
    with tarfile.open(RAW / "cases_cases.tar.gz", "r|gz") as tar:
        for member in tar:
            if not member.name.endswith(".csv"):
                continue
            f = tar.extractfile(member)
            rd = pacsv.open_csv(f, read_options=pacsv.ReadOptions(block_size=64 << 20),
                                convert_options=pacsv.ConvertOptions(include_columns=CASE_COLS, column_types=col_types))
            n = 0
            for batch in rd:
                mask = pa.compute.is_in(batch.column("ddl_case_id"), value_set=want)
                t = batch.filter(mask)
                if t.num_rows:
                    out.append(t.to_pandas())
                    n += t.num_rows
            log(f"{member.name}: {n:,} matched")
    df = pd.concat(out, ignore_index=True)
    return df.merge(sel, on="ddl_case_id", how="inner")


# ----------------------------------------------------------------------------- step 3: enrich
def enrich(df: pd.DataFrame) -> pd.DataFrame:
    k = RAW / "keys"
    st = pd.read_csv(k / "cases_state_key.csv", dtype=str).sort_values("year").drop_duplicates("state_code", keep="last")
    di = pd.read_csv(k / "cases_district_key.csv", dtype=str).sort_values("year").drop_duplicates(["state_code", "dist_code"], keep="last")
    co = pd.read_csv(k / "cases_court_key.csv", dtype=str).sort_values("year").drop_duplicates(["state_code", "dist_code", "court_no"], keep="last")
    dp = pd.read_csv(k / "disp_name_key.csv", dtype=str)
    tp = pd.read_csv(k / "type_name_key.csv", dtype=str, keep_default_na=False)
    df = df.merge(tp[["year", "type_name", "type_name_s"]], on=["year", "type_name"], how="left")
    side = df.type_name_s.fillna("").str.lower().str.contains(SIDE_PROCEEDING, regex=True)
    log(f"dropping side proceedings (bail/misc/execution/appeal): {side.sum():,} of {len(df):,}")
    df = df[~side]
    df = df.merge(st[["state_code", "state_name"]], on="state_code", how="left")
    df = df.merge(di[["state_code", "dist_code", "district_name"]], on=["state_code", "dist_code"], how="left")
    df = df.merge(co[["state_code", "dist_code", "court_no", "court_name"]], on=["state_code", "dist_code", "court_no"], how="left")
    df = df.merge(dp[["year", "disp_name", "disp_name_s"]], on=["year", "disp_name"], how="left")

    # judges (criminal cases only in the source data)
    ids = pa.array(df.ddl_case_id.astype(str).to_numpy())
    rd = pacsv.open_csv(k / "judge_case_merge_key.csv",
                        convert_options=pacsv.ConvertOptions(column_types={"ddl_case_id": pa.string()}))
    jparts = []
    for batch in rd:
        t = batch.filter(pa.compute.is_in(batch.column("ddl_case_id"), value_set=ids))
        if t.num_rows:
            jparts.append(t.to_pandas())
    jk = pd.concat(jparts, ignore_index=True) if jparts else pd.DataFrame(columns=["ddl_case_id"])
    df = df.merge(jk, on="ddl_case_id", how="left")
    jid = df.get("ddl_decision_judge_id").fillna(df.get("ddl_filing_judge_id")) if "ddl_decision_judge_id" in df else pd.Series(np.nan, index=df.index)
    jc = pd.read_csv(RAW / "judges_clean.csv", dtype=str)[["ddl_judge_id", "judge_position"]].rename(columns={"judge_position": "jpos"})
    jc["ddl_judge_id"] = pd.to_numeric(jc.ddl_judge_id, errors="coerce")
    df["judge_id"] = pd.to_numeric(jid, errors="coerce")
    df = df.merge(jc, left_on="judge_id", right_on="ddl_judge_id", how="left")
    log(f"judge-linked cases: {df.judge_id.notna().sum():,}")

    # dates & outcomes
    filing = pd.to_datetime(df.date_of_filing, errors="coerce")
    decision = pd.to_datetime(df.date_of_decision, errors="coerce")
    disp = df.disp_name_s.fillna("").str.strip().str.lower()
    bad = decision.notna() & ((decision < filing) | (decision > pd.Timestamp("2021-06-30")))
    decision = decision.mask(bad)
    cutoff = decision.quantile(0.9995)
    log(f"censor date (data cut-off): {cutoff.date()}")

    outcome = np.select([disp.isin(WIN), disp.isin(SETTLE), disp.isin(LOSE)], ["win", "settle", "lose"], "other")
    resolved = decision.notna() & ~disp.isin(NOT_RESOLVED)
    outcome = np.where(resolved, outcome, "pending")
    end = decision.where(resolved, cutoff)
    days = (end - filing).dt.days

    out = pd.DataFrame({
        "cnr": df.cino, "case_group": df.case_group,
        "state": df.state_name, "district": df.district_name, "court": df.court_name.str.strip().str.title(),
        "judge": np.where(df.judge_id.notna(), "J-" + df.judge_id.astype("Int64").astype(str), None),
        "judge_position": df.jpos.fillna(df.judge_position).str.title(),
        "filing_year": filing.dt.year, "filing": filing, "decision": decision.where(resolved),
        "disposed": resolved, "days": days, "outcome": outcome,
        "disposition": df.disp_name_s.fillna("").str.strip(), "case_type": df.type_name_s.fillna("").str.strip().str.upper(),
        "female_petitioner": ffloat_flag(df.female_petitioner), "female_defendant": ffloat_flag(df.female_defendant),
    })
    out = out[out.filing.notna() & (out.days >= 0) & out.state.notna() & out.district.notna() & out.court.notna()]
    return out.reset_index(drop=True)


if __name__ == "__main__":
    sel = assign_groups()
    sel.to_parquet(ART / "_selected_ids.parquet")
    cases = load_cases(sel)
    log(f"case rows loaded: {len(cases):,}")
    out = enrich(cases)
    out.to_parquet(ART / "cases.parquet", index=False)
    log(f"wrote artifacts/cases.parquet: {len(out):,} rows")
    print(out.groupby("case_group").agg(n=("cnr", "size"), disposed=("disposed", "mean"),
                                        win=("outcome", lambda s: (s == "win").mean())).to_string())
