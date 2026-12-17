"""Each decision next to the FIA's own Penalty Guidelines.

The FIA publishes Penalty Guidelines for each season (data/guidelines.json holds the
rows for the offences in the register, with the printed wording and page). They have
no regulatory value: the stewards decide every case on its facts. So this module never
says a decision was wrong. For each decision it shows the guideline row next to the
penalty given, and places the penalty in one of these:

  at the baseline                      the guideline's stated baseline, e.g. 10s
  within the guideline                 one of the listed options (no baseline stated)
  lighter than the baseline            listed, but below the baseline (e.g. 5s "in
                                       mitigating circumstances")
  heavier than the baseline            listed, above the baseline
  lighter than any listed option       below everything the guideline lists
  heavier than any listed option       above everything it lists
  no penalty given                     no penalty / no further action: usually the
                                       stewards found no one wholly to blame, so there
                                       is nothing to compare
  no matching guideline row            the article or session isn't covered

A departure from the baseline is marked "explained" when the Reason says why (the same
wording test as consistency.py). Guideline variants (for example a collision "with no
immediate and obvious sporting consequence") widen what is listed: a penalty counts as
listed if any variant of the row lists it, and the variant is named.
"""
from __future__ import annotations

import json
import os
import re

from .consistency import _EXPLAIN
from .decision import Decision, Penalty, severity

_NO_PENALTY = {"none", "nfa"}


def load(root="data") -> dict:
    path = os.path.join(root, "guidelines.json")
    if not os.path.exists(path):      # a data folder without guidelines: nothing to compare against
        return {"about": "", "seasons": {}, "rows": []}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def session_kind(session: str | None) -> str | None:
    s = (session or "").lower()
    if "practice" in s:
        return "practice"
    if "qualifying" in s or "shootout" in s:
        return "qualifying"
    if "race" in s or "sprint" in s:
        return "race"
    return None


def _season_value(v, season: int):
    """A field may be one value for every season, or {"2025": ..., "2026": ...}."""
    if isinstance(v, dict) and str(season) in v:
        return v[str(season)]
    return v


def _block(holder: dict, kind: str, season: int):
    b = holder.get(kind)
    if not b or (b.get("seasons") and season not in b["seasons"]):
        return None
    return b


def _sev(opt: dict) -> float:
    k = opt["kind"]
    if k == "grid_if_dnf" or k == "grid_any":
        return None   # compared by kind, not by size
    p = Penalty(k, seconds=opt.get("seconds"), places=opt.get("places"))
    d = Decision(penalties=[p])
    return severity(d) if k not in ("warning", "lap_time_deleted") else (0.25 if k == "warning" else 0.1)


def decision_severity(d: Decision) -> float:
    """Severity of what was given; a time penalty converted to grid places counts as the time penalty."""
    s = 0.0
    for p in d.penalties:
        if p.kind == "grid" and p.converted_from:
            m = re.match(r"(\d+)", p.converted_from)
            s += int(m.group(1)) if m else 0
        elif p.kind == "warning":
            s += 0.25
        elif p.kind == "lap_time_deleted":
            s += 0.1
        else:
            s += severity(Decision(penalties=[p]))
    return s


def _listed(d: Decision, options: list):
    """The option that lists this penalty, or None."""
    kinds = {p.kind for p in d.penalties if p.kind not in _NO_PENALTY} or {p.kind for p in d.penalties}
    for o in options:
        k = o["kind"]
        # In a race, grid places are what's given when the driver didn't finish (or a time penalty
        # was converted): the guideline lists "a grid place penalty if the driver failed to finish".
        if k == "grid_if_dnf" and kinds == {"grid"}:
            return o
        if k == "grid_any" and "grid" in kinds:
            return o
        if k == "none" and kinds <= _NO_PENALTY:
            return o
        if k in kinds:
            mine = decision_severity(d)
            want = _sev(o)
            if want is None or abs(mine - want) < 1e-9 or (o.get("or_more") and mine >= want):
                return o
    return None


def pick_row(rows: list, article: str, season: int, text: str):
    """The guideline row for this article and season. Where one article covers several offences
    (2(b) forcing off or impeding; 2(c) advantage, re-joining or track limits; 2(e) several),
    the row whose `match` words appear in the decision's own text is used."""
    cands = [r for r in rows if r["article"] == article and season in r["seasons"]]
    if not cands:
        return None, False
    if len(cands) == 1:
        return cands[0], True
    t = (text or "").lower()
    hits = [r for r in cands if r.get("match") and re.search(r["match"], t)]
    if hits:
        return hits[0], True
    return cands[0], False      # a guess: flagged as such


def compare(d: Decision, article: str | None, season: int, session: str | None, text: str, reason: str,
            data: dict) -> dict:
    kind = session_kind(session)
    out = {"row": None, "variant": None, "relation": "no matching guideline row", "explained": None,
           "printed": None, "points_printed": None, "page": None, "row_certain": True}
    if not article or kind is None:
        return out
    row, certain = pick_row(data["rows"], article, season, text)
    if not row:
        return out
    base = _block(row, kind, season)
    variants = [(v, _block(v, kind, season)) for v in row.get("variants", [])]
    variants = [(v, b) for v, b in variants if b]
    if not base and not variants:
        return out
    out.update({"row": row["id"], "offence": row["offence"], "page": row["page"], "row_certain": certain,
                "printed": _season_value(base["printed"], season) if base else None})
    if base and "points" in base:
        out["points_printed"] = _season_value(base["points"], season)

    given = [p.kind for p in d.penalties]
    if given and set(given) <= _NO_PENALTY and not d.points:
        out["relation"] = "no penalty given"
        return out

    base_opts = _season_value(base["options"], season) if base else []
    listed_by, via = None, None
    if base_opts and (via := _listed(d, base_opts)):
        listed_by = "baseline row"
    else:
        for v, b in variants:
            if via := _listed(d, _season_value(b["options"], season)):
                listed_by = v["id"]
                out["variant"] = v["id"]
                out["variant_printed"] = _season_value(b["printed"], season)
                break

    mine = decision_severity(d)
    all_opts = list(base_opts) + [o for _, b in variants for o in _season_value(b["options"], season)]
    sizes = [_sev(o) for o in all_opts if _sev(o) is not None]
    baseline = base.get("baseline") if base else None
    converted = any(p.kind == "grid" and p.converted_from for p in d.penalties)
    if listed_by and via["kind"] == "grid_if_dnf" and not converted:
        out["relation"] = "within the guideline"
        out["note"] = "grid places, as the guideline lists when the driver did not finish the race"
    elif listed_by:
        if baseline and listed_by == "baseline row":
            b = _sev(baseline)
            out["relation"] = ("at the baseline" if abs(mine - b) < 1e-9 else
                               "lighter than the baseline" if mine < b else "heavier than the baseline")
        elif baseline:
            out["relation"] = "lighter than the baseline" if mine < _sev(baseline) else "heavier than the baseline"
        else:
            out["relation"] = "within the guideline"
    elif sizes and mine < min(sizes):
        out["relation"] = "lighter than any listed option"
    elif sizes and mine > max(sizes) and not any(o.get("or_more") for o in all_opts):
        out["relation"] = "heavier than any listed option"
    else:
        out["relation"] = "not one of the listed options"
    if out["relation"] not in ("at the baseline", "within the guideline"):
        out["explained"] = bool(_EXPLAIN.search(reason or ""))
    return out


def summary(rows: list) -> dict:
    """Counts per season and relation, over decisions that had a matching row."""
    by = {}
    for r in rows:
        g = r["guideline"]
        if g["relation"] == "no matching guideline row":
            continue
        s = by.setdefault(str(r["season"]), {})
        s[g["relation"]] = s.get(g["relation"], 0) + 1
    return by
