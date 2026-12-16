"""
Stage 1 Course Outline Generator Template for POH Course Builder (AirframeAcademy)

This module provides a universal, 6-Phase Type-Rating curriculum prompt & JSON schema.
It enforces the standardized aircraft type-rating course structure derived from ATA chapters
and POH section mappings while remaining flexible for diverse jet/turboprop/piston aircraft.
"""

import json
from typing import Dict, Any, List

SYSTEM_PROMPT_STAGE1_OUTLINE = """
You are an expert aviation instructional designer and FAA Type Rating examiner.
Your task is to analyze the provided Aircraft Flight Manual (AFM) / Pilot's Operating Handbook (POH)
section outline and generate a complete, structured course outline JSON following the 6-Phase Type-Rating Standard.

### Standard 6-Phase Type-Rating Framework:

1. Phase 1: Preflight (Overview, Airframe Dimensions, Doors, CAS/MWS Alerts)
2. Phase 2: Power and Propulsion (DC/AC Electrical, Fuel, Powerplant/FADEC, Fire Protection)
3. Phase 3: Air, Ice and Pressure (Pneumatics, Ice & Rain Protection, Air Conditioning & Pressurization, Oxygen)
4. Phase 4: Moving Parts and Avionics (Hydraulics, Landing Gear & Brakes, Flight Controls/Trim/Flaps, Avionics Suite/AHRS/AP/TAWS)
5. Phase 5: Limitations, Performance and Memory Items (Section 2 Limitations, Section 4 Performance, Section 3 Emergency Memory Items)
6. Phase 6: Single-Pilot Resource Management (Workload, Automation Levels, Abnormal Decision Making)

### Requirements:
- Use full descriptive titles for each lesson (e.g., "Direct Current (DC) Power Distribution & Battery System"), accompanied by a short 3-5 character code (e.g., "DCPWR").
- Map each lesson to its respective ATA Chapter (if applicable) and POH Section.
- Include 3-5 specific key topics per lesson extracted directly from the manual text.
- If an aircraft does not have a specific system (e.g., no APU or no FADEC), omit that node; if it has unique systems (e.g., Thrust Reversers), add a dedicated node in the appropriate phase.

### Required Output JSON Format:
{
  "course_metadata": {
    "title": "Aircraft Type Rating Course",
    "aircraft_type": "Aircraft Make/Model",
    "model_designation": "Model Number",
    "curriculum_version": "1.0.0",
    "framework": "6-Phase Type-Rating Standard"
  },
  "phases": [
    {
      "phase_id": 1,
      "phase_name": "Phase 1: Preflight",
      "description": "...",
      "units": [
        {
          "unit_id": "general_overview",
          "unit_name": "General Overview & Alerting Systems",
          "ata_chapters": "ATA 05-31",
          "lessons": [
            {
              "lesson_code": "SHORT_CODE",
              "title": "Full Descriptive Lesson Title",
              "ata_chapter": "ATA XX",
              "poh_section": "Section X",
              "key_topics": ["Topic 1", "Topic 2", "Topic 3"]
            }
          ]
        }
      ]
    }
  ]
}
"""

def build_stage1_prompt(aircraft_name: str, poh_toc_markdown: str) -> str:
    """Builds the full prompt for the LLM to generate the Stage 1 Outline JSON."""
    return f"{SYSTEM_PROMPT_STAGE1_OUTLINE}\n\n### Aircraft: {aircraft_name}\n\n### POH Outline / TOC:\n{poh_toc_markdown}"

if __name__ == "__main__":
    print("Stage 1 Course Outline Generator module initialized.")
