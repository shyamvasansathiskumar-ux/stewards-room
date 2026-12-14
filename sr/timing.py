"""How long from a summons to the decision? (README "Next", item 4.)

Measured from the FIA's own "Published on" times in the season index: the time the
summons document went up, and the time the matching decision went up. That is when
each was published, not when the hearing started or ended, and the page says so.

A summons is matched to the first decision or infringement document at the same
event that names the same car and was published at or after it. Anything matched
more than 48 hours later is not counted: at that distance it is more likely a
different incident than a slow hearing.
"""
from __future__ import annotations

import glob
import json
import os
import re
from datetime import datetime
from statistics import median

from .titles import parse_title

MAX_GAP_MIN = 48 * 60
_PUB = re.compile(r"^(\d{2})\.(\d{2})\.(\d{2}) (\d{2}):(\d{2})$")


def published_at(p: str) -> datetime | None:
    """'07.12.25 16:48' -> datetime(2025, 12, 7, 16, 48); anything else -> None."""
    m = _PUB.match((p or "").strip())
    if not m:
        return None
    d, mo, y, h, mi = (int(x) for x in m.groups())
    return datetime(2000 + y, mo, d, h, mi)


def pairs(docs: list[dict]) -> list[dict]:
    """Summons-to-decision pairs from one season's index records."""
    by_event: dict[str, list] = {}
    for d in docs:
        t = parse_title(d.get("title", ""))
        at = published_at(d.get("published", ""))
        if at is None or not t.cars:
            continue
        by_event.setdefault(d.get("event", ""), []).append((at, t, d))
    out = []
    for event, items in by_event.items():
        items.sort(key=lambda x: x[0])
        used = set()
        for at, t, d in items:
            if t.kind != "summons":
                continue
            car = t.cars[0]
            for j, (at2, t2, d2) in enumerate(items):
                if j in used or t2.kind not in ("decision", "infringement", "offence") or at2 < at:
                    continue
                if car not in t2.cars:
                    continue
                gap = int((at2 - at).total_seconds() // 60)
                if gap > MAX_GAP_MIN:
                    break
                used.add(j)
                out.append({"event": event, "car": car, "minutes": gap,
                            "summons": d.get("title", ""), "summons_url": d.get("url", ""),
                            "decision": d2.get("title", ""), "decision_url": d2.get("url", "")})
                break
    return out


def summary(docs: list[dict]) -> dict:
    ps = pairs(docs)
    mins = sorted(p["minutes"] for p in ps)
    summons = sum(1 for d in docs if parse_title(d.get("title", "")).kind == "summons")
    if not mins:
        return {"summons": summons, "matched": 0}
    p90 = mins[min(len(mins) - 1, int(round(0.9 * (len(mins) - 1))))]
    return {"summons": summons, "matched": len(ps), "median_min": median(mins), "p90_min": p90,
            "longest": sorted(ps, key=lambda p: -p["minutes"])[:3]}


def from_index_files(root: str = "data") -> dict:
    """Per-season summaries from data/index-<season>.jsonl, written by `python3 -m sr.fetch`."""
    out = {}
    for path in sorted(glob.glob(os.path.join(root, "index-*.jsonl"))):
        m = re.search(r"index-(\d{4})\.jsonl$", path)
        if not m:
            continue
        with open(path, encoding="utf-8") as f:
            docs = [json.loads(line) for line in f if line.strip()]
        out[m.group(1)] = summary(docs)
    return out
