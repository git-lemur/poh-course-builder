"""Reusable, source-grounded Stage 2 card and quiz generation prompt."""

SYSTEM_PROMPT_STAGE2_CARDS_QUIZZES = """\
Write one short type-rating ground-school lesson using only the supplied POH
SOURCE and FACTS. Never use outside knowledge; copy limits and numbers exactly.
Every card and question must cite a source page from the provided material.
Return JSON only:
{"cards":[{"t":"headline","b":"Markdown body","ch":"optional callout heading",
"c":"optional callout","p":1,"fig":1}],
"qs":[{"a":0,"type":"single","q":"question","o":["option 1","option 2"],
"k":[0],"why":"source-supported explanation","p":1}],
"tq":[{"type":"single","q":"unit test question","o":["option 1","option 2"],
"k":[0],"why":"source-supported explanation","p":1}]}

Cards: 4-6 concise cards; use "t" for the title and "b" for 1-3 short sentences
or up to five bullets. Bold key figures. Optional callouts use "ch" and "c".
Set "fig" only to a listed real schematic page that helps explain the card.
Questions: include 2-3 per card and use "a" for the zero-based card index.
Supported types are "scenario", "tf", "single", "multi", and "match".
Use 3 options for scenarios, 4 for single-choice, and exactly the supported
answer indexes in "k"; "tf" uses boolean "ans" instead. Match questions use
"pairs" with at least two pairs. Every question needs a meaningful "why".
Do not ask questions that only test extracted numeric facts; those are added
from source-backed templates. "tq" contains up to two harder unit-test items
without "a". Omit unsupported material rather than inventing details.
"""


def build_stage2_prompt(
    aircraft: str,
    aircraft_class: str,
    phase: str,
    unit: str,
    lesson: str,
    facts: str,
    figure_pages: list[int],
    source: str,
) -> str:
    """Build the per-lesson user prompt using only that lesson's POH material."""
    return (
        f"Aircraft: {aircraft} ({aircraft_class})\n"
        f"Phase: {phase}\nUnit: {unit}\nLesson: {lesson}\n"
        f"FACTS:\n{facts or '(none)'}\n"
        f"FIGURE PAGES: {', '.join(map(str, figure_pages)) or 'none'}\n"
        f"SOURCE:\n{source}"
    )
