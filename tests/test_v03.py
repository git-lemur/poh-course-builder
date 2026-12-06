import os
import sys

os.environ.setdefault("DATABASE_URL", "postgresql://x@localhost:1/x")
os.environ.setdefault("MOCK_LLM", "true")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import pytest  # noqa: E402

from app import analyze, config, convert, facts, pipeline  # noqa: E402
import synth_poh  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    for name, sub in (("DATA_DIR", ""), ("CACHE_DIR", "cache"), ("DOCS_DIR", "docs"), ("FIG_DIR", "fig")):
        if hasattr(config, name):
            d = tmp_path / sub
            d.mkdir(exist_ok=True)
            monkeypatch.setattr(config, name, str(d))
    monkeypatch.setattr(config, "CONVERTER", "auto", raising=False)
    return tmp_path


def _analyze(tmp_path, variant):
    p = str(tmp_path / f"{variant}.pdf")
    synth_poh.build(p, variant=variant)
    return analyze.analyze(p)


def test_docling_absent_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(convert, "docling_available", lambda: False)
    a, pages = _analyze(tmp_path, "bookmarks")
    assert a["converter"] == "pymupdf"
    assert len(pages) == a["page_count"]


@pytest.mark.parametrize("variant,method", [("bookmarks", "bookmarks"), ("gama", "gama")])
def test_split_methods(tmp_path, monkeypatch, variant, method):
    monkeypatch.setattr(convert, "docling_available", lambda: False)
    a, _ = _analyze(tmp_path, variant)
    assert a["split_method"] == method
    assert len(a["sections"]) >= 2


def test_split_size_when_no_structure():
    raw = ["plain text page %d " % i * 20 for i in range(40)]

    class Doc:
        def get_toc(self):
            return []

        def __iter__(self):
            return iter([])

    import types
    analyze_font = analyze.font_headings
    try:
        analyze.font_headings = lambda doc: []
        secs, method = analyze.split_sections(Doc(), raw, raw, None)
    finally:
        analyze.font_headings = analyze_font
    assert method == "size" and secs and secs[-1]["page_end"] == 40
    assert types


def test_facts_and_templates(tmp_path, monkeypatch):
    monkeypatch.setattr(convert, "docling_available", lambda: False)
    a, _ = _analyze(tmp_path, "bookmarks")
    by = {f["key"]: f for f in a["facts"]}
    nums = {f["num"] for f in a["facts"]}
    assert {175, 3100, 87} <= nums, sorted(nums)
    assert all(f["page"] >= 1 and "section" in f for f in a["facts"])
    qs = facts.template_questions(a["facts"])
    assert qs and all(q["origin"] == "template" for q in qs)
    vals = {str(f["value"]) for f in by.values()}
    for q in qs:
        if q["qtype"] == "single":
            right = q["options"][q["correct"][0]]
            assert any(v in right or right in v for v in vals) or any(str(int(f["num"])) in right for f in by.values())
    k = a["aircraft_class"]
    assert k["engine"] == "piston" and k.get("fuel_injected") and not k.get("pressurized")
    titles = " ".join(str(u) for u in pipeline.catalog(k))
    assert "Pneumatic" not in titles and "Pressuriz" not in titles


def _q(qtype, after=0):
    base = {"qtype": qtype, "prompt": "P?", "explanation": "Why", "page": 1, "after": after, "options": ["a", "b", "c", "d"],
            "correct": [1]}
    if qtype == "multi":
        base.update(options=list("abcdef"), correct=[0, 2])
    if qtype == "tf":
        base.update(options=["True", "False"], correct=[0])
    if qtype == "scenario":
        base.update(options=["x - r", "y - r", "z - r"], correct=[2], title="Engine fire", chips=["Climb"], situation="S")
    if qtype == "match":
        base.update(pairs=[["a", "1"], ["b", "2"], ["c", "3"], ["d", "4"]], options=None, correct=None)
    return base


def test_assemble_every_type_and_review():
    cards = [{"title": f"C{i}", "body": "**175 KIAS**", "callout_heading": "Key", "callout": "x", "page": 1} for i in range(3)]
    qs = [_q("scenario", 0), _q("tf", 0), _q("single", 1), _q("multi", 1), _q("match", 2)]
    seq = pipeline.assemble_lesson(cards, qs, [], None, config.MAX_CARDS_PER_LESSON)
    types = {d["qtype"] for t, d, _ in seq if t == "question"}
    assert {"scenario", "tf", "single", "multi", "match"} <= types
    assert seq[-1][2] == "review" and seq[-1][1]["review"]
    r = seq[-1][1]
    assert r["options"] != qs[0]["options"] and r["options"][r["correct"][0]] == qs[0]["options"][2]
    assert len(seq) <= config.MAX_CARDS_PER_LESSON


def test_budget_cap():
    u = pipeline.Usage(budget=100)
    u.add("lesson", "cheap", 60, 20)
    with pytest.raises(pipeline.BudgetExceeded):
        u.check(30, 10)


def test_content_hash_cache_key_stable():
    a = pipeline.content_hash("section A", "facts")
    assert a == pipeline.content_hash("section A", "facts") != pipeline.content_hash("section B", "facts")
