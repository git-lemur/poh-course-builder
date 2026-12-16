"""Import a six-phase course JSON file as a draft course."""
import argparse
import hashlib
import json
import re
from pathlib import Path

import psycopg2.extras

from . import db

DEFAULT_INPUT = Path(__file__).resolve().parent.parent / "update-inputs" / "cj4_full_course.json"
PAGE_RE = re.compile(r"\bpages?\s+(\d+)\b", re.IGNORECASE)
CODE_RE = re.compile(r"\bCJ\d+[A-Z]?\b", re.IGNORECASE)


def validate_course_data(payload):
    """Validate the nested phase/unit/lesson shape before opening a database transaction."""
    if not isinstance(payload, dict) or not isinstance(payload.get("phases"), list):
        raise ValueError("Course JSON must contain a phases array")
    if len(payload["phases"]) != 6:
        raise ValueError(f"Expected six phases; found {len(payload['phases'])}")
    lessons = cards = quizzes = 0
    for phase_number, phase in enumerate(payload["phases"], 1):
        if not isinstance(phase, dict) or not isinstance(phase.get("units"), list):
            raise ValueError(f"Phase {phase_number} must contain a units array")
        for unit in phase["units"]:
            if not isinstance(unit, dict) or not isinstance(unit.get("lessons"), list):
                raise ValueError(f"Every unit in phase {phase_number} must contain a lessons array")
            for lesson in unit["lessons"]:
                if not isinstance(lesson, dict) or not str(lesson.get("title") or "").strip():
                    raise ValueError(f"Every lesson in phase {phase_number} must have a title")
                if not isinstance(lesson.get("cards"), list) or not isinstance(lesson.get("quizzes"), list):
                    raise ValueError(f"Lesson '{lesson.get('title')}' must contain cards and quizzes arrays")
                if any(not isinstance(item, dict) for item in lesson["cards"] + lesson["quizzes"]):
                    raise ValueError(f"Lesson '{lesson.get('title')}' contains an invalid card or quiz")
                lessons += 1
                cards += len(lesson["cards"])
                quizzes += len(lesson["quizzes"])
    if not lessons or not cards or not quizzes:
        raise ValueError("Course JSON must contain at least one lesson, card, and quiz")
    return {"lessons": lessons, "cards": cards, "quizzes": quizzes}


def _citation(reference):
    reference = str(reference or "").strip()
    match = PAGE_RE.search(reference)
    if match:
        return int(match.group(1)), reference
    note = "page not specified; verify citation"
    return 1, f"{reference} ({note})" if reference else note


def _card_data(card):
    body = str(card.get("content_markdown") or "").strip()
    if not body:
        raise ValueError(f"Card '{card.get('card_id', '')}' has no content_markdown")
    return {
        "title": str(card.get("title") or "Lesson card").strip(),
        "body": body,
        "highlights": [str(item) for item in (card.get("key_takeaways") or []) if str(item).strip()],
        "callout": "",
        "callout_heading": "",
        "poh_reference": str(card.get("poh_reference") or ""),
        "draft_status": bool(card.get("draft_status", True)),
    }


def _quiz_data(quiz):
    if str(quiz.get("question_type") or "").upper() != "MULTIPLE_CHOICE":
        raise ValueError(f"Unsupported quiz type: {quiz.get('question_type')!r}")
    options = [str(option).strip() for option in (quiz.get("options") or [])]
    answer = str(quiz.get("correct_answer") or "").strip()
    matches = [index for index, option in enumerate(options) if option.casefold() == answer.casefold()]
    if len(options) < 2 or len(matches) != 1:
        raise ValueError(f"Quiz '{quiz.get('quiz_id', '')}' has an invalid correct answer or options")
    prompt = str(quiz.get("question") or "").strip()
    explanation = str(quiz.get("explanation") or "").strip()
    if not prompt or not explanation:
        raise ValueError(f"Quiz '{quiz.get('quiz_id', '')}' needs a question and explanation")
    return {
        "qtype": "single",
        "prompt": prompt,
        "options": options,
        "correct": matches,
        "explanation": explanation,
        "poh_reference": str(quiz.get("poh_reference") or ""),
        "draft_status": bool(quiz.get("draft_status", True)),
    }


def import_course(payload, source_sha256, source_name):
    """Create the imported course once; re-importing identical JSON returns its existing ID."""
    totals = validate_course_data(payload)
    aircraft = str(payload.get("aircraft_type") or "Imported aircraft course").strip()
    code = CODE_RE.search(aircraft)
    make = "Cessna" if "cessna" in aircraft.casefold() else aircraft.split()[0]
    variant_match = re.search(r"\(([^()]*)\)", aircraft)
    variant = variant_match.group(1) if variant_match else ""
    base_name = aircraft[:variant_match.start()].strip() if variant_match else aircraft
    model = base_name[len(make):].strip() if base_name.startswith(make) else base_name
    model = model or aircraft
    provenance = {
        "seed_sha256": source_sha256,
        "seed_source": source_name,
        "total_phases": len(payload["phases"]),
        **totals,
    }
    with db.conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [source_sha256])
        cur.execute("SELECT id FROM courses WHERE outline->>'seed_sha256'=%s ORDER BY id LIMIT 1", [source_sha256])
        existing = cur.fetchone()
        if existing:
            return existing[0], False
        cur.execute(
            """INSERT INTO courses(make,model,variant,short_code,title,status,outline)
               VALUES (%s,%s,%s,%s,%s,'draft',%s) RETURNING id""",
            [make, model, variant, code.group(0).upper() if code else "", aircraft,
             psycopg2.extras.Json(provenance)],
        )
        course_id = cur.fetchone()[0]
        for phase_position, phase in enumerate(payload["phases"]):
            phase_name = str(phase.get("phase_name") or f"Phase {phase_position + 1}")
            description = str(phase.get("description") or "")
            for unit_position, unit in enumerate(phase["units"]):
                unit_title = str(unit.get("unit_name") or "Course unit").strip()
                cur.execute(
                    """INSERT INTO units(course_id,position,title,category,description,group_title)
                       VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
                    [course_id, phase_position * 100 + unit_position,
                     unit_title, str(unit.get("ata_chapters") or ""), description, phase_name],
                )
                unit_id = cur.fetchone()[0]
                for lesson_position, lesson in enumerate(unit["lessons"]):
                    cards = lesson["cards"]
                    quizzes = lesson["quizzes"]
                    refs = [str(item.get("poh_reference") or "") for item in [*cards, *quizzes]]
                    pages = [_citation(reference)[0] for reference in refs]
                    source = {
                        "imported": True,
                        "lesson_code": str(lesson.get("lesson_code") or ""),
                        "ata_chapter": str(lesson.get("ata_chapter") or ""),
                        "poh_section": str(lesson.get("poh_section") or ""),
                        "key_topics": lesson.get("key_topics") or [],
                    }
                    cur.execute(
                        """INSERT INTO lessons(unit_id,position,title,kind,page_start,page_end,gen_state,source)
                           VALUES (%s,%s,%s,'lesson',%s,%s,'generated',%s) RETURNING id""",
                        [unit_id, lesson_position, str(lesson["title"]).strip(),
                         min(pages) if pages else 1, max(pages) if pages else 1,
                         psycopg2.extras.Json(source)],
                    )
                    lesson_id = cur.fetchone()[0]
                    position = 0
                    for card in cards:
                        data = _card_data(card)
                        page, section = _citation(data["poh_reference"])
                        cur.execute(
                            """INSERT INTO steps(lesson_id,position,type,data,source_page,source_section,origin)
                               VALUES (%s,%s,'card',%s,%s,%s,'import')""",
                            [lesson_id, position, psycopg2.extras.Json(data), page, section],
                        )
                        position += 1
                    for quiz in quizzes:
                        data = _quiz_data(quiz)
                        page, section = _citation(data["poh_reference"])
                        cur.execute(
                            """INSERT INTO steps(lesson_id,position,type,qtype,data,source_page,source_section,origin)
                               VALUES (%s,%s,'question',%s,%s,%s,%s,'import')""",
                            [lesson_id, position, data["qtype"], psycopg2.extras.Json(data), page, section],
                        )
                        position += 1
    return course_id, True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path, default=DEFAULT_INPUT,
                        help=f"course JSON file (default: {DEFAULT_INPUT})")
    args = parser.parse_args(argv)
    raw = args.input.read_bytes()
    payload = json.loads(raw)
    db.migrate()
    course_id, created = import_course(payload, hashlib.sha256(raw).hexdigest(), args.input.name)
    state = "Imported draft" if created else "Already imported"
    totals = validate_course_data(payload)
    print(f"{state} course {course_id}: {payload.get('aircraft_type', 'course')} "
          f"({totals['lessons']} lessons, {totals['cards']} cards, {totals['quizzes']} quizzes)")


if __name__ == "__main__":
    main()
