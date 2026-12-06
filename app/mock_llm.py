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
    from .pipeline import STAGES, TOPIC_STAGE, CATEGORY
    from .analyze import _heading_ok as heading_ok
    rows = [l.split(" | ") for l in user.split("DIGEST:\n", 1)[1].splitlines() if l.count(" | ") >= 4]
    m = re.search(r"(\d+) lessons in total at most", system)
    per = min(3, max(1, -(-len(rows) // int(m.group(1))))) if m else 1
    groups = {}
    for r in rows:
        cid, topic = r[0].strip(), r[3].strip()
        st = TOPIC_STAGE.get(topic, 0)
        g = groups.setdefault(st, {"title": STAGES[st][0], "units": {}})
        u = g["units"].setdefault(topic, {"title": topic.replace("_", " ").capitalize(), "category": CATEGORY.get(topic, "GENERAL"),
                                          "description": f"{topic} from the manual.", "lessons": []})
        if u["lessons"] and len(u["lessons"][-1]["chunks"]) < per:
            u["lessons"][-1]["chunks"].append(cid)
        else:
            sec = re.sub(r"^(section|chapter)\s+\d+\s*:\s*", "", r[2].strip(), flags=re.I).title().rstrip(" /,:-")
            title = sec if heading_ok(sec) and sec.lower() not in {l["title"].lower() for l in u["lessons"]} else f"{u['title']} {len(u['lessons']) + 1}"
            u["lessons"].append({"title": title[:50], "chunks": [cid]})
    return {"short_code": "MOCK", "groups": [{"title": g["title"], "units": list(g["units"].values())}
                                             for _, g in sorted(groups.items())]}


def _lesson(user):
    facts = [(int(p), f) for p, f in re.findall(r"^- \(p(\d+)\) (.*)$", user, re.M)]
    if not facts:
        facts = [(p, s) for p, t in _pages(user) for s in _sentences(t)[:3]]
    figs = [int(x) for x in re.findall(r"^- page (\d+)$", user.split("FIGURE PAGES:", 1)[-1].split("SOURCE EXCERPT:")[0], re.M)]
    cards, qs, tests = [], [], []
    for i in range(0, min(len(facts), 10), 2):
        grp = facts[i:i + 2]
        p = grp[0][0]
        cards.append({"title": grp[0][1][:40].rstrip(" ,.") , "body": "\n".join(f"- {f}" for _, f in grp), "page": p, "section": "",
                      "callout": "Mock callout: verify against the manual." if i == 0 else None,
                      "figure_page": figs[0] if figs and i == 2 else None})
    allf = [f for _, f in facts]
    for ci, c in enumerate(cards):
        p, f = c["page"], c["body"].splitlines()[0][2:]
        kind = ci % 4
        if kind == 0:
            qs.append({"after_card": ci, "qtype": "tf", "prompt": f, "answer": True, "explanation": f"Page {p}: {f}", "page": p})
        elif kind == 1 and len(allf) >= 3:
            qs.append({"after_card": ci, "qtype": "single", "prompt": "Which statement is from the manual?",
                       "options": [f, "Not stated in the manual (A).", "Not stated in the manual (B)."], "correct": [0],
                       "explanation": f"Page {p}: {f}", "page": p})
        elif kind == 2:
            qs.append({"after_card": ci, "qtype": "scenario", "prompt": "What do you do?",
                       "scenario": {"facts": [["Phase", "Preflight"], ["Item", f[:30]]], "situation": f[:120]},
                       "options": ["Follow the manual: " + f[:60], "Ignore it", "Continue without checking"], "correct": [0],
                       "explanation": f"Page {p}: {f}", "page": p})
        else:
            qs.append({"after_card": ci, "qtype": "match", "prompt": "Match the pairs.",
                       "pairs": [[x[:20], x[20:55]] for x in allf[:3]], "explanation": "Quoted from the manual.", "page": p})
    if len(allf) >= 2:
        qs.append({"after_card": len(cards) - 1, "qtype": "multi", "prompt": "Select all statements found in the manual.",
                   "options": [allf[0], allf[1], "An invented statement."], "correct": [0, 1],
                   "explanation": "Both statements are quoted from the manual.", "page": cards[-1]["page"]})
        tests.append({**qs[-1]})
    return {"cards": cards, "questions": qs, "test_questions": tests}


def respond(system: str, user: str):
    if system.startswith("You extract training facts"):
        return _extract(user)
    if "DIGEST:\n" in user:
        return _plan(user, system)
    return _lesson(user)


def hotspots(fig):
    return {"caption": f"Figure on page {fig['page']} (mock hotspots)",
            "hotspots": [{"label": "Upper region (mock)", "x": 0.1, "y": 0.1, "w": 0.35, "h": 0.3},
                         {"label": "Lower region (mock)", "x": 0.5, "y": 0.6, "w": 0.4, "h": 0.3}]}
