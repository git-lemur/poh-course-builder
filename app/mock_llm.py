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


def respond(system: str, user: str):
    if "OUTLINE:" in user:
        secs = [(int(a), int(b), t) for a, b, t in re.findall(r"^p(\d+)-(\d+): (.*?)(?:  ::.*)?$", user, re.M)]
        units, per = [], max(1, len(secs) // 3 or 1)
        for i in range(0, len(secs), per):
            grp = secs[i:i + per][:4]
            units.append({"title": grp[0][2][:60], "category": "GENERAL" if not units else "SECTION",
                          "description": f"Covers {grp[0][2]}.",
                          "lessons": [{"title": t[:60], "page_start": a, "page_end": min(b, a + 2)} for a, b, t in grp]})
        return {"short_code": "MOCK", "units": units[:4]}
    pages = _pages(user)
    cards, questions, tests = [], [], []
    for page, text in pages:
        sents = _sentences(text)
        if not sents:
            continue
        cards.append({"title": f"From page {page}", "body": "\n".join(f"- {s}" for s in sents[:4]),
                      "page": page, "section": "", "figure_page": page})
        s = sents[0]
        questions.append({"after_card": len(cards) - 1, "qtype": "tf", "prompt": f"The manual states: \"{s}\"",
                          "answer": True, "explanation": f"Page {page} states exactly this.", "page": page})
        if len(sents) >= 3:
            questions.append({"after_card": len(cards) - 1, "qtype": "single", "prompt": f"Which statement appears on page {page}?",
                              "options": [sents[1], "This statement is not in the manual.", "None of these."], "correct": [0],
                              "explanation": f"Page {page}: \"{sents[1]}\"", "page": page})
            tests.append({"qtype": "multi", "prompt": f"Select the statements found on page {page}.",
                          "options": [sents[1], sents[2], "An invented statement."], "correct": [0, 1],
                          "explanation": "Both statements are quoted from the manual.", "page": page})
            tests.append({"qtype": "match", "prompt": "Match each sentence start to its ending.",
                          "pairs": [[x[:25], x[25:60]] for x in sents[:3]], "explanation": "Quoted from the manual.", "page": page})
    return {"cards": cards[:6], "questions": questions[:6], "test_questions": tests[:3]}


def hotspots(fig):
    return {"caption": f"Figure on page {fig['page']} (mock hotspots)",
            "hotspots": [{"label": "Upper region (mock)", "x": 0.1, "y": 0.1, "w": 0.35, "h": 0.3},
                         {"label": "Lower region (mock)", "x": 0.5, "y": 0.6, "w": 0.4, "h": 0.3}]}
