import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from datetime import date

from sr.build import as_table, build, check
from sr.consistency import outcome, points_rate, spread
from sr.decision import parse, severity
from sr.points import Award, Clock, plus_months
from sr.register import Register
from sr.titles import family, parse_title

ROOT = os.path.join(os.path.dirname(__file__), "..")
GOLD = json.load(open(os.path.join(ROOT, "data", "gold.json"), encoding="utf-8"))["decisions"]

# A real decision as `pdftotext -layout` lays it out: header block, the table
# with wrapped lines, then the footer. Field values from 2025 Spanish GP Doc 40.
LAYOUT = """
  From           The Stewards                                     2025 SPANISH GRAND PRIX
  To             The Team Manager, Oracle Red Bull Racing
  Document       40
  Date           01 June 2025
  Time           18:03

  The Stewards, having received a report from the Race Director, heard from the driver and
  team representative, determine the following:

  No / Driver    1 - Max Verstappen
  Competitor     Oracle Red Bull Racing
  Time           16:33
  Session        Race
  Fact           Car 1 collided with Car 63 at turn 5.
  Infringement   Breach of Appendix L, Chapter IV, Article 2 d) of the FIA International
                 Sporting Code.
  Decision       10 second time penalty.
                 3 penalty points (total of 11 for the 12 month period).
  Reason         The Stewards reviewed positioning/marshalling system data, video, timing,
                 telemetry, and in-car video evidence.

  Competitors are reminded of the right to appeal certain decisions of the Stewards.
"""


class Parser(unittest.TestCase):
    def test_real_layout_with_wrapped_lines(self):
        d = parse(LAYOUT)
        self.assertEqual(d.car, 1)
        self.assertEqual(d.driver, "Max Verstappen")
        self.assertEqual(d.quote("time"), "16:33", "the header's Time is not the incident time")
        self.assertEqual(d.article, "L-IV-2d")
        self.assertEqual((d.points, d.stated_total), (3, 11))
        self.assertEqual([(p.kind, p.seconds) for p in d.penalties], [("time", 10)])
        self.assertEqual(d.quote("infringement"),
                         "Breach of Appendix L, Chapter IV, Article 2 d) of the FIA International Sporting Code.")
        self.assertNotIn("reminded", d.quote("reason"), "the footer is not part of the reason")

    def test_every_quote_points_back_into_the_source(self):
        d = parse(LAYOUT)
        for k, q in d.fields.items():
            if q is None:
                continue
            span = LAYOUT[q.start:q.end]
            self.assertEqual(" ".join(span.split()), q.text, k)

    def test_gold_set_parses_exactly(self):
        for g in GOLD:
            d = parse(as_table(g))
            ok = check(d, g["expect"])
            self.assertTrue(all(ok.values()), f"{g['url']}: {ok} {d.penalties}")

    def test_a_missing_field_stays_missing(self):
        g = next(x for x in GOLD if x["fact"] is None)        # 2025 Hungary, Doc 42 has no Fact
        d = parse(as_table(g))
        self.assertIsNone(d.fields["fact"])

    def test_not_a_decision(self):
        d = parse("Provisional Race Classification\n1 4 Lando Norris")
        self.assertTrue(d.problems)
        self.assertIsNone(d.car)

    def test_unknown_wording_is_reported_not_guessed(self):
        d = parse("No / Driver  4 - X\nDecision  Something new the parser hasn't seen\nReason  r")
        self.assertEqual(d.penalties[0].kind, "other")
        self.assertTrue(any("not recognised" in p for p in d.problems))

    def test_conversion_is_one_penalty_not_two(self):
        g = next(x for x in GOLD if "converted" in x["decision"])
        d = parse(as_table(g))
        self.assertEqual([(p.kind, p.places) for p in d.penalties], [("grid", 5)])
        self.assertEqual(d.penalties[0].converted_from, "10 second time penalty")

    def test_fine_reprimand_drive_through(self):
        d = parse("No / Driver  16 - C\nDecision  Reprimand (Driving). Fine of €5,000. Drive through penalty.\nReason  r")
        kinds = {p.kind: p for p in d.penalties}
        self.assertEqual(kinds["fine"].euros, 5000)
        self.assertIn("reprimand", kinds)
        self.assertIn("drive_through", kinds)
        self.assertGreater(severity(d), 20)

    def test_words_as_numbers(self):
        d = parse("No / Driver  4 - X\nDecision  Two penalty points (total of Five for the 12 month period).\nReason  r")
        self.assertEqual((d.points, d.stated_total), (2, 5))


@unittest.skipUnless(shutil.which("pdftotext"), "needs pdftotext")
class RealPdf(unittest.TestCase):
    def test_pdf_through_pdftotext(self):
        from sr.fetch import pdf_text
        pdf = Path(ROOT, "tests", "fixtures", "sheet.pdf").read_bytes()
        d = parse(pdf_text(pdf))
        self.assertEqual((d.car, d.article, d.points, d.stated_total), (1, "L-IV-2d", 3, 11))
        self.assertEqual(d.quote("time"), "16:33")
        self.assertFalse(d.problems)

    def test_fetch_refuses_other_hosts(self):
        from sr.fetch import get
        with self.assertRaises(ValueError):
            get("https://example.com/x.pdf")


class Titles(unittest.TestCase):
    def test_real_titles(self):
        t = parse_title("Doc 40 - Infringement - Car 1 - Causing a Collision (With Car 63 at T5)")
        self.assertEqual((t.doc, t.kind, t.cars), (40, "infringement", [1, 63]))
        t = parse_title("Doc 68 - Corrected Race - Infringement - Car 81 - Causing a collision with Car 12 in Turn 1")
        self.assertTrue(t.corrected)
        self.assertEqual(t.kind, "infringement")
        self.assertEqual(t.cars[0], 81)
        t = parse_title("Doc 25 - Summons - Pit Lane Incident between Cars 63 & 14")
        self.assertEqual((t.kind, t.cars), ("summons", [63, 14]))
        t = parse_title("Doc 26 – Infringement - Qualifying Deleted Lap Times – Double Yellow")
        self.assertEqual(t.kind, "infringement")
        self.assertEqual(t.cars, [])
        t = parse_title("Doc 43 - Infringement - Car 14 False start - Moving before signal")
        self.assertEqual(t.cars, [14])
        self.assertIn("False start", t.subject)

    def test_incorrect_is_not_corrected(self):
        # 'Incorrect starting position' (2025 Bahrain, Doc 43) and 'serve time penalty
        # correctly' (2026 Monaco, Doc 93) are not re-issued documents.
        self.assertFalse(parse_title("Doc 43 - Infringement - Car 4 - Incorrect starting position").corrected)
        self.assertFalse(parse_title("DOC 93 - Infringement - Car 63 - Failing to serve time penalty correctly").corrected)

    def test_families(self):
        self.assertEqual(family("Car 55 moved under braking and made contact with Car 14"), "collision")
        self.assertEqual(family("Alleged forcing another driver off of the track"), "forcing_off")
        self.assertEqual(family("Failure to slow under yellow flags"), "yellow_flag")
        self.assertEqual(family("Pit Lane Speeding"), "pit_lane")


class PointsClock(unittest.TestCase):
    def test_expiry_is_twelve_months(self):
        a = Award("Max Verstappen", date(2025, 6, 1), 3, "spain")
        self.assertEqual(a.expires, date(2026, 6, 1))
        c = Clock([a])
        self.assertEqual(c.total("Max Verstappen", date(2026, 5, 31)), 3)
        self.assertEqual(c.total("Max Verstappen", date(2026, 6, 1)), 0)

    def test_leap_day(self):
        self.assertEqual(plus_months(date(2024, 2, 29), 12), date(2025, 2, 28))

    def test_ban_at_twelve(self):
        c = Clock([Award("D", date(2025, 1, 1), 6, "a"), Award("D", date(2025, 6, 1), 4, "b"),
                   Award("D", date(2025, 12, 1), 2, "c")])
        self.assertEqual([b[3] for b in c.bans()], ["c"])
        self.assertEqual(c.headroom("D", date(2025, 12, 1)), 0)
        # the first award expires on 1 Jan 2026, so the same 2 points a month later wouldn't ban
        c2 = Clock([Award("D", date(2025, 1, 1), 6, "a"), Award("D", date(2025, 6, 1), 4, "b"),
                    Award("D", date(2026, 1, 1), 2, "c")])
        self.assertEqual(c2.bans(), [])

    def test_keyed_on_driver_not_number(self):
        c = Clock([Award("Max Verstappen", date(2025, 6, 1), 3, "car 1 in 2025"),
                   Award("Max Verstappen", date(2026, 3, 1), 2, "car 3 in 2026")])
        self.assertEqual(c.total("Max Verstappen", date(2026, 3, 1)), 5)

    def test_fia_arithmetic_is_checked(self):
        c = Clock([Award("Max Verstappen", date(2025, 6, 1), 3, "spain", stated_total=11)])
        dis = c.disagreements()
        self.assertEqual(dis[0]["missing_points"], 8, "our ledger lacks 8 earlier points")

    def test_impossible_values_refused(self):
        with self.assertRaises(ValueError):
            Clock([Award("D", date(2025, 1, 1), 13, "x")])


class Register_(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "r.jsonl")

    def test_seen_unchanged_replaced(self):
        r = Register(self.path)
        self.assertEqual(r.observe("u", b"%PDF one", now="t1"), "SEEN")
        self.assertEqual(r.observe("u", b"%PDF one", now="t2"), "UNCHANGED")
        self.assertEqual(r.observe("u", b"%PDF two", now="t3"), "REPLACED")
        r2 = Register(self.path)
        self.assertEqual(len(r2.replaced()), 1)
        self.assertIsNotNone(r2.replaced()[0]["previous_sha256"])
        self.assertIsNone(r2.verify())

    def test_edits_are_detected(self):
        r = Register(self.path)
        r.observe("a", b"1", now="t")
        r.observe("b", b"2", now="t")
        r.observe("c", b"3", now="t")
        lines = Path(self.path).read_text().splitlines()
        row = json.loads(lines[1])
        row["title"] = "quietly changed"
        lines[1] = json.dumps(row, sort_keys=True)
        Path(self.path).write_text("\n".join(lines) + "\n")
        self.assertEqual(Register(self.path).verify(), 2)

    def test_deleted_line_is_detected(self):
        r = Register(self.path)
        for u in "abc":
            r.observe(u, u.encode(), now="t")
        lines = Path(self.path).read_text().splitlines()
        Path(self.path).write_text("\n".join([lines[0], lines[2]]) + "\n")
        self.assertEqual(Register(self.path).verify(), 2)


class Consistency(unittest.TestCase):
    def recs(self):
        return [{"url": g["url"], "event": g["event"], "season": int(g["date"][:4]),
                 "decision": parse(as_table(g))} for g in GOLD]

    def test_2026_collisions_carry_no_points(self):
        pr = points_rate(self.recs())
        self.assertEqual(pr[2025]["with_points"], pr[2025]["penalised"])
        self.assertEqual(pr[2026]["with_points"], 0)
        self.assertTrue(pr[2026]["small"])

    def test_departure_from_the_standard_is_explained(self):
        sp = {(s["article"], s["season"]): s for s in spread(self.recs())}
        s = sp[("L-IV-2d", 2026)]
        self.assertEqual(s["usual"], "10s")
        ham = next(d for d in s["departures"] if d["driver"] == "Lewis Hamilton")
        self.assertTrue(ham["explained"])
        self.assertIn("rather than the standard", ham["because"])
        # Two Sprint collisions were found to be breaches and given nothing: listed.
        self.assertEqual(sum(1 for d in s["departures"] if d["outcome"] == "no penalty"), 2)

    def test_excerpt_only_means_unknown_not_unexplained(self):
        recs = self.recs()
        for r in recs:
            r["reason_complete"] = False
        sp = {(s["article"], s["season"]): s for s in spread(recs)}
        ver = next(d for d in sp[("L-IV-2d", 2025)]["departures"] if d["driver"] == "Max Verstappen")
        self.assertIsNone(ver["explained"])

    def test_outcome_labels(self):
        g = GOLD[0]
        self.assertEqual(outcome({"decision": parse(as_table(g))}), "10s + 3pts")


def T(**f):
    """A decision table with the given fields, laid out like pdftotext's output."""
    lab = {"driver": "No / Driver", "time": "Time", "session": "Session", "fact": "Fact",
           "infringement": "Infringement", "decision": "Decision", "reason": "Reason"}
    lines = ["Date           01 June 2025", ""]
    for k in ("driver", "time", "session", "fact", "infringement", "decision", "reason"):
        if k in f:
            v = f[k].split("\n")
            lines.append(f"{lab[k]:<15}{v[0]}")
            lines += [" " * 15 + x for x in v[1:]]
    return "\n".join(lines)


class Loopholes(unittest.TestCase):
    """Each test is a loophole found in review, kept so it can't come back."""

    def test_wrapped_line_starting_with_a_label_word_stays_in_its_field(self):
        d = parse(T(driver="4 - X", fact="Car 4 left the track.\nReason given was a lock-up.",
                    decision="Reprimand.", reason="Time and again the driver ran wide.\nNo advantage."))
        self.assertIn("Reason given", d.quote("fact"))
        self.assertTrue(d.quote("reason").startswith("Time and again"))
        self.assertIsNone(d.fields["time"])

    def test_decision_date_comes_from_the_document(self):
        self.assertEqual(parse(T(driver="4 - X", decision="Reprimand.")).date, "2025-06-01")

    def test_suspended_fine_is_not_a_race_ban(self):
        d = parse(T(driver="4 - X", decision="A fine of €20,000, €10,000 of which is suspended."))
        self.assertEqual([p.kind for p in d.penalties], ["fine"])
        self.assertEqual(d.penalties[0].euros, 20000)
        d = parse(T(driver="20 - K", decision="Suspended from the next Competition."))
        self.assertIn("suspension", [p.kind for p in d.penalties])

    def test_pit_lane_words_are_not_a_pit_lane_start(self):
        d = parse(T(driver="4 - X", decision="A fine of EUR 500 for speeding in the pit lane during the restart."))
        self.assertNotIn("pit_lane_start", [p.kind for p in d.penalties])
        d = parse(T(driver="4 - X", decision="Required to start the race from the pit lane."))
        self.assertIn("pit_lane_start", [p.kind for p in d.penalties])

    def test_no_penalty_points_is_not_no_penalty(self):
        d = parse(T(driver="4 - X", decision="5 second time penalty. No penalty points."))
        self.assertEqual([p.kind for p in d.penalties], ["time"])

    def test_wording_variants(self):
        for text, want in [("3 place grid penalty for the next race.", ("grid", 3)),
                           ("Five second time penalty.", ("time", 5)),
                           ("Time penalty of 10 seconds.", ("time", 10))]:
            d = parse(T(driver="4 - X", decision=text))
            p = d.penalties[0]
            self.assertEqual((p.kind, p.seconds if p.kind == "time" else p.places), want, text)
        d = parse(T(driver="4 - X", decision="2 penalty points (total of eleven for the 12 month period)."))
        self.assertEqual(d.stated_total, 11)

    def test_fine_with_cents(self):
        d = parse(T(driver="4 - X", decision="Fine of €2,500.00."))
        self.assertEqual(d.penalties[0].euros, 2500)

    def test_two_drivers_in_one_decision_is_flagged(self):
        d = parse(T(driver="23 - Alexander Albon, 77 - Valtteri Bottas", decision="No further action."))
        self.assertEqual((d.car, d.driver), (23, "Alexander Albon"))
        self.assertTrue(any("more than one driver" in p for p in d.problems))

    def test_same_driver_two_spellings(self):
        d = parse(T(driver="12 - Andrea Kimi Antonelli", decision="Reprimand."))
        self.assertEqual(d.driver, "Kimi Antonelli")

    def test_ban_when_two_awards_fall_on_the_same_day(self):
        c = Clock([Award("D", date(2025, 1, 1), 10, "a", order=1),
                   Award("D", date(2025, 5, 1), 2, "b", order=10), Award("D", date(2025, 5, 1), 2, "c", order=11)])
        self.assertEqual([b[3] for b in c.bans()], ["b"])

    def test_same_day_totals_follow_document_order(self):
        c = Clock([Award("D", date(2025, 5, 1), 2, "z-url", stated_total=4, order=12),
                   Award("D", date(2025, 5, 1), 2, "a-url", stated_total=2, order=11)])
        self.assertEqual(c.disagreements(), [])

    def test_boilerplate_guideline_mention_is_not_an_explanation(self):
        from sr.consistency import _EXPLAIN
        self.assertIsNone(_EXPLAIN.search("did not satisfy the requirements of the Driving Standards Guidelines"))
        self.assertIsNotNone(_EXPLAIN.search("rather than the standard 10-second Time Penalty"))

    def test_fetch_only_https_fia(self):
        from sr.fetch import _check
        for bad in ["http://www.fia.com/x.pdf", "https://fia.com.evil.example/x.pdf", "https://example.com/x.pdf"]:
            with self.assertRaises(ValueError):
                _check(bad)
        _check("https://www.fia.com/system/files/decision-document/x.pdf")

    def test_register_half_written_line_is_reported_not_fatal(self):
        path = os.path.join(tempfile.mkdtemp(), "r.jsonl")
        r = Register(path)
        r.observe("a", b"1", now="t")
        with open(path, "a") as f:
            f.write('{"seq": 2, "ev')                     # a crash mid-write
        r2 = Register(path)
        self.assertEqual(r2.verify(), 2)
        with self.assertRaises(RuntimeError):
            r2.observe("b", b"2", now="t")

    def test_register_two_writers_keep_both_lines(self):
        path = os.path.join(tempfile.mkdtemp(), "r.jsonl")
        a, b = Register(path), Register(path)            # two runs opened the file at the same time
        a.observe("x", b"1", now="t")
        b.observe("y", b"2", now="t")
        r = Register(path)
        self.assertEqual([l["url"] for l in r.lines], ["x", "y"])
        self.assertIsNone(r.verify())

    def test_a_reissued_copy_does_not_count_points_twice(self):
        root = tempfile.mkdtemp()
        for f in ("gold.json", "index-summary.json"):
            shutil.copy(os.path.join(ROOT, "data", f), root)
        g = next(x for x in GOLD if x["doc"] == 53 and "dutch" in x["url"])
        dec = parse(as_table(g))
        from dataclasses import asdict
        with open(os.path.join(root, "decisions-2025.jsonl"), "w") as f:
            f.write(json.dumps({"url": g["url"].replace(".pdf", "_0.pdf"), "season": 2025, "event": g["event"],
                                "title": "Doc 53 - Infringement - Car 12", "doc": 53, "published": "31.08.25 19:30",
                                "decision": asdict(dec)}) + "\n")
        r = build(root, os.path.join(root, "out.json"), today=date(2025, 9, 1))
        ant = next(c for c in r["clock"] if c["driver"] == "Kimi Antonelli")
        self.assertEqual(sum(a["points"] for a in ant["awards"]), 4, "the _0 copy was counted again")


class Build(unittest.TestCase):
    def test_report(self):
        out = os.path.join(tempfile.mkdtemp(), "report.json")
        r = build(os.path.join(ROOT, "data"), out, today=date(2026, 10, 21))
        self.assertEqual(r["parser_score"]["passed"], r["parser_score"]["checks"])
        vers = next(c for c in r["clock"] if c["driver"] == "Max Verstappen")
        self.assertEqual(vers["active_today"], 0, "the Spain 2025 points expired on 1 June 2026")
        self.assertEqual(vers["awards"][0]["expires"], "2026-06-01")
        self.assertFalse(any(d["problems"] for d in r["decisions"]))
        # Antonelli: Austria 2 (total 2), Netherlands 2 (total 4). The ledger agrees with the FIA.
        self.assertEqual(sum(1 for a in r["agreements"] if a["driver"] == "Kimi Antonelli"), 2)


if __name__ == "__main__":
    unittest.main()


class SummonsTiming(unittest.TestCase):
    """README 'Next' item 4: from summons to decision, by the FIA's published times."""

    DOCS = [
        {"event": "2026 Test GP", "title": "Doc 30 - Summons - Car 77 - Alleged causing a collision", "published": "10.10.26 15:02", "url": "https://www.fia.com/a.pdf"},
        {"event": "2026 Test GP", "title": "Doc 31 - Summons - Car 4 - Alleged impeding", "published": "10.10.26 15:10", "url": "https://www.fia.com/b.pdf"},
        {"event": "2026 Test GP", "title": "Doc 35 - Infringement - Car 4 - Impeding Car 16", "published": "10.10.26 15:40", "url": "https://www.fia.com/c.pdf"},
        {"event": "2026 Test GP", "title": "Doc 38 - Infringement - Car 77 - Causing a collision with Car 23", "published": "10.10.26 17:32", "url": "https://www.fia.com/d.pdf"},
        {"event": "2026 Test GP", "title": "Doc 12 - Infringement - Car 9 - Track limits", "published": "09.10.26 11:00", "url": "https://www.fia.com/e.pdf"},
        {"event": "2026 Other GP", "title": "Doc 5 - Summons - Car 77 - Alleged unsafe release", "published": "01.11.26 10:00", "url": "https://www.fia.com/f.pdf"},
        {"event": "2026 Other GP", "title": "Doc 9 - Decision - Car 77 - Unsafe release", "published": "04.11.26 10:00", "url": "https://www.fia.com/g.pdf"},
    ]

    def test_pairs_by_event_and_car(self):
        from sr.timing import pairs
        ps = {(p["event"], p["car"]): p["minutes"] for p in pairs(self.DOCS)}
        self.assertEqual(ps[("2026 Test GP", 77)], 150)
        self.assertEqual(ps[("2026 Test GP", 4)], 30)

    def test_far_apart_documents_are_not_a_pair(self):
        from sr.timing import pairs
        self.assertNotIn(("2026 Other GP", 77), {(p["event"], p["car"]) for p in pairs(self.DOCS)})

    def test_summary(self):
        from sr.timing import summary
        s = summary(self.DOCS)
        self.assertEqual((s["summons"], s["matched"]), (3, 2))
        self.assertEqual(s["median_min"], 90)
        self.assertEqual(s["longest"][0]["car"], 77)

    def test_unreadable_times_are_skipped_not_guessed(self):
        from sr.timing import published_at, summary
        self.assertIsNone(published_at("Published on 10/10/2026"))
        self.assertEqual(summary([dict(d, published="") for d in self.DOCS])["matched"], 0)

    def test_build_recounts_seasons_from_a_fetched_index(self):
        tmp = tempfile.mkdtemp()
        try:
            for f in ("gold.json", "index-summary.json"):
                shutil.copy(os.path.join(ROOT, "data", f), tmp)
            with open(os.path.join(tmp, "index-2026.jsonl"), "w", encoding="utf-8") as f:
                for d in self.DOCS:
                    f.write(json.dumps(dict(d, season=2026, listed_on="2026-12-08")) + "\n")
            r = build(root=tmp, out=os.path.join(tmp, "report.json"), today=date(2026, 12, 8))
            s = r["index"]["seasons"]["2026"]
            self.assertEqual((s["documents"], s["summons"], s["events"]), (7, 3, 2))
            self.assertEqual(s["listed_on"], "2026-12-08")
            self.assertEqual(s["latest_document"], "2026-11-04")
            self.assertEqual(r["index"]["seasons"]["2025"]["documents"], 1366)   # untouched season kept
            self.assertEqual(r["timing"]["2026"]["matched"], 2)
        finally:
            shutil.rmtree(tmp)


class RightOfReview(unittest.TestCase):
    """ISC Article 14: review documents are told apart from decisions, linked to the decision they are about,
    and their outcome is read from their own words, never from the title."""

    DOCS = [
        {"event": "2026 Test GP", "title": "Doc 38 - Infringement - Car 77 - Causing a collision with Car 23", "published": "10.10.26 17:32", "url": "https://www.fia.com/d.pdf"},
        {"event": "2026 Test GP", "title": "Doc 41 - Infringement - Car 4 - Leaving the track and gaining an advantage", "published": "10.10.26 18:10", "url": "https://www.fia.com/e.pdf"},
        {"event": "2026 Test GP", "title": "Doc 44 - Decision - Car 4 - Unsafe release", "published": "10.10.26 19:00", "url": "https://www.fia.com/f.pdf"},
        {"event": "2026 Test GP", "title": "Doc 60 - Summons - Right of Review - Car 77", "published": "13.10.26 09:00", "url": "https://www.fia.com/r1.pdf"},
        {"event": "2026 Test GP", "title": "Doc 61 - Decision - Right of Review - Car 77", "published": "13.10.26 16:00", "url": "https://www.fia.com/r2.pdf"},
        {"event": "2026 Test GP", "title": "Doc 62 - Decision - Petition for Review - Car 4", "published": "13.10.26 17:00", "url": "https://www.fia.com/r3.pdf"},
        {"event": "2026 Test GP", "title": "Doc 63 - Decision - Request for a Right of Review by a team", "published": "14.10.26 10:00", "url": "https://www.fia.com/r4.pdf"},
    ]

    def test_titles(self):
        from sr.titles import parse_title
        t = parse_title("Doc 61 - Decision - Right of Review - Car 77")
        self.assertEqual((t.kind, t.cars, t.session), ("review", [77], "decision"))
        self.assertEqual(parse_title("Doc 60 - Summons - Right of Review - Car 77").session, "summons")
        self.assertEqual(parse_title("Doc 38 - Infringement - Car 77 - Causing a collision with Car 23").kind, "infringement")
        self.assertEqual(parse_title("Doc 9 - Decision - Car 4 - Unsafe release").kind, "decision")

    def test_outcomes_from_the_review_text(self):
        from sr.review import outcome
        self.assertEqual(outcome("The Stewards determine that there is no significant and relevant new element and the petition is dismissed."), "no new element")
        self.assertEqual(outcome("The Stewards find that the evidence does not constitute a significant and relevant new element."), "no new element")
        self.assertEqual(outcome("The Stewards determined that the footage is a significant and relevant new element. Decision Document 38 is withdrawn."), "new element, decision changed")
        self.assertEqual(outcome("There is a significant and relevant new element. Having reviewed it, the original decision stands."), "new element, decision stands")
        self.assertEqual(outcome("The team asked the Stewards to look again."), "can't tell")
        self.assertEqual(outcome(""), "can't tell")

    def test_link_by_the_document_number_the_review_names(self):
        from sr.review import link
        texts = {"https://www.fia.com/r3.pdf": "Petition for review of Decision Document 41. No significant and relevant new element. Dismissed."}
        by = {r["url"]: r for r in link(self.DOCS, texts)}
        r3 = by["https://www.fia.com/r3.pdf"]
        self.assertEqual(r3["original"]["doc"], 41)
        self.assertEqual(r3["original"]["how"], "the review names the document")
        self.assertEqual(r3["outcome"], "no new element")

    def test_two_earlier_decisions_and_no_number_means_candidates_not_a_guess(self):
        from sr.review import link
        r3 = {r["url"]: r for r in link(self.DOCS)}["https://www.fia.com/r3.pdf"]
        self.assertIsNone(r3["original"])
        self.assertEqual(len(r3["candidates"]), 2)

    def test_the_only_earlier_decision_for_the_car_is_linked_and_the_gap_measured(self):
        from sr.review import link
        r2 = {r["url"]: r for r in link(self.DOCS)}["https://www.fia.com/r2.pdf"]
        self.assertEqual(r2["original"]["url"], "https://www.fia.com/d.pdf")
        self.assertEqual(r2["hours_after_original"], 70.5)
        self.assertEqual(r2["outcome"], "can't tell")     # no text fetched: never read from the title

    def test_a_summons_has_no_outcome_and_a_review_naming_no_car_is_not_guessed(self):
        from sr.review import link
        by = {r["url"]: r for r in link(self.DOCS)}
        self.assertIsNone(by["https://www.fia.com/r1.pdf"]["outcome"])
        self.assertIsNone(by["https://www.fia.com/r4.pdf"]["original"])

    def test_build_links_reviews_and_never_counts_one_as_a_decision(self):
        tmp = tempfile.mkdtemp()
        try:
            for f in ("gold.json", "index-summary.json", "guidelines.json"):
                shutil.copy(os.path.join(ROOT, "data", f), tmp)
            with open(os.path.join(ROOT, "data", "gold.json"), encoding="utf-8") as g:
                gold = json.load(g)["decisions"][0]
            docs = self.DOCS + [{"event": gold["event"], "title": f"Doc {gold.get('doc', 1)} - Infringement - Car {gold['expect']['car']} - x",
                                 "published": "01.01.26 10:00", "url": gold["url"]},
                                {"event": gold["event"], "title": f"Doc 99 - Decision - Right of Review - Car {gold['expect']['car']}",
                                 "published": "02.01.26 10:00", "url": "https://www.fia.com/rv.pdf"}]
            with open(os.path.join(tmp, "index-2026.jsonl"), "w", encoding="utf-8") as f:
                for d in docs:
                    f.write(json.dumps(dict(d, season=2026)) + "\n")
            os.makedirs(os.path.join(tmp, "text"))
            with open(os.path.join(tmp, "text", "rv.txt"), "w", encoding="utf-8") as f:
                f.write("The Stewards determine that there is no significant and relevant new element.")
            with open(os.path.join(tmp, "reviews-2026.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"url": "https://www.fia.com/rv.pdf", "text_file": "rv.txt"}) + "\n")
            # a review fetched by an older version, written as if it were a decision, must be left out
            with open(os.path.join(tmp, "decisions-2026.jsonl"), "w", encoding="utf-8") as f:
                f.write(json.dumps({"url": "https://www.fia.com/old-review.pdf", "season": 2026, "event": "2026 Test GP",
                                    "title": "Doc 70 - Decision - Right of Review - Car 77", "doc": 70, "published": "13.10.26 16:00",
                                    "decision": {}}) + "\n")
            r = build(root=tmp, out=os.path.join(tmp, "report.json"), today=date(2026, 12, 21))
            self.assertEqual(r["reviews"]["summary"]["documents"], 5)
            self.assertEqual(r["reviews"]["rule"]["article"], "FIA International Sporting Code, Article 14 (Right of Review)")
            row = next(d for d in r["decisions"] if d["url"] == gold["url"])
            self.assertEqual(row["review"][0]["outcome"], "no new element")
            self.assertNotIn("https://www.fia.com/old-review.pdf", {d["url"] for d in r["decisions"]})
        finally:
            shutil.rmtree(tmp)


class Guidelines(unittest.TestCase):
    """Each decision next to the FIA's Penalty Guidelines (sr/guidelines.py, data/guidelines.json)."""

    @classmethod
    def setUpClass(cls):
        from sr import guidelines
        from sr.decision import Decision, Penalty
        cls.g, cls.D, cls.P = guidelines, Decision, Penalty
        cls.data = guidelines.load(os.path.join(ROOT, "data"))

    def cmp(self, pens, article="L-IV-2d", season=2026, session="Race", text="Car 4 collided with Car 81", reason="", points=0):
        d = self.D(penalties=pens, points=points)
        return self.g.compare(d, article, season, session, text, reason, self.data)

    def test_data_is_complete_and_sourced(self):
        kinds = {"time", "drive_through", "stop_go", "grid", "grid_if_dnf", "grid_any", "reprimand", "warning",
                 "none", "lap_time_deleted"}
        for s, src in self.data["seasons"].items():
            self.assertTrue(src["url"].startswith("https://www.fia.com/"), s)
        for row in self.data["rows"]:
            self.assertTrue(row["page"] >= 1 and row["seasons"], row["id"])
            for s in row["seasons"]:
                self.assertIn(str(s), self.data["seasons"], row["id"])
            blocks = [row.get(k) for k in ("race", "practice", "qualifying")]
            blocks += [v.get(k) for v in row.get("variants", []) for k in ("race", "practice", "qualifying")]
            for b in filter(None, blocks):
                self.assertTrue(b["printed"], row["id"])
                opts = b["options"] if isinstance(b["options"], list) else [o for v in b["options"].values() for o in v]
                for o in opts:
                    self.assertIn(o["kind"], kinds, row["id"])

    def test_baseline_lighter_heavier(self):
        P = self.P
        self.assertEqual(self.cmp([P("time", seconds=10)])["relation"], "at the baseline")
        r = self.cmp([P("time", seconds=5)], reason="a 5 second penalty given the mitigating circumstances")
        self.assertEqual((r["relation"], r["explained"]), ("lighter than the baseline", True))
        r = self.cmp([P("time", seconds=5)], reason="Car 4 was wholly to blame.")
        self.assertEqual((r["relation"], r["explained"]), ("lighter than the baseline", False))
        self.assertEqual(self.cmp([P("drive_through")])["relation"], "heavier than the baseline")

    def test_converted_and_grid_for_a_retired_driver(self):
        P = self.P
        r = self.cmp([P("grid", places=5, converted_from="10 second time penalty")])
        self.assertEqual(r["relation"], "at the baseline")
        r = self.cmp([P("grid", places=3)], season=2025)
        self.assertEqual(r["relation"], "within the guideline")
        self.assertIn("did not finish", r["note"])

    def test_variants_widen_what_is_listed(self):
        P = self.P
        r = self.cmp([P("reprimand")])
        self.assertEqual((r["variant"], r["relation"]), ("no-consequence", "lighter than the baseline"))
        r = self.cmp([P("time", seconds=45)])
        self.assertEqual(r["variant"], "deliberate")
        self.assertEqual(self.cmp([P("disqualified")])["relation"], "not one of the listed options")   # "any time penalty exceeding 30 seconds" has no top

    def test_no_penalty_is_not_judged(self):
        P = self.P
        for pens in ([P("none")], [P("nfa")]):
            r = self.cmp(pens)
            self.assertEqual(r["relation"], "no penalty given")
            self.assertIsNone(r["explained"])

    def test_one_article_several_offences(self):
        P = self.P
        r = self.cmp([P("warning")], article="L-IV-2b", session="Free Practice 1",
                     text="The driver of Car 55 was preparing his brakes when on the racing line")
        self.assertEqual((r["row"], r["relation"], r["row_certain"]), ("impeding", "at the baseline", True))
        r = self.cmp([P("time", seconds=10)], article="L-IV-2b", text="Car 1 forced Car 4 off the track at Turn 4")
        self.assertEqual((r["row"], r["relation"]), ("forcing-off", "at the baseline"))
        r = self.cmp([P("time", seconds=10)], article="L-IV-2b", text="Incident involving cars 1 and 4")
        self.assertFalse(r["row_certain"])
        r = self.cmp([P("time", seconds=5)], article="L-IV-2e", text="Car 55 moved under braking and made contact")
        self.assertEqual((r["row"], r["relation"]), ("braking-zone", "within the guideline"))

    def test_sessions_and_seasons(self):
        P = self.P
        self.assertEqual(self.g.session_kind("Sprint Qualifying"), "qualifying")
        self.assertEqual(self.g.session_kind("Sprint"), "race")
        self.assertEqual(self.g.session_kind("Free Practice 2"), "practice")
        r = self.cmp([P("warning")], article="L-IV-2b", season=2025, session="Free Practice 1", text="impeding on the racing line")
        self.assertEqual(r["relation"], "no matching guideline row")   # 2025 lists no practice penalty for impeding
        r = self.cmp([P("grid", places=5)], article="L-IV-2b", session="Qualifying", text="impeded Car 16 dangerously")
        self.assertEqual(r["variant"], "dangerous")
        self.assertEqual(self.cmp([P("time", seconds=10)], article="ISC-12.2.1")["relation"], "no matching guideline row")

    def test_report_carries_the_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = build(root=os.path.join(ROOT, "data"), out=os.path.join(tmp, "r.json"), today=date(2026, 12, 17))
        self.assertTrue(all("guideline" in d for d in r["decisions"]))
        self.assertIn("2026", r["guidelines"]["summary"])
        self.assertEqual(sum(r["guidelines"]["summary"]["2026"].values()), sum(1 for d in r["decisions"]
                         if d["season"] == 2026 and d["guideline"]["relation"] != "no matching guideline row"))


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Precedents(unittest.TestCase):
    """docs/precedent.js, the finder the site runs, on the real register."""

    @classmethod
    def setUpClass(cls):
        import subprocess
        js = r"""
        const P = require(process.argv[1]); const r = require(process.argv[2]);
        const ix = P.index(r.decisions);
        const by = (f) => r.decisions.find(f);
        const out = {};
        out.tokens = P.tokens("Car 77 collided with Car 23 in Turn 16; car no. 4 made contact at turns 11 and 12");
        const q = by((d) => d.article === "L-IV-2d" && d.season === 2026 && d.session === "Race");
        const res = P.find(ix, q, { k: 5 });
        out.self = res.some((x) => x.decision.url === q.url);
        out.top = res.slice(0, 3).map((x) => [x.decision.article, x.reasons]);
        out.sorted = res.every((x, i) => i === 0 || res[i - 1].score >= x.score);
        const earlier = P.find(ix, q, { k: 20, earlierOnly: true });
        out.earlier = earlier.every((x) => x.decision.date < q.date);
        out.summary = P.summary(res, q.article);
        out.free = P.find(ix, { fact: "moved under braking and hit the car ahead", session: "Race" }, { k: 1 })[0].decision.article;
        out.nonsense = P.find(ix, { fact: "zzzz qqqq" }, { k: 5 }).length;
        out.numbersOnly = P.find(ix, { fact: "Car 44 and Car 16 at Turn 3" }, { k: 5 }).length;
        out.sessionOnly = P.find(ix, { fact: "left the track and gained an advantage", session: "Race", season: 2026 }, { k: 5 }).length;
        out.kinds = [P.sessionKind("Sprint Qualifying"), P.sessionKind("Free Practice 2"), P.sessionKind("Race")];
        console.log(JSON.stringify(out));
        """
        res = subprocess.run(["node", "-e", js, os.path.join(ROOT, "docs", "precedent.js"), os.path.join(ROOT, "docs", "report.json")],
                             capture_output=True, text=True, timeout=30)
        cls.out = json.loads(res.stdout or "{}")
        cls.err = res.stderr

    def test_car_and_turn_numbers_never_count_as_shared_words(self):
        self.assertEqual(self.out["tokens"], ["collide", "collide"])
        self.assertEqual(self.out["numbersOnly"], 0, self.err)

    def test_closest_are_under_the_same_rule_and_never_the_decision_itself(self):
        self.assertFalse(self.out["self"])
        self.assertTrue(self.out["sorted"])
        for article, reasons in self.out["top"]:
            self.assertEqual(article, "L-IV-2d")
            self.assertEqual(reasons[0], "same rule")

    def test_earlier_only_means_earlier(self):
        self.assertTrue(self.out["earlier"])

    def test_the_summary_counts_and_warns_about_small_samples_without_predicting(self):
        s = self.out["summary"]
        self.assertEqual(s["n"], sum(s["counts"].values()))
        self.assertIn("under the same rule", s["text"])
        self.assertNotRegex(s["text"].lower(), r"\b(will|should|expect|likely|predict)")

    def test_free_text_finds_the_braking_case_and_nonsense_finds_nothing(self):
        self.assertEqual(self.out["free"], "L-IV-2e")
        self.assertEqual(self.out["nonsense"], 0)

    def test_the_same_session_alone_is_not_a_precedent(self):
        self.assertEqual(self.out["sessionOnly"], 0)

    def test_session_kinds(self):
        self.assertEqual(self.out["kinds"], ["sprint qualifying", "practice", "race"])
