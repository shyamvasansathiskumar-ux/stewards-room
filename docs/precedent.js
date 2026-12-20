// Stewards' Room: the precedent finder. Given an incident (a decision from the register, or a few words typed
// in), it lists the closest decisions in the register and says why each one is close. It never predicts a penalty:
// it shows what the stewards decided before, under which rule, and how many cases that is.
//
// Close means, in this order of weight:
//   the same article of Appendix L (3), else the same kind of offence (1.5); the same kind of session (1);
//   the same season, so the same Penalty Guidelines (0.5); and the words of the Fact and Reason (up to 4,
//   by TF-IDF cosine, with car numbers removed so a driver's number never makes two incidents "similar").
// Works in the browser (window.SRPrecedent) and in node (tests/test_all.py runs it).
(function (root) {
  "use strict";
  const STOP = new Set(("a an the of in on at to and or by with for from as was were is be been his her their its it this that " +
    "which who when while after before during into than then there not no driver car cars turn lap laps did had has have under " +
    "over also other could would should any all one two made make").split(" "));
  // stem -> the word as first written, for showing which words two incidents share
  const SURFACE = new Map([["collide", "collision"], ["impede", "impeding"], ["offtrack", "off the track"], ["unsaferelease", "unsafe release"],
    ["pitspeed", "pit lane speed"], ["yellowflag", "yellow flags"], ["safetycar", "safety car"], ["restart", "restart"]]);
  // Different words the stewards use for the same thing.
  const SAME = [
    [/\b(collid\w*|collision\w*|contact\w*|hit|hitting|struck)\b/g, " collide "],
    [/\b(imped\w*|block\w*)\b/g, " impede "],
    [/\b(track limits?|left the track|leaving the track|off track|off the track)\b/g, " offtrack "],
    [/\b(unsafe(ly)? releas\w*)\b/g, " unsaferelease "],
    [/\b(speed\w* in the pit ?lane|pit ?lane speed\w*)\b/g, " pitspeed "],
    [/\b(yellow flags?|double yellow)\b/g, " yellowflag "],
    [/\b(safety car|virtual safety car|vsc)\b/g, " safetycar "],
    [/\b(re-?start\w*)\b/g, " restart "],
    [/\b(advantage)\b/g, " advantage "],
  ];
  function stem(w) {
    if (w.length > 5) for (const s of ["ingly", "ing", "edly", "ed", "es", "s"]) if (w.endsWith(s) && w.length - s.length >= 4) return w.slice(0, -s.length);
    return w;
  }
  function tokens(text) {
    let t = " " + String(text || "").toLowerCase() + " ";
    t = t.replace(/\bcars?\s*(no\.?\s*)?\d+\b/g, " ").replace(/\b(turns?|t)\s*\d+(\s*(and|-|to)\s*\d+)?\b/g, " turn ");
    for (const [re, to] of SAME) t = t.replace(re, to);
    return t.replace(/[^a-z\s]/g, " ").split(/\s+/).filter((w) => w.length > 2 && !STOP.has(w)).map((w) => {
      const s = stem(w);
      if (!SURFACE.has(s)) SURFACE.set(s, w);
      return s;
    });
  }
  const sessionKind = (s) => {
    s = String(s || "").toLowerCase();
    if (/sprint/.test(s)) return /qualif|shootout/.test(s) ? "sprint qualifying" : "sprint";
    if (/qualif/.test(s)) return "qualifying";
    if (/practice|fp\d/.test(s)) return "practice";
    if (/race/.test(s)) return "race";
    return "";
  };

  function index(decisions) {
    const docs = decisions.map((d) => tokens([d.fact, d.reason].filter(Boolean).join(" ")));
    const df = new Map();
    for (const toks of docs) for (const w of new Set(toks)) df.set(w, (df.get(w) || 0) + 1);
    const n = decisions.length;
    const idf = (w) => Math.log((n + 1) / ((df.get(w) || 0) + 1)) + 1;
    const vec = (toks) => {
      const tf = new Map();
      for (const w of toks) tf.set(w, (tf.get(w) || 0) + 1);
      const v = new Map();
      let norm = 0;
      for (const [w, c] of tf) { const x = (1 + Math.log(c)) * idf(w); v.set(w, x); norm += x * x; }
      return { v, norm: Math.sqrt(norm) };
    };
    return { decisions, vecs: docs.map(vec), vec: (text) => vec(tokens(text)) };
  }

  function cosine(a, b) {
    if (!a.norm || !b.norm) return { score: 0, shared: [] };
    let dot = 0;
    const shared = [];
    for (const [w, x] of a.v) if (b.v.has(w)) { dot += x * b.v.get(w); shared.push(w); }
    return { score: dot / (a.norm * b.norm), shared };
  }

  /**
   * query: { fact?, reason?, article?, family?, session?, season?, date?, url? }
   * opts:  { k = 5, earlierOnly = false }  earlierOnly keeps decisions dated before the query's date.
   * Returns [{ decision, score, reasons: [text] }], best first. Ties keep the register's order.
   */
  function find(ix, query, opts) {
    opts = opts || {};
    const k = opts.k || 5;
    const qv = ix.vec([query.fact, query.reason].filter(Boolean).join(" "));
    const qKind = sessionKind(query.session);
    const out = [];
    ix.decisions.forEach((d, i) => {
      if (query.url && d.url === query.url) return;
      if (opts.earlierOnly && query.date && !(d.date < query.date)) return;
      const reasons = [];
      let s = 0;
      if (query.article && d.article && query.article === d.article) { s += 3; reasons.push("same rule"); }
      else if (query.family && d.family && query.family === d.family && d.family !== "other") { s += 1.5; reasons.push("same kind of offence (" + d.family + ")"); }
      if (qKind && qKind === sessionKind(d.session)) { s += 1; reasons.push("also a " + qKind + " incident"); }
      if (query.season && d.season === query.season) { s += 0.5; reasons.push("same season's guidelines"); }
      const c = cosine(qv, ix.vecs[i]);
      if (c.score > 0) { s += 4 * c.score; reasons.push("shares the words " + c.shared.slice(0, 4).map((w) => "“" + (SURFACE.get(w) || w) + "”").join(", ")); }
      // The session or season alone never makes two incidents alike: something about the offence must match.
      const offence = c.score > 0 || reasons[0] === "same rule" || /^same kind/.test(reasons[0] || "");
      if (offence) out.push({ decision: d, score: Math.round(s * 1000) / 1000, reasons });
    });
    out.sort((a, b) => b.score - a.score);
    return out.slice(0, k);
  }

  /** What the precedents under the same rule add up to, and how few they are. Never a prediction. */
  function summary(results, article) {
    const same = results.filter((r) => article && r.decision.article === article);
    if (!same.length) return { n: 0, text: "No earlier decision in the register under the same rule." };
    const counts = {};
    for (const r of same) counts[r.decision.outcome] = (counts[r.decision.outcome] || 0) + 1;
    const parts = Object.entries(counts).sort((a, b) => b[1] - a[1]).map(([o, c]) => c + " × " + o);
    return { n: same.length, counts, text: same.length + " under the same rule: " + parts.join(", ") + (same.length < 5 ? ". A small sample: read each one." : ".") };
  }

  const api = { tokens, sessionKind, index, find, summary };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SRPrecedent = api;
})(typeof window !== "undefined" ? window : globalThis);
