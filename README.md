# ⚖️ NyayaQuant — price a court case like a stock

![NyayaQuant dashboard](docs/screenshot.png)

**Bloomberg Terminal for Indian litigation.** Describe a case in plain English and NyayaQuant returns:

| Output | How it's computed |
|---|---|
| ⏱️ **Time to resolution** (median, P(≤1y), P(≤3y), full curve) | Kaplan–Meier survival curve over comparable cases (pending cases are right-censored, not dropped) |
| 🎯 **Win / settle / lose odds** | LightGBM multiclass model on case type, state, district, court, judge, filing year, litigant gender flags, blended with the empirical cohort rate |
| 👨‍⚖️ **Judge & court profile** | Per-judge volume, median disposal time, win-rate vs cohort average (anonymised DDL judge IDs) |
| 📚 **Comparable cases** | Real decided cases with eCourts **CNR numbers** you can look up |
| 💰 **Claim valuation** | `fair = claim × (P(win)×recovery + P(settle)×settle-recovery) ÷ (1+r)^T − costs`; bid = fair − funder margin |
| 🔎 **Look up by CNR** | Type any 16-character eCourts CNR → case file (court, judge, status, result). Pending cases get *conditional* time-to-go ("given it has already lasted 3 years…"); decided cases show how fast they were vs peers. Unknown CNRs are decoded to their district/court from the number. Shareable as `/?cnr=…` |
| 🧠 **Plain-English intake + underwriting memo** | Claude (`claude-opus-5-5`) with structured outputs; rule-based fallback when no API key |

Cohorts widen automatically **court → district → state → India** until there are ≥250 comparable cases.

## Data

[Development Data Lab eCourts dataset](https://www.devdatalab.org/judicial-data): ~80M district-court cases filed 2010–2018, with acts/sections, dispositions, filing/decision dates and judge assignments.
**Licence: CC BY-NC-SA 4.0 — non-commercial.** Fine for the hackathon; the company would build its own eCourts/High Court pipeline or license from DDL.

The build samples up to 30k cases per (case type × filing year) across 18 case types (cheque bounce, 498A, fraud, maintenance, civil suits, MACT/motor vehicles, etc.).

## Run it

```bash
git clone https://github.com/Dig1nt1/nyayaquant.git
cd nyayaquant
python -m pip install -r requirements.txt
python run.py            # Windows: double-click run.bat   ·   Mac/Linux: ./run.sh also works
```

It loads the data (10–30 s), finds a free port, prints `✅ NyayaQuant is ready: http://localhost:8000` and opens your browser.
Optional: `export ANTHROPIC_API_KEY=...` (Windows: `set ANTHROPIC_API_KEY=...`) first for Claude intake + memos.

**Troubleshooting**
- Open `http://localhost:8000` (or the port it prints), **not** `0.0.0.0`.
- `pip` / `uvicorn` not found → use `python -m pip …` and `python run.py`.
- macOS LightGBM error → `brew install libomp` (the app still runs without it, using cohort statistics).

Rebuilding the data from scratch (optional, ~30 min): `python scripts/fetch_ddl.py && python scripts/build_dataset.py && python scripts/train.py`

## Layout

```
app/main.py        FastAPI: /api/meta, /api/parse, /api/predict, /api/memo, /api/cnr/{cnr}, /api/cnr-sample
app/engine.py      cohorts, Kaplan–Meier, odds, judges, comparables, valuation
app/llm.py         Claude structured-output intake + underwriting memo (with rule fallback)
app/static/        terminal-style dashboard (vanilla JS + Chart.js, works offline)
scripts/           data download, dataset build, model training
```

## Caveats (say these before a judge asks)
- Outcomes come from eCourts disposition labels mapped to win / settle / lose from the **complainant's** side; "disposed", "transferred" and similar labels are excluded from the odds.
- Judge links exist only for criminal cases in the source data.
- These are statistical estimates for portfolio pricing, not legal advice on any single case.
