# Stewards' Room

[![tests](https://github.com/shyamvasansathiskumar-ux/stewards-room/actions/workflows/tests.yml/badge.svg)](https://github.com/shyamvasansathiskumar-ux/stewards-room/actions/workflows/tests.yml)

**Same offence, same penalty?** An open register of Formula 1 stewards' decisions. It reads the FIA's decision documents, quotes every field back to the PDF it came from, runs each driver's penalty-points clock, and lines up decisions made under the same rule so anyone can compare them.

It never says a decision was wrong. It shows decisions side by side, measures what can be counted, and says plainly what it can't tell.

**Site:** https://shyamvasansathiskumar-ux.github.io/stewards-room/

On the site you can:
- **Run the ban clock** for any driver in the register: drag through the dates, see which points are live and when they fall away, and add what-if points to see how close a ban is. Points the FIA counted but the register can't see yet are shown separately, never filled in.
- **Make the call** on 13 real incidents, worded exactly as the stewards printed them, then see their decision, their reason and the usual outcome under the same rule.
- **Search and open the register**: filter by season and kind, search any wording, and open a row to read every field as printed, with a link to the FIA PDF.
- **Find the precedents.** Describe an incident in a few words ("moved under braking and made contact"), or open any decision in the register: the site lists the closest decisions it holds, says why each is close (same rule, same kind of session, the same season's guidelines, shared words in the Fact and Reason, never car or turn numbers), and what the stewards gave. Under the same rule it counts the outcomes and says when the sample is small. It never predicts a penalty.
- **See each decision against the FIA's own Penalty Guidelines** for its season (2025: 14 May 2025 version; 2026: v01, 6 Mar 2026): at the baseline, lighter or heavier than it, within or outside what the guideline lists, or no penalty given. The guideline's wording and page sit next to the decision. The guidelines have no regulatory value, so a difference is a question, not an error.

## What it found first (14 hand-checked decisions, hand-picked, small sample)

- **Against the guidelines:** of the 10 decisions with a penalty and a matching guideline row, 9 were at the baseline or within what the guideline lists, and 1 (Hamilton, Belgium 2026) was lighter than the baseline with the Reason saying why. None was outside the guideline.

- **The 2026 points change shows up, so far.** Penalised collisions under Appendix L, Chapter IV, Article 2 d): 4 of 4 carried penalty points in 2025, 0 of 4 in 2026, matching the 2026 guidelines that keep points for dangerous, reckless or apparently deliberate driving. These 8 were picked by hand, so treat this as a pattern to test on the full fetch, not a result.
- **Departures get explained, sometimes.** 2026 Belgium: Hamilton got 5 s "rather than the standard 10-second Time Penalty", and the Reason says why. Two 2026 Singapore Sprint collisions were found to be breaches and given no penalty.
- **The FIA's arithmetic checks out where the history is complete.** Antonelli's printed totals (2, then 4) match the register. Verstappen's "total of 11" after Spain 2025 can't be checked yet: the register holds 3 of those points.
- **The clock must follow the driver, not the number.** Verstappen is Car 1 in 2025 documents and Car 3 in 2026.

## How it works

| Piece | What it does |
|---|---|
| `sr/decision.py` | Reads the FIA's labelled table (No / Driver, Competitor, Time, Session, Fact, Infringement, Decision, Reason), taking labels only at the table's left edge and in order. Every field keeps its exact character span in the source text, which is saved. A missing field stays missing; unfamiliar wording is flagged, never guessed. |
| `sr/titles.py` | Reads document titles (summons, decision, infringement, Right of Review; cars; "Corrected"). Titles route documents; only the PDF decides. A review is never read as a new decision on the incident. |
| `sr/review.py` | Right of Review (ISC Article 14): links each review document to the decision it is about (the document number the review names, or the only earlier decision for that car at that event; otherwise it lists candidates instead of guessing), measures the hours from the decision, and reads the outcome from the review's own text: no new element, new element and the decision changed, new element and it stands, or can't tell. The rule (96 hours from the end of the competition, at most 24 more; 14 days before 2024; a deposit) is shown with its sources. "No new element" says nothing about whether the original decision was right. |
| `sr/guidelines.py` | Places each decision against `data/guidelines.json`: the Penalty Guidelines rows for the register's offences, with the printed wording, the page, the baseline and the listed options per session. One article can cover several offences (2 b) forcing off or impeding; 2 c) advantage, re-joining or track limits; 2 e) several), so the row is picked by the decision's own wording, and a guess is labelled as one. "No penalty" is not compared: it usually means no one was found wholly to blame. |
| `sr/points.py` | The penalty-points clock: points count for 12 months, 12 means a one-race ban. Checks each printed "(total of N …)" against the register's own history. |
| `sr/register.py` | Append-only, hash-chained, file-locked record of every PDF fetched. A replaced document is recorded with both hashes (on republish, or every time with `--refresh`); an edited line is found by `verify()`; the head hash goes into the published report so a cut-off end can be spotted. |
| `sr/consistency.py` | Outcomes per article per season, the usual outcome, and every departure, marked explained / not explained / can't tell. |
| `sr/fetch.py` | Lists and downloads documents from https://www.fia.com only (redirects included), one request every 1.5 s, cached by URL hash. One bad document is skipped, not fatal. |
| `docs/precedent.js` | The precedent finder: TF-IDF over the Fact and Reason (car and turn numbers removed, the stewards' synonyms folded together: collided / contact / collision), plus the rule, the kind of session and the season. Lists reasons, never a prediction. |
| `docs/interact.js` | The interactive parts of the site: the clock simulator, the incident game and the searchable register. Reads only `report.json`; all text is set as text, and links must point at fia.com. |
| `sr/timing.py` | From summons to decision: pairs each summons with the first decision for the same car at the same event, by the FIA's "Published on" times (publication, not hearing times). Gaps over 48 hours aren't counted. |
| `sr/build.py` | Builds `docs/report.json`. Merges re-issued copies of one decision (same event and document number), dates each decision from the document itself, and scores the parser's structured fields on the hand-checked set. |

## Run it

```bash
bash scripts/test.sh             # 71 tests; the PDF test needs pdftotext (brew install poppler)
bash scripts/update.sh           # fetch 2025 and 2026 from fia.com, read decisions, rebuild, test (20-30 min the first time)
python3 -m http.server -d docs   # view the site at http://localhost:8000
```

Python 3.10+, standard library only.

## Limits

- 14 hand-checked decisions so far; every group is a small sample. The data was listed on 21 Oct 2026 (2026 to the Singapore GP) and the site says so until the next fetch.
- Only short Reason excerpts are stored, so many differences are "can't tell".
- Time, grid places and points aren't one currency. Outcomes are shown as printed.
- An LLM is not used. If one is added for odd layouts, it must quote its source span, and it is scored against the hand-checked set before it's trusted.

## Next

1. The full 2025 and 2026 fetch (about 450 decision PDFs). This now runs on GitHub every Monday (`.github/workflows/update.yml`), or on demand from the Actions tab; `bash scripts/update.sh` does the same on your own computer. The site then recounts the seasons, says when they were listed, and shows summons-to-decision times on its own.
2. Hand-check 50 decisions as the full gold set.
3. Track each driver's complete 12-month history, so every printed total can be reconciled.

Data: FIA decision documents (fia.com). Not affiliated with or endorsed by the FIA, Formula 1 or any team. Formula 1 and F1 are trademarks of Formula One Licensing B.V. Non-commercial.

Shyam Kumar, CSE, Rajalakshmi Engineering College, 2026. MIT licence.
