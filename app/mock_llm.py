"""TESTING ONLY (MOCK_LLM=true): deterministic offline stand-in for the LLM.

It copies sentences verbatim from the provided source text so the pipeline,
review editor and player can be exercised without an API key. Never enable in production.
"""
import re


def _pages(user: str):
    return [(int(m.group(1)), m.group(2)) for m in re.finditer(r"\[PAGE (\d+)\]\n(.*?)(?=\n\n\[PAGE |\Z)", user, re.S)]


def _sentences(text):
    flat = re.sub(r"\s+", " ", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", flat) if 40 <= len(s.strip()) <= 220]


def _extract(user):
    from .analyze import topic_for
    pages = _pages(user)
    sec = (re.search(r"^Manual section: (.*)$", user, re.M) or [None, ""])[1]
    facts = [{"fact": s, "page": p, "kind": "fact"} for p, t in pages for s in _sentences(t)[:3]][:20]
    return {"topic": topic_for(sec, " ".join(t for _, t in pages)), "summary": (facts[0]["fact"] if facts else sec)[:150],
            "facts": facts, "figures": [{"page": p, "caption": m.group(0)} for p, t in pages
                                        for m in [re.search(r"(?i)\b(figure \d+-\d+|schematic)\b", t)] if m]}


def _plan(user, system=""):
    """Outline in the compact v0.3 schema: phases > units > lessons, built from the DIGEST rows."""
    from .pipeline import STAGES, UNITS, TOPIC_UNIT, unit_title
    from .analyze import _heading_ok as heading_ok
    rows = [l.split(" | ") for l in user.split("DIGEST:\n", 1)[1].splitlines() if l.count(" | ") >= 4]
    m = re.search(r"(\d+) lessons in total at most", system)
    per = min(2, max(1, -(-len(rows) // int(m.group(1))))) if m else 1
    units = {}
    for r in rows:
        cid, topic = r[0].strip(), r[3].strip()
        ui = TOPIC_UNIT.get(topic, 0)
        u = units.setdefault(ui, {"phase": STAGES[UNITS[ui][0]][0], "unit": unit_title(ui, {}), "lessons": []})
        if u["lessons"] and len(u["lessons"][-1]["c"]) < per:
            u["lessons"][-1]["c"].append(cid)
        else:
            sec = re.sub(r"^(section|chapter)\s+\d+\s*:\s*", "", r[2].split(" + ")[0].strip(), flags=re.I).title().rstrip(" /,:-")
            title = sec if heading_ok(sec) and sec.lower() not in {l["t"].lower() for l in u["lessons"]} else f"{u['unit']} {len(u['lessons']) + 1}"
            u["lessons"].append({"t": title[:50], "c": [cid]})
    return {"code": "MOCK", "units": [units[k] for k in sorted(units, key=lambda i: (UNITS[i][0], i))]}


def _lesson(user):
    """Compact lesson: cards (t/b/ch/c/p) + questions (mostly scenarios) copied verbatim from the source text."""
    src = user.split("SOURCE:\n", 1)[-1]
    sents = [(p, s) for p, t in _pages(src) for s in _sentences(t)[:4]]
    if not sents:
        sents = [(int(p), f) for p, f in re.findall(r"^- \(p(\d+)\) (.*)$", user, re.M)]
    figs = [int(x) for x in re.findall(r"\d+", (re.search(r"^FIGURE PAGES: (.*)$", user, re.M) or [None, ""])[1])]
    cards, qs, tq = [], [], []
    groups = [sents[i:i + 3] for i in range(0, min(len(sents), 15), 3)][:5]
    allf = [f for _, f in sents]
    for ci, grp in enumerate(groups):
        p, f = grp[0]
        card = {"t": f[:40].rstrip(" ,.;"), "b": "\n".join(f"- {x}" for _, x in grp), "p": p}
        if ci == 0:
            card.update(ch="WHY IT MATTERS", c=f)
        if figs and ci == 1:
            card["fig"] = figs[0]
        cards.append(card)
        why = f"Page {p}: {f}"
        qs.append({"a": ci, "type": "scenario", "sc": {"title": f[:24].rstrip(" ,.;"), "chips": [["Phase", "Preflight"], ["Item", f[:28]]],
                                                        "sit": f[:140]},
                   "q": "What do you do?", "o": [f"Apply the POH - {f[:70]}", "Continue as planned - it is not in the POH",
                                                  "Ask ATC - they will decide"], "k": [0], "why": why, "p": p})
        if ci % 2 == 0:
            qs.append({"a": ci, "type": "tf", "q": f, "ans": True, "why": why, "p": p})
        elif len(allf) >= 4:
            o = [f] + ["Not stated in the POH (A).", "Not stated in the POH (B).", "Not stated in the POH (C)."]
            qs.append({"a": ci, "type": "single", "q": "Which statement is from the POH?", "o": o, "k": [0], "why": why, "p": p})
    if len(allf) >= 3:
        o = allf[:3] + ["An invented statement (A).", "An invented statement (B).", "An invented statement (C)."]
        qs.append({"a": len(cards) - 1, "type": "multi", "q": "Select all statements found in the POH.", "o": o, "k": [0, 1, 2],
                   "why": "All three are quoted from the POH.", "p": cards[-1]["p"]})
        tq.append({k: v for k, v in qs[-1].items() if k != "a"})
    if len(allf) >= 4:
        qs.append({"a": len(cards) - 1, "type": "match", "q": "Match each start to its ending.",
                   "pairs": [[x[:22], x[22:60]] for x in allf[:4]], "why": "Quoted from the POH.", "p": cards[-1]["p"]})
        tq.append({k: v for k, v in qs[1].items() if k != "a"})
    return {"cards": cards, "qs": qs, "tq": tq}


def respond(system: str, user: str):
    if system.startswith("You extract training facts"):
        return _extract(user)
    if system.startswith("You check quiz items"):
        return {"drop": []}
    if "DIGEST:\n" in user:
        return _plan(user, system)
    return _lesson(user)


def hotspots(fig):
    return {"caption": f"Figure on page {fig['page']} (mock hotspots)",
            "hotspots": [{"label": "Upper region (mock)", "x": 0.1, "y": 0.1, "w": 0.35, "h": 0.3},
                         {"label": "Lower region (mock)", "x": 0.5, "y": 0.6, "w": 0.4, "h": 0.3}]}
