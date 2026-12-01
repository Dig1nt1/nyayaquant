"""NyayaQuant API.  Run:  uvicorn app.main:app --reload  (from the repo root)"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .engine import Engine
from . import llm

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="NyayaQuant", version="0.1")
app.mount("/static", StaticFiles(directory=STATIC), name="static")
ENGINE = Engine.load()


class ParseIn(BaseModel):
    text: str


class PredictIn(BaseModel):
    case_group: str
    state: Optional[str] = None
    district: Optional[str] = None
    court: Optional[str] = None
    side: Literal["complainant", "accused"] = "complainant"
    claim: float = 0
    rate: float = 0.18


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/meta")
def meta():
    m = ENGINE.meta
    return {k: m[k] for k in ("case_groups", "states", "districts", "courts", "stats")} | {"llm": llm.llm_enabled()}


@app.post("/api/parse")
def parse(body: ParseIn):
    parsed, engine = llm.parse_case(body.text, ENGINE.meta["case_groups"], ENGINE.meta["states"])
    if parsed.state:
        options = ENGINE.meta["districts"].get(parsed.state, [])
        if parsed.district:
            parsed.district = next((d for d in options if d.lower() == parsed.district.lower()), None) or \
                next((d for d in options if parsed.district.lower() in d.lower()), None)
        if not parsed.district:  # look for any known district name in the text, longest first
            text = body.text.lower()
            words = set(re.findall(r"[a-z]+", text))
            parsed.district = next((d for d in sorted(options, key=len, reverse=True)
                                    if len(d) > 3 and d.lower() in text), None) or \
                next((d for d in sorted(options, key=len) if d.split()[0].lower() in words and len(d.split()[0]) > 3), None)
    return {"parsed": parsed.model_dump(), "engine": engine}


@app.post("/api/predict")
def predict(body: PredictIn):
    if body.case_group not in ENGINE.meta["case_groups"]:
        raise HTTPException(400, f"unknown case_group {body.case_group!r}")
    return ENGINE.predict(body.model_dump())


@app.get("/api/cnr/{cnr}")
def cnr_lookup(cnr: str):
    return ENGINE.lookup_cnr(cnr)


@app.get("/api/cnr-sample")
def cnr_sample(status: Optional[Literal["pending", "decided"]] = None):
    pending = None if status is None else status == "pending"
    return {"cnr": ENGINE.sample_cnr(pending)}


@app.post("/api/memo")
def memo(facts: dict):
    return {"memo": llm.underwriting_memo(facts)}
