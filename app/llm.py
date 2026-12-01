"""Claude-powered helpers: plain-English case description -> structured fields,
and a short underwriting memo. Everything degrades gracefully to rule-based
logic when no Claude credentials are configured, so the demo never breaks."""
from __future__ import annotations

import os
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

MODEL = "claude-opus-5-5"

try:
    import anthropic

    _client = anthropic.Anthropic() if (
        os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
    ) else None
except Exception:  # SDK missing or misconfigured
    anthropic = None
    _client = None


def llm_enabled() -> bool:
    return _client is not None


class ParsedCase(BaseModel):
    case_group: str = Field(description="One of the allowed case groups, copied exactly")
    state: Optional[str] = Field(None, description="One of the allowed states, copied exactly, or null")
    district: Optional[str] = Field(None, description="District name if mentioned, else null")
    side: Literal["complainant", "accused"] = Field(
        description="Which side the user is on / wants the odds for"
    )
    claim_amount_inr: Optional[float] = Field(None, description="Money at stake in rupees, else null")
    filing_year: Optional[int] = Field(None, description="Year the case was filed, else null")
    summary: str = Field(description="One-line neutral summary of the case")


def _system(groups: list[str], states: list[str]) -> str:
    return (
        "You convert a plain-English description of an Indian court case into structured fields "
        "for a litigation analytics engine.\n"
        f"Allowed case_group values: {groups}\n"
        f"Allowed state values: {states}\n"
        "Pick the closest case_group (e.g. a bounced cheque is the Negotiable Instruments Act s.138 group). "
        "Convert amounts like '10 lakh' to 1000000 and '2 crore' to 20000000. "
        "If the user is the one who filed the complaint or is owed money, side is 'complainant'."
    )


def parse_case(text: str, groups: list[str], states: list[str]) -> tuple[ParsedCase, str]:
    """Returns (parsed, engine) where engine is 'claude' or 'rules'."""
    if _client is not None:
        try:
            resp = _client.beta.messages.parse(
                model=MODEL,
                max_tokens=2000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={"effort": "low"},
                system=_system(groups, states),
                messages=[{"role": "user", "content": text}],
                output_format=ParsedCase,
            )
            if resp.stop_reason != "refusal" and resp.parsed_output is not None:
                p = resp.parsed_output
                if p.case_group not in groups:
                    p.case_group = _rule_group(text, groups) or groups[0]
                if p.state and p.state not in states:
                    p.state = _match(p.state, states)
                return p, "claude"
        except Exception as e:  # network / auth / rate limit: fall back to rules
            print(f"[llm] parse fell back to rules: {type(e).__name__}: {e}")
    return _rule_parse(text, groups, states), "rules"


# ---------------------------------------------------------------- rule fallback
_GROUP_HINTS = [
    (r"cheque|check bounce|138|negotiable", "Cheque bounce"),
    (r"dowry|498", "Dowry / cruelty"),
    (r"cheat|fraud|420", "Cheating / fraud"),
    (r"murder|302", "Murder"),
    (r"theft|stole|379", "Theft"),
    (r"hurt|assault|323|324", "Hurt / assault"),
    (r"accident|motor|vehicle|rash", "Road accident"),
    (r"ndps|drug|narcotic", "Narcotics"),
    (r"domestic violence|dv act", "Domestic violence"),
    (r"maintenance|125", "Maintenance"),
    (r"excise|liquor|alcohol", "Excise"),
    (r"gambl", "Gambling"),
]


def _match(name: str, options: list[str]) -> Optional[str]:
    n = name.lower().strip()
    for o in options:
        if o.lower() == n:
            return o
    for o in options:
        if n in o.lower() or o.lower() in n:
            return o
    return None


def _rule_group(text: str, groups: list[str]) -> Optional[str]:
    t = text.lower()
    for pat, label in _GROUP_HINTS:
        if re.search(pat, t):
            hit = next((g for g in groups if label.lower() in g.lower()), None)
            if hit:
                return hit
    return None


def _amount(text: str) -> Optional[float]:
    t = text.lower().replace(",", "")
    for m in re.finditer(r"(?:rs\.?\s*|₹\s*|inr\s*)?([\d]+(?:\.\d+)?)\s*(crores?|cr\b|lakhs?|lacs?|k\b|thousand)?", t):
        val, unit = float(m.group(1)), (m.group(2) or "")
        if 1900 <= val <= 2100 and not unit:  # looks like a year
            continue
        mult = 1e7 if unit.startswith("cr") else 1e5 if unit.startswith(("lakh", "lac")) else 1e3 if unit in ("k", "thousand") else 1
        if val * mult >= 1000:
            return val * mult
    return None


def _rule_parse(text: str, groups: list[str], states: list[str]) -> ParsedCase:
    t = text.lower()
    state = next((s for s in states if s.lower() in t), None)
    year = next((int(y) for y in re.findall(r"\b(20[0-2]\d)\b", t)), None)
    side = "accused" if re.search(r"\b(accused|defend|i am charged|against me)\b", t) else "complainant"
    return ParsedCase(
        case_group=_rule_group(text, groups) or groups[0],
        state=state,
        district=None,
        side=side,
        claim_amount_inr=_amount(text),
        filing_year=year,
        summary=text.strip()[:160],
    )


# ---------------------------------------------------------------- memo
def underwriting_memo(facts: dict) -> Optional[str]:
    if _client is None:
        return None
    try:
        resp = _client.beta.messages.create(
            model=MODEL,
            max_tokens=1500,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=(
                "You are a litigation-finance underwriter in India. Write a crisp 4-bullet "
                "investment memo (thesis, key risk, judge/court read, recommendation with price) "
                "using ONLY the numbers given. No disclaimers, under 90 words."
            ),
            messages=[{"role": "user", "content": str(facts)}],
        )
        if resp.stop_reason == "refusal":
            return None
        return "".join(b.text for b in resp.content if b.type == "text").strip() or None
    except Exception as e:
        print(f"[llm] memo skipped: {type(e).__name__}: {e}")
        return None
