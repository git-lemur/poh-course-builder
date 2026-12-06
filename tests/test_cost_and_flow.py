"""Offline unit tests for the cost-aware pipeline helpers (no database, no LLM)."""
import importlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DATABASE_URL", "postgresql://unused@localhost:1/none")

from app import analyze, config, pipeline  # noqa: E402


def _analysis(flags, sections):
    return {"page_count": len(flags), "flags": flags, "chars": [1000] * len(flags), "sections": sections}


def test_parse_ranges_clamps_and_dedupes():
    assert analyze.parse_ranges("1-3, 5;7-6 x 99", 8) == {1, 2, 3, 5, 6, 7}  # 99 is past the end
    assert analyze.parse_ranges("", 10) == set()
    assert analyze.parse_ranges("9-20", 10) == {9, 10}


def test_classify_page():
    seen = set()
    assert analyze.classify_page("", seen) == "b"
    assert analyze.classify_page("THIS PAGE INTENTIONALLY LEFT BLANK", seen) == "b"
    assert analyze.classify_page("TABLE OF CONTENTS\n" + "\n".join(f"Item {i} ........ 7-{i}" for i in range(12)), seen) == "x"
    body = "The fuel system consists of two vented integral tanks. " * 6
    assert analyze.classify_page(body, seen) == "c"
    assert analyze.classify_page(body, seen) == "d"  # exact duplicate


def test_heading_filter_rejects_ocr_debris():
    ok = analyze._heading_ok
    assert ok("Fuel System") and ok("Control Locks") and ok("ELECTRICAL SYSTEM")
    for bad in ("L RELAY -/m--", "Metric I Imperial I U.S. Conversion Charts", "Q)- To Master", "A Caution",
                "Fuel ........ 7-12", "Revision 3", "see page 4"):
        assert not ok(bad), bad


def test_selection_skips_boilerplate_and_enforces_page_cap(monkeypatch):
    flags = "x" + "c" * 9 + "b" + "c" * 9
    secs = [{"id": 0, "title": "A", "page_start": 1, "page_end": 10, "default": True},
            {"id": 1, "title": "B", "page_start": 11, "page_end": 20, "default": False}]
    a = _analysis(flags, secs)
    segs, trunc = analyze.selected_segments(a, None)  # default selection = section A only
    assert [t for t, _ in segs] == ["A"] and segs[0][1] == list(range(2, 11)) and trunc == 0
    segs, _ = analyze.selected_segments(a, {"sections": [], "ranges": "11-13"})
    assert segs == [("B", [12, 13])]  # page 11 is blank
    monkeypatch.setattr(config, "MAX_PAGES_PER_JOB", 5)
    segs, trunc = analyze.selected_segments(a, {"sections": [0, 1]})
    assert sum(len(p) for _, p in segs) == 5 and trunc == 13


def test_estimate_counts_cache_and_beats_legacy():
    flags = "c" * 100
    a = _analysis(flags, [{"id": 0, "title": "A", "page_start": 1, "page_end": 100, "default": True}])
    e = analyze.estimate(a, None)
    e2 = analyze.estimate(a, None, cached_lessons=e["lessons"])
    assert e["selected_pages"] == 100 and e["calls"]["cheap"] == e["lessons"] > 0
    assert e2["calls"]["cheap"] == 0 and e2["tokens"]["cheap_in"] == 0
    assert e["calls"]["author"] == 1 + (e["lessons"] if config.REVIEW_PASS else 0)  # strong model: outline only
    assert e["total_tokens"] < e["legacy_tokens"]


def test_cap_plan_limits_lessons_and_drops_unknown_chunks():
    plan = {"groups": [{"title": "Preflight", "units": [{"title": "U", "lessons": [
        {"title": "L1", "chunks": ["c1", "zz"]}, {"title": "L2", "chunks": ["c1"]}, {"title": "L3", "chunks": ["c2"]},
        {"title": "L4", "chunks": ["c3"]}]}]}, "junk"]}
    out = pipeline._cap_plan(plan, 2, {"c1", "c2", "c3"})
    lessons = out["groups"][0]["units"][0]["lessons"]
    assert [l["chunks"] for l in lessons] == [["c1"], ["c2"]]  # L2 reused c1 -> dropped; cap 2


def test_fallback_plan_follows_teaching_flow():
    chunks = [{"id": f"c{i}", "pages": [i], "section": s, "topic": t} for i, (s, t) in enumerate(
        [("Emergency", "emergency_procedures"), ("Fuel", "fuel"), ("General", "general"), ("Engine", "powerplant")], 1)]
    plan = pipeline.fallback_plan_chunks(chunks, 10)
    order = [u["phase"] for u in plan["units"]]
    stage = [next(i for i, s in enumerate(pipeline.STAGES) if s[0] == p) for p in order]
    assert stage == sorted(stage) and order[0] == pipeline.STAGES[0][0]
    assert order[-1] == pipeline.STAGES[pipeline.TOPIC_STAGE["emergency_procedures"]][0]
    assert [u["unit"] for u in plan["units"]][:3] == ["General", "Fuel", "Powerplant"]


def test_normalize_question_types():
    n = 50
    nq = pipeline.normalize_question
    assert nq({"qtype": "tf", "prompt": "p", "answer": False, "explanation": "e", "page": 3}, n)["correct"] == [1]
    assert nq({"qtype": "single", "prompt": "p", "options": ["a", "b"], "correct": [0, 1], "explanation": "e", "page": 3}, n) is None
    assert nq({"qtype": "multi", "prompt": "p", "options": ["a", "b", "c"], "correct": [0, 2], "explanation": "e", "page": 3}, n)
    assert nq({"qtype": "scenario", "prompt": "What do you do?", "options": ["a", "b"], "correct": [1], "explanation": "e",
               "page": 3, "scenario": {"facts": [["Phase", "Cruise"]], "situation": "s"}}, n)["scenario"]["facts"] == [["Phase", "Cruise"]]
    assert nq({"qtype": "match", "prompt": "p", "pairs": [["a", "1"], ["b", "2"]], "explanation": "e", "page": 3}, n)
    assert nq({"qtype": "tf", "prompt": "p", "answer": True, "explanation": "e", "page": 99}, n) is None  # bad citation


def test_version_is_v0_counter(monkeypatch):
    from app import version
    monkeypatch.setenv("APP_VERSION", "0.2.0")
    assert importlib.reload(version).VERSION == "v0.2.0"
    monkeypatch.setenv("APP_VERSION", "fb6e705")
    assert importlib.reload(version).VERSION == "v0.0.0"  # a hash is never shown as the version
    monkeypatch.delenv("APP_VERSION")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    assert importlib.reload(version).VERSION == "v" + open(os.path.join(root, "VERSION")).read().strip()
