"""Right of Review: a petition to the stewards to look again at their own decision.

FIA International Sporting Code, Article 14 (as amended for 2024 and kept in the 2026 Code): a party may petition
the stewards who decided to review the decision when "a significant and relevant new element" is discovered that was
unavailable to them at the time. The petition must be brought within 96 hours of the end of the competition (the
stewards may extend that by no more than 24 hours), must say in writing what the new element is, and comes with a
deposit that is returned only if the review is upheld. Before 2024 the window was 14 days.

The stewards first decide whether there IS such a new element. Only if there is do they look at the case again, and
then they may keep, change or withdraw the original decision. A review that finds no new element says nothing about
whether the original decision was right.

This module finds review documents in the FIA's index, links each to the decision it is about, and, when the
review decision's text has been fetched, says which of those outcomes it reached. It never infers an outcome from
the title, and a link it can't make from the documents themselves is listed as candidates, not guessed.
"""
from __future__ import annotations

import re

from .timing import published_at
from .titles import parse_title

RULE = {
    "article": "FIA International Sporting Code, Article 14 (Right of Review)",
    "window": "96 hours from the end of the competition; the stewards may extend it by no more than 24 hours (14 days before 2024)",
    "test": "a significant and relevant new element, unavailable to the party at the time of the decision",
    "deposit": "a deposit, returned only if the review is upheld",
    "sources": [
        {"title": "FIA International Sporting Code 2026 (application from 26 June 2026), Article 14",
         "url": "https://www.fia.com/system/files/documents/2026_international_sporting_code_fr-en_clean_version_25.06.2026.pdf"},
        {"title": "Motorsport.com, 'FIA confirms tighter rules on F1 right of review requests' (21 Dec 2023), quoting the amended Code",
         "url": "https://www.motorsport.com/f1/news/fia-confirms-tighter-rules-on-f1-right-of-review-requests/10559293/"},
    ],
}

OUTCOMES = ("no new element", "new element, decision changed", "new element, decision stands", "can't tell")

_DOCREF = re.compile(r"\b(?:document|doc\.?)\s*(?:no\.?\s*)?(\d{1,3})\b", re.I)


def outcome(text: str | None) -> str:
    """Read a review decision's own words. Anything unclear is "can't tell"."""
    t = re.sub(r"\s+", " ", (text or "")).lower()
    if not t:
        return "can't tell"
    no_new = re.search(r"\b(?:no|not a|there is no|does not constitute a|not constitute a|did not find a|"
                       r"do not consider (?:that )?there is a|not satisfied that there is a)\s+(?:\w+\s+){0,3}"
                       r"significant and relevant new element", t)
    if no_new or re.search(r"petition (?:for (?:a )?review )?is (?:hereby )?(?:dismissed|rejected|refused)", t):
        return "no new element"
    found = re.search(r"(?:there is|constitutes?|determine[sd]? that .{0,40}is|exists?) (?:\w+\s+){0,2}significant and relevant new element", t)
    if found:
        if re.search(r"\b(?:withdrawn|rescinded|annulled|cancelled|reversed|amended|replaced|reduced|reinstated|set aside)\b", t):
            return "new element, decision changed"
        if re.search(r"\b(?:stands|remains? (?:in force|unchanged)|is confirmed|upheld the original|maintain(?:s|ed)? the (?:original )?decision)\b", t):
            return "new element, decision stands"
    return "can't tell"


def link(docs: list[dict], texts: dict[str, str] | None = None) -> list[dict]:
    """One line per review document in a season's index, linked to the decision it is about.

    The link is, in order of trust: a document number the review's own text names ("Document 56") that is a decision
    for the same car at the same event; otherwise the only decision or infringement for that car at that event
    published before the review. Two or more such decisions and no number in the text: candidates, no link.
    """
    texts = texts or {}
    by_event: dict[str, list] = {}
    for d in docs:
        by_event.setdefault(d.get("event", ""), []).append((parse_title(d.get("title", "")), d))
    out = []
    for event, items in by_event.items():
        for t, d in items:
            if t.kind != "review":
                continue
            at = published_at(d.get("published", ""))
            text = texts.get(d.get("url", ""), "")
            earlier = [(t2, d2) for t2, d2 in items
                       if t2.kind in ("decision", "infringement", "offence") and (set(t2.cars) & set(t.cars) or not t.cars)
                       and (at is None or (published_at(d2.get("published", "")) or at) <= at)]
            named = {int(n) for n in _DOCREF.findall(text)}
            by_doc = [x for x in earlier if x[0].doc in named]
            if len(by_doc) == 1:
                original, how = by_doc[0], "the review names the document"
            elif len(earlier) == 1 and t.cars:
                original, how = earlier[0], "the only earlier decision for this car at this event"
            else:
                original, how = None, None
            gap_h = None
            if original and at and published_at(original[1].get("published", "")):
                gap_h = round((at - published_at(original[1]["published"])).total_seconds() / 3600, 1)
            out.append({
                "event": event, "cars": t.cars, "stage": t.session, "title": d.get("title", ""), "url": d.get("url", ""),
                "published": d.get("published", ""),
                "original": None if original is None else {"title": original[1].get("title", ""), "url": original[1].get("url", ""),
                                                           "doc": original[0].doc, "how": how},
                "candidates": [] if original else [{"title": d2.get("title", ""), "url": d2.get("url", "")} for _, d2 in earlier],
                "hours_after_original": gap_h,
                "outcome": outcome(text) if t.session == "decision" else None,
            })
    return out


def summary(items: list[dict]) -> dict:
    decided = [i for i in items if i["outcome"] is not None]
    return {
        "documents": len(items),
        "linked": sum(1 for i in items if i["original"]),
        "decided": len(decided),
        "outcomes": {o: sum(1 for i in decided if i["outcome"] == o) for o in OUTCOMES},
    }
