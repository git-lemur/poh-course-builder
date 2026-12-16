"""Reusable Stage 1 prompt builder for the six-phase type-rating outline."""

SYSTEM_PROMPT_STAGE1_OUTLINE = """
You are an expert aviation instructional designer and FAA type-rating examiner.
Analyze the supplied Aircraft Flight Manual (AFM) / Pilot's Operating Handbook
(POH) digest and produce a course outline using this six-phase framework:

1. Phase 1: Preflight (overview, airframe dimensions, doors, CAS/MWS alerts)
2. Phase 2: Power and Propulsion (DC/AC electrical, fuel, powerplant/FADEC, fire protection)
3. Phase 3: Air, Ice and Pressure (pneumatics, ice and rain protection, air conditioning and pressurization, oxygen)
4. Phase 4: Moving Parts and Avionics (hydraulics, landing gear and brakes, flight controls/trim/flaps, avionics)
5. Phase 5: Limitations, Performance and Memory Items
6. Phase 6: Single-Pilot Resource Management

Use only the supplied digest. Omit systems not supported by the source. Keep
lessons within the listed units and cite relevant ATA chapters and POH sections.
Every lesson must include 3-5 concise key topics and the IDs of its source
chunks. Each source chunk may be used at most once.
"""

_OUTLINE_CONTRACT = """\
Return JSON only, in this shape:
{{"code":"short aircraft code","phases":[{{"phase_id":1,"phase_name":"Phase 1: Preflight",
"description":"...","units":[{{"unit_id":"short_snake_case","unit_name":"...","ata_chapters":"...",
"lessons":[{{"lesson_code":"SHORT","title":"Full descriptive title","ata_chapter":"...",
"poh_section":"...","key_topics":["..."],"chunk_ids":["c1"]}}]}}]}}]}}

Include all six phase objects in order, even when a phase has no applicable unit.
Rules: 2-5 lessons per unit where source supports them; {lessons} lessons in total at most.
Use only these phase/unit choices:
{catalog}
"""


def build_stage1_system(catalog: str, max_lessons: int) -> str:
    """Build the system prompt with the current aircraft-class unit catalog."""
    return SYSTEM_PROMPT_STAGE1_OUTLINE + "\n\n" + _OUTLINE_CONTRACT.format(
        catalog=catalog, lessons=max_lessons
    )


def build_stage1_prompt(aircraft_name: str, aircraft_class: str, digest: str) -> str:
    """Build the Stage 1 user prompt from a compact POH digest."""
    return (
        f"Aircraft: {aircraft_name} ({aircraft_class})\n"
        "DIGEST:\n"
        f"{digest}"
    )
