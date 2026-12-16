import json

import pytest

from app import import_course, pipeline
from app.stage1_outline_generator import build_stage1_system
from app.stage2_card_quiz_generator import SYSTEM_PROMPT_STAGE2_CARDS_QUIZZES, build_stage2_prompt


def test_cj4_seed_data_is_importable():
    payload = json.loads(import_course.DEFAULT_INPUT.read_text(encoding="utf-8"))
    totals = import_course.validate_course_data(payload)

    assert len(payload["phases"]) == 6
    assert totals == {"lessons": 42, "cards": 46, "quizzes": 42}
    lesson = payload["phases"][0]["units"][0]["lessons"][0]
    card = import_course._card_data(lesson["cards"][0])
    quiz = import_course._quiz_data(lesson["quizzes"][0])
    assert card["body"].startswith("###")
    assert quiz["qtype"] == "single"
    assert quiz["options"][quiz["correct"][0]] == "17,110 lbs"
    assert import_course._citation("AFM Section 2, Page 2-4")[0] == 2
    assert "verify citation" in import_course._citation("AFM Section 1")[1]


def test_stage1_maps_nested_six_phase_outline_to_pipeline_units():
    phases = [
        {
            "phase_id": 1,
            "phase_name": "Phase 1: Preflight",
            "units": [{
                "unit_name": "General overview",
                "lessons": [{"title": "Aircraft overview", "chunk_ids": ["c1"]}],
            }],
        }
    ]
    result = pipeline.cap_outline({"phases": phases}, 2, {"c1"}, {})

    assert result["units"] == [{
        "phase": pipeline.STAGES[0][0],
        "unit": "General overview",
        "category": "GENERAL",
        "lessons": [{"t": "Aircraft overview", "c": ["c1"]}],
    }]
    prompt = build_stage1_system(pipeline.catalog({}), 12)
    assert "12 lessons in total at most" in prompt
    assert all(f"Phase {n}:" in prompt for n in range(1, 7))


def test_stage2_prompt_is_scoped_to_the_selected_poh_lesson():
    prompt = build_stage2_prompt(
        "Cessna CJ4", "twin jet, pressurized", "Phase 2: Power and Propulsion",
        "Electrical", "DC system", "- (p12) 28 VDC", [12], "[PAGE 12]\n28 VDC system",
    )
    assert "Phase 2: Power and Propulsion" in prompt
    assert "FIGURE PAGES: 12" in prompt
    assert "[PAGE 12]" in prompt
    assert '"cards"' in SYSTEM_PROMPT_STAGE2_CARDS_QUIZZES
    assert "Never use outside knowledge" in SYSTEM_PROMPT_STAGE2_CARDS_QUIZZES


def test_import_rejects_non_six_phase_data():
    with pytest.raises(ValueError, match="Expected six phases"):
        import_course.validate_course_data({"phases": []})
