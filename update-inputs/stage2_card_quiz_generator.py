import json
import os
import shutil

def generate_cj4_stage2_cards_and_quizzes():
    outline_path = "/workspace/artifacts/cj4_course_outline.json"
    if not os.path.exists(outline_path):
        outline_path = "/workspace/scratch/cj4_outline/cj4_course_outline.json"

    with open(outline_path, "r", encoding="utf-8") as f:
        outline = json.load(f)

    # Load rich lesson cards and quizzes for CJ4
    cj4_lesson_data = {
        "CJ4": {
            "cards": [
                {
                    "card_id": "CJ4_CARD_1",
                    "card_type": "CONCEPT_OVERVIEW",
                    "title": "CJ4 Model 525C Aircraft Architecture",
                    "content_markdown": "### General Specifications\n- **Type**: Model 525C twin-turbofan light corporate jet.\n- **Engines**: Two Williams International FJ44-4A turbofans (3,621 lbs thrust each at sea level).\n- **Ceiling**: Maximum operating altitude FL450 (45,000 ft).\n- **Dimensions**: Wingspan 50 ft 10 in, Length 53 ft 4 in, Height 15 ft 5 in.\n- **Avionics**: Collins Pro Line 21 integrated 4-display avionics suite.",
                    "key_takeaways": ["FL450 Maximum Operating Altitude", "3,621 lbs thrust per engine", "Collins Pro Line 21 Suite"],
                    "poh_reference": "AFM Section 1 (General), Pages 1-3 to 1-8",
                    "draft_status": True
                },
                {
                    "card_id": "CJ4_CARD_2",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Maximum Weight Limits",
                    "content_markdown": "### Certified Weight Thresholds\n- **Max Ramp Weight**: 17,230 lbs\n- **Max Takeoff Weight (MTOW)**: 17,110 lbs\n- **Max Landing Weight (MLW)**: 15,660 lbs\n- **Max Zero Fuel Weight (MZFW)**: 12,500 lbs\n- **Max Nose Baggage Capacity**: 400 lbs\n- **Max Aft Baggage Capacity**: 1,000 lbs",
                    "key_takeaways": ["17,110 lbs MTOW", "15,660 lbs MLW", "12,500 lbs MZFW"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-4",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "CJ4_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the Maximum Certificated Takeoff Weight (MTOW) for the Citation CJ4 (Model 525C)?",
                    "options": ["16,800 lbs", "17,110 lbs", "17,230 lbs", "15,660 lbs"],
                    "correct_answer": "17,110 lbs",
                    "explanation": "17,110 lbs is the Maximum Takeoff Weight. 17,230 lbs is Max Ramp Weight, and 15,660 lbs is Max Landing Weight.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-4",
                    "draft_status": True
                }
            ]
        },
        "DOORS": {
            "cards": [
                {
                    "card_id": "DOORS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Cabin Entry Door & Locking Mechanism",
                    "content_markdown": "### Entry Door Security\n- **Location**: Left forward fuselage.\n- **Locking System**: 12 locking pins actuated by inside/outside handles.\n- **Visual Inspection**: Inspection ports allow verification of locking pin engagement.\n- **CAS Alert**: Red `DOOR CABIN ENTRY` message indicates unlatched/unlocked condition in flight or on ground.",
                    "key_takeaways": ["12 mechanical locking pins", "Visual pin alignment inspection ports", "Red DOOR CABIN ENTRY alert"],
                    "poh_reference": "AFM Section 1 & Section 3, ATA 52-10",
                    "draft_status": True
                },
                {
                    "card_id": "DOORS_CARD_2",
                    "card_type": "EMERGENCY_PROCEDURE",
                    "title": "Emergency Exit Door Operation",
                    "content_markdown": "### Right Emergency Exit Plug Door\n- **Location**: Right side of cabin over the wing.\n- **Type**: Inward-opening plug door.\n- **Operation**: Pull handle down, pivot door inward, and stow on cabin seats.\n- **Security Lock**: Red lock pin removed prior to taxi; door latch microswitch connected to CAS.",
                    "key_takeaways": ["Plug door design sealed by cabin pressure", "Inward opening", "Pin removed prior to flight"],
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-45",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "DOORS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What CAS illumination occurs if any cabin entry door locking pin disengages during flight?",
                    "options": ["Amber CABIN DOOR UNLOCKED", "Red DOOR CABIN ENTRY", "White DOOR ENTRY DISENGAGED", "Amber DOOR ENTRY LATCH"],
                    "correct_answer": "Red DOOR CABIN ENTRY",
                    "explanation": "A red DOOR CABIN ENTRY Master Warning CAS message illuminates if the cabin door locks disengage.",
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-12",
                    "draft_status": True
                }
            ]
        },
        "CAS": {
            "cards": [
                {
                    "card_id": "CAS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Crew Alerting System (CAS) Logic & Priority",
                    "content_markdown": "### Alert Color Coding & MWS\n- **RED (Warning)**: Immediate crew action required. Accompanied by flashing MASTER WARNING lights & triple chime.\n- **AMBER (Caution)**: Immediate crew awareness & future action. Flashing MASTER CAUTION lights & single chime.\n- **CYAN (Advisory)**: Crew awareness required.\n- **WHITE (Status)**: System status notification.\n- **Master Reset**: Pushing either MASTER WARNING / CAUTION switchlight resets the flashing light and re-arms circuit.",
                    "key_takeaways": ["Red = Warning (Triple Chime)", "Amber = Caution (Single Chime)", "Master switchlight resets & re-arms"],
                    "poh_reference": "AFM Section 1, ATA 31-50",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "CAS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What audio alert accompanies a Red Warning CAS message in the CJ4?",
                    "options": ["Continuous horn", "Single chime", "Triple chime", "Voice synthetic alert"],
                    "correct_answer": "Triple chime",
                    "explanation": "Red Warning CAS messages generate a triple chime audio tone along with flashing MASTER WARNING switchlights.",
                    "poh_reference": "AFM Section 1 (Description), Page 1-15",
                    "draft_status": True
                }
            ]
        },

        # PHASE 2
        "DCPWR": {
            "cards": [
                {
                    "card_id": "DCPWR_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Direct Current Architecture & Battery",
                    "content_markdown": "### DC Generation & Storage\n- **Nominal Voltage**: 28 VDC.\n- **Starter-Generators**: Two 300A engine-driven generators.\n- **Battery**: 24 VDC 44 Ah Nickel-Cadmium or Lead-Acid main battery.\n- **Ground Power**: 28 VDC GPU receptacle on left aft fuselage; GPU relay protects against reverse polarity.",
                    "key_takeaways": ["28 VDC nominal", "2x 300A starter-generators", "24V 44Ah main battery"],
                    "poh_reference": "AFM Section 1, ATA 24-10",
                    "draft_status": True
                },
                {
                    "card_id": "DCPWR_CARD_2",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Electrical Load & Battery Limits",
                    "content_markdown": "### Generator Load Redlines\n- **Max Continuous Generator Load (Ground/Flight)**: 300 Amps per generator.\n- **Battery Temperature Warning**: Red `BATT OVERTEMP` (>145°F / 63°C) requires immediate BATT switch OFF.\n- **Max Battery Cycle Limit**: 3 engine start attempts per hour.",
                    "key_takeaways": ["300A continuous limit per generator", "BATT OVERTEMP >145°F -> BATT OFF", "3 starts per hour"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-14",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "DCPWR_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What action is immediately required if the red BATT OVERTEMP CAS light illuminates?",
                    "options": ["Land at nearest suitable airport within 30 min", "Turn BATT switch to OFF", "Turn both Generator switches to OFF", "Extend speedbrakes and initiate emergency descent"],
                    "correct_answer": "Turn BATT switch to OFF",
                    "explanation": "Illumination of red BATT OVERTEMP indicates battery thermal runaway (>145°F). Memory item requires setting BATT switch to OFF immediately.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-3",
                    "draft_status": True
                }
            ]
        },
        "ACPWR": {
            "cards": [
                {
                    "card_id": "ACPWR_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Alternating Current & Windshield Heat",
                    "content_markdown": "### AC Generation\n- **Engine Alternators**: Dedicated engine-driven AC alternators supply high-voltage AC for electric anti-ice systems.\n- **Static Inverters**: Convert 28 VDC to 115 VAC 60Hz for cabin power outlets and avionics sub-components.",
                    "key_takeaways": ["Engine AC alternators power windshield anti-ice", "Static inverter powers cabin 115VAC outlets"],
                    "poh_reference": "AFM Section 1, ATA 24-20",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "ACPWR_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What primary system is powered by the engine-driven AC alternators in the CJ4?",
                    "options": ["Avionics cooling fans", "Windshield anti-ice anti-fog heating elements", "Main hydraulic pump", "Cabin 115V AC outlets"],
                    "correct_answer": "Windshield anti-ice anti-fog heating elements",
                    "explanation": "High-voltage AC generated by dedicated engine alternators powers the left and right windshield electrical anti-ice grids.",
                    "poh_reference": "AFM Section 1, ATA 30-20",
                    "draft_status": True
                }
            ]
        },
        "EMBUS": {
            "cards": [
                {
                    "card_id": "EMBUS_CARD_1",
                    "card_type": "EMERGENCY_PROCEDURE",
                    "title": "Emergency Bus Power & Standby Flight Display",
                    "content_markdown": "### Dual Generator Failure Operations\n- **Switch Position**: Selecting `EMER` on power switch connects battery directly to Emergency Bus.\n- **Battery Endurance**: Provides a minimum of 30 minutes of emergency electrical power.\n- **Powered Equipment**: Pilot's PFD/FMS, Standby Flight Display (SFD), COMM 1, NAV 1, engine instruments, cockpit emergency lights.",
                    "key_takeaways": ["30-minute battery endurance on EMER BUS", "Powers SFD, PFD 1, COMM 1, NAV 1", "Disconnects main non-essential buses"],
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-18",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "EMBUS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What minimum electrical endurance is guaranteed when running on the Emergency Bus powered solely by a fully charged battery?",
                    "options": ["15 minutes", "30 minutes", "45 minutes", "60 minutes"],
                    "correct_answer": "30 minutes",
                    "explanation": "The main battery is certified to supply a minimum of 30 minutes of emergency power to essential flight equipment on the Emergency Bus.",
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-18",
                    "draft_status": True
                }
            ]
        },
        "ELFAL": {
            "cards": [
                {
                    "card_id": "ELFAL_CARD_1",
                    "card_type": "ABNORMAL_PROCEDURE",
                    "title": "Generator Failure & DC Bus Isolation",
                    "content_markdown": "### Single / Dual Generator Loss\n- **Single Generator Failure**: Remaining generator automatically assumes full electrical load up to 300A limit. Non-essential load shed automatically if load exceeds limit.\n- **Dual Generator Failure**: Master Warning `GEN OFF L-R` illuminates. Switch power source to `EMER`, shed load, and land at nearest suitable airport.",
                    "key_takeaways": ["Single GEN fail: non-essential load shed", "Dual GEN fail: switch to EMER bus immediately"],
                    "poh_reference": "AFM Section 3, Page 3-19",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "ELFAL_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "If both generators fail in flight, what is the first action specified by the Abnormal/Emergency checklist?",
                    "options": ["Attempt generator resets three times", "Position Power Switch to EMER", "Deploy Emergency Descent Mode", "Turn Off Avionics Master"],
                    "correct_answer": "Position Power Switch to EMER",
                    "explanation": "Selecting EMER isolates the Emergency Bus to preserve battery capacity for at least 30 minutes of flight.",
                    "poh_reference": "AFM Section 3, Page 3-19",
                    "draft_status": True
                }
            ]
        },
        "FUEL1": {
            "cards": [
                {
                    "card_id": "FUEL1_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Fuel Tankage & Capacity",
                    "content_markdown": "### Storage & Refueling\n- **Tanks**: Integral wing tanks (Left & Right).\n- **Total Usable Fuel**: 5,828 lbs (870 US Gallons) at standard fuel density (6.7 lb/gal).\n- **Refueling Systems**: Single-Point Pressure Refueling/Defueling panel (right wing root) and overwing gravity caps.\n- **Pressure Refueling Max**: 55 PSI refueling pressure limit.",
                    "key_takeaways": ["5,828 lbs total usable fuel", "Single-point pressure refueling & gravity ports", "55 PSI pressure refueling limit"],
                    "poh_reference": "AFM Section 1 & Section 2, ATA 28-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "FUEL1_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the total usable fuel capacity of the Citation CJ4 in pounds?",
                    "options": ["4,800 lbs", "5,400 lbs", "5,828 lbs", "6,200 lbs"],
                    "correct_answer": "5,828 lbs",
                    "explanation": "The CJ4 integral wing tanks hold a total usable fuel capacity of 5,828 lbs (870 gallons).",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-10",
                    "draft_status": True
                }
            ]
        },
        "FUEL2": {
            "cards": [
                {
                    "card_id": "FUEL2_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Fuel Crossfeed & Boost Pump Operation",
                    "content_markdown": "### Fuel Feed Architecture\n- **Primary Pumps**: Engine-driven high-pressure fuel pumps fed by primary ejector pumps.\n- **Electric Boost Pumps**: Used for engine starting, crossfeed, and backup if low fuel pressure is detected (<5 PSI).\n- **Crossfeed (`FUEL XFLOW`)**: Connects left/right fuel systems. Opens crossfeed valve and turns on boost pump on supply side to feed both engines or balance fuel imbalance.",
                    "key_takeaways": ["Primary ejector pumps + electric boost pumps", "Auto boost pump activation on low pressure (<5 PSI)", "Crossfeed feeds both engines from selected tank"],
                    "poh_reference": "AFM Section 1, ATA 28-20",
                    "draft_status": True
                },
                {
                    "card_id": "FUEL2_CARD_2",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Fuel Imbalance Limitations",
                    "content_markdown": "### Imbalance Limits\n- **Max Fuel Imbalance (Normal Operations)**: 200 lbs\n- **Max Fuel Imbalance (Emergency / Asymmetric)**: 600 lbs\n- **Takeoff Requirement**: Boost pumps must be in `AUTO` position for takeoff and landing.",
                    "key_takeaways": ["200 lbs normal imbalance limit", "600 lbs maximum emergency imbalance", "Boost pumps in AUTO for takeoff/landing"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-11",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "FUEL2_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum allowable wing fuel imbalance for normal flight operations in the CJ4?",
                    "options": ["100 lbs", "200 lbs", "400 lbs", "600 lbs"],
                    "correct_answer": "200 lbs",
                    "explanation": "Normal operations mandate a maximum fuel imbalance of 200 lbs between left and right wing tanks. 600 lbs is allowable under emergency conditions.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-11",
                    "draft_status": True
                }
            ]
        },
        "FADEC": {
            "cards": [
                {
                    "card_id": "FADEC_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Williams FJ44-4A Turbofan & Dual FADEC Control",
                    "content_markdown": "### Engine & FADEC Architecture\n- **Turbofan**: Williams FJ44-4A twin-spool turbofan engine with medium-bypass ratio.\n- **Thrust Rating**: 3,621 lbs static thrust at sea level (ISA).\n- **FADEC Control**: Full Authority Digital Engine Control system per engine featuring Channel A and Channel B redundancy.\n- **Throttle Detents**: `OFF`, `IDLE`, `CRU` (Cruise), `CLB` (Climb), `TO` (Takeoff).",
                    "key_takeaways": ["3,621 lbs thrust per engine", "Dual-channel FADEC control", "Fixed detents: OFF, IDLE, CRU, CLB, TO"],
                    "poh_reference": "AFM Section 1, ATA 71-00",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "FADEC_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "Which throttle detent sets takeoff thrust governed automatically by the FADEC based on ambient air temperature and altitude?",
                    "options": ["MAX THRUST", "TO (Takeoff)", "MCT (Max Continuous)", "CLB"],
                    "correct_answer": "TO (Takeoff)",
                    "explanation": "Placing the throttles in the TO detent commands the FADEC to calculate and deliver maximum rated takeoff thrust.",
                    "poh_reference": "AFM Section 1 & 2, ATA 76-10",
                    "draft_status": True
                }
            ]
        },
        "IGNIT": {
            "cards": [
                {
                    "card_id": "IGNIT_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Engine Ignition & Auto-Ignition Logic",
                    "content_markdown": "### Ignition Control\n- **Modes**: `ON`, `AUTO`, `OFF`.\n- **Auto Ignition Trigger**: FADEC automatically activates dual igniters during engine start sequence, or when stall warning / AOA trigger threshold is activated, or when flameout is detected.\n- **Manual ON Requirement**: Required for landing on contaminated runways, flight in heavy precipitation, or severe turbulence.",
                    "key_takeaways": ["Auto-ignition on start, stall warning, flameout", "Manual ON required in heavy rain/severe turbulence"],
                    "poh_reference": "AFM Section 1, ATA 74-00",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "IGNIT_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "When must engine ignition switches be manually selected to ON in the CJ4?",
                    "options": ["During all descents above FL300", "Flight through heavy rain, severe turbulence, or contaminated runway landings", "When operating on single generator power", "Whenever anti-ice systems are turned OFF"],
                    "correct_answer": "Flight through heavy rain, severe turbulence, or contaminated runway landings",
                    "explanation": "Manual ON ignition selection prevents flameout during heavy precipitation, severe turbulence, or contaminated runway operations.",
                    "poh_reference": "AFM Section 2 (Limitations) & Section 4 (Normal)",
                    "draft_status": True
                }
            ]
        },
        "OIL": {
            "cards": [
                {
                    "card_id": "OIL_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Engine Lubrication System & Monitoring",
                    "content_markdown": "### Oil Capacity & Limits\n- **Total Capacity**: 5.5 US Quarts per engine.\n- **Sight Gauge**: Checked visually on aft engine cowl within 15-30 minutes after shutdown.\n- **Pressure Redlines**: Minimum idle pressure 25 PSI, Normal operating range 45 to 135 PSI, Max cold oil pressure 145 PSI.\n- **Temperature Limit**: Max oil temp 149°C.",
                    "key_takeaways": ["5.5 qt total oil capacity per engine", "Normal oil pressure: 45-135 PSI", "Max oil temp 149°C"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-8",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "OIL_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the normal operating oil pressure range for the Williams FJ44-4A engine in flight?",
                    "options": ["25 to 60 PSI", "45 to 135 PSI", "60 to 160 PSI", "100 to 200 PSI"],
                    "correct_answer": "45 to 135 PSI",
                    "explanation": "Normal operating oil pressure range is 45 to 135 PSI. Below 25 PSI triggers a red OIL PRESS LOW CAS warning.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-8",
                    "draft_status": True
                }
            ]
        },
        "FIRE": {
            "cards": [
                {
                    "card_id": "FIRE_CARD_1",
                    "card_type": "EMERGENCY_PROCEDURE",
                    "title": "Engine Fire Detection & Extinguishing",
                    "content_markdown": "### Fire Detection & Suppression\n- **Detection**: Dual continuous loop fire detection element in each engine nacelle.\n- **Visual Alerts**: Engine Fire Switchlight (`ENG FIRE L` or `ENG FIRE R`) illuminates bright red.\n- **Fire Switchlight Push Actions**: Closes fuel shutoff valve, hydraulic shutoff valve, bleed air shutoff valve, and arms fire extinguisher bottles.\n- **Extinguishing**: Two fire extinguisher bottles loaded with Halon. Either bottle can be discharged into either engine nacelle (`BOTTLE 1` or `BOTTLE 2`).",
                    "key_takeaways": ["Pushing ENG FIRE switchlight isolates fuel, hydraulic & bleed air", "Dual fire extinguisher bottles armed upon push", "Memory Item: Throttle IDLE -> ENG FIRE Push -> Bottle Discharge"],
                    "poh_reference": "AFM Section 3 (Emergency Procedures - Memory Items), Page 3-1",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "FIRE_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What four valves close automatically when an ENG FIRE switchlight is pushed in the CJ4?",
                    "options": ["Fuel, Hydraulic, Bleed Air, and Generator Field", "Fuel, Hydraulic, Engine Anti-ice, and Oxygen", "Fuel, Oil, Hydraulic, and Environmental Air", "Fuel, Bleed Air, Cabin Air, and Pitot Heat"],
                    "correct_answer": "Fuel, Hydraulic, Bleed Air, and Generator Field",
                    "explanation": "Pushing the ENG FIRE switchlight trips the generator field relay and mechanically isolates fuel, hydraulic fluid, and bleed air from entering the engine nacelle.",
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-1",
                    "draft_status": True
                }
            ]
        },
        "SMOKE": {
            "cards": [
                {
                    "card_id": "SMOKE_CARD_1",
                    "card_type": "EMERGENCY_PROCEDURE",
                    "title": "Cockpit & Cabin Smoke Removal",
                    "content_markdown": "### Smoke Inhalation & Evacuation\n- **Oxygen Masks**: Crew DON masks immediately, set regulator to `100% OXYGEN` and `EMERGENCY` pressure.\n- **Smoke Goggles**: Don smoke goggles and activate mic switches.\n- **Ventilation**: Turn `CABIN GEAR/AIR` knob to `FRESH AIR` to purge smoke from cockpit and cabin.",
                    "key_takeaways": ["Oxygen Masks DON 100% EMERGENCY", "Smoke Goggles DON", "Fresh air ventilation purge"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-5",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "SMOKE_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "In the event of cockpit smoke or fumes, what regulator setting must be selected on the pilot oxygen mask?",
                    "options": ["NORMAL", "100% OXYGEN", "EMERGENCY (Positive Pressure)", "DILUTER DEMAND"],
                    "correct_answer": "EMERGENCY (Positive Pressure)",
                    "explanation": "Selecting EMERGENCY delivers continuous positive pressure 100% oxygen to keep smoke and toxic fumes out of the mask.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-5",
                    "draft_status": True
                }
            ]
        },

        # PHASE 3
        "BLEED": {
            "cards": [
                {
                    "card_id": "BLEED_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Bleed Air Distribution & Pneumatics",
                    "content_markdown": "### Bleed Air Source & Uses\n- **Sources**: Engine 8th stage (low pressure) and 13th stage (high pressure) compressor bleed air.\n- **Uses**: Environmental cabin pressurization/heating, wing anti-ice, engine anti-ice, door seal inflation.\n- **Bleed Air Switch Positions**: `OFF`, `L ENG`, `R ENG`, `BOTH`, `NORM`.",
                    "key_takeaways": ["8th & 13th stage engine bleed air", "Powers cabin pressure, heating, anti-ice", "Bleed air switch regulates source selection"],
                    "poh_reference": "AFM Section 1, ATA 36-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "BLEED_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What compressor stages provide bleed air for environmental pressurization and wing anti-ice in the Williams FJ44-4A?",
                    "options": ["3rd and 6th stages", "5th and 9th stages", "8th and 13th stages", "10th and 14th stages"],
                    "correct_answer": "8th and 13th stages",
                    "explanation": "Low-pressure 8th stage air is used during high power settings; high-pressure 13th stage air automatically supplements at lower power settings.",
                    "poh_reference": "AFM Section 1, ATA 36-10",
                    "draft_status": True
                }
            ]
        },
        "ICE1": {
            "cards": [
                {
                    "card_id": "ICE1_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Wing & Engine Thermal Anti-Ice Systems",
                    "content_markdown": "### Thermal Anti-Ice Operation\n- **Engine Anti-Ice**: Bleed air heats engine inlet cowl lip and stator vanes. Electric heat warms TT2 temperature sensor.\n- **Wing Anti-Ice**: Bleed air routed through telescoping duct to leading edge slats/wings.\n- **Icing Definition**: RAT / OAT between +10°C and -40°C in visible moisture.\n- **Warning Alert**: Amber `WING ANTI-ICE COLD` indicates wing temperature below operational minimum (160°F / 71°C).",
                    "key_takeaways": ["Icing conditions: +10°C to -40°C in visible moisture", "Bleed air heats engine lip & wing leading edges", "WING ANTI-ICE COLD amber alert"],
                    "poh_reference": "AFM Section 2 (Limitations) & ATA 30-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "ICE1_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What temperature range defines icing conditions in flight when visible moisture is present?",
                    "options": ["+5°C to -20°C OAT", "+10°C to -40°C TAT/RAT", "0°C to -30°C OAT", "+15°C to -50°C SAT"],
                    "correct_answer": "+10°C to -40°C TAT/RAT",
                    "explanation": "In-flight icing conditions exist when Total Air Temperature (TAT) or Ram Air Temperature (RAT) is between +10°C and -40°C in visible moisture.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-16",
                    "draft_status": True
                }
            ]
        },
        "ICE2": {
            "cards": [
                {
                    "card_id": "ICE2_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Windshield Heat & Pitot-Static Anti-Ice",
                    "content_markdown": "### Electrical Anti-Ice Systems\n- **Windshield Heat**: High-voltage AC electrical heating elements embedded in glass. Switches: `OFF`, `LOW`, `HIGH`.\n- **Pitot-Static Heat**: Electrically heated pitot tubes, static ports, and Angle of Attack (AOA) vane.\n- **Ground Limit**: Pitot heat on ground limited to 2 minutes prior to takeoff to prevent element damage.",
                    "key_takeaways": ["Windshield heat powered by engine AC alternators", "2-minute ground limit for pitot heat"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-17",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "ICE2_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the ground operational limit for pitot-static heat prior to takeoff?",
                    "options": ["1 minute", "2 minutes", "5 minutes", "10 minutes"],
                    "correct_answer": "2 minutes",
                    "explanation": "To prevent thermal damage to heating elements without airflow cooling, pitot heat is limited to 2 minutes on the ground.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-17",
                    "draft_status": True
                }
            ]
        },
        "COOL": {
            "cards": [
                {
                    "card_id": "COOL_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Vapor Cycle Cooling & Climate Control",
                    "content_markdown": "### Cabin Air Conditioning\n- **Cooling System**: Belt-driven vapor cycle refrigeration compressor (R-134a refrigerant).\n- **Control Panels**: Independent digital temperature selectors for Cockpit and Cabin zones.\n- **Ground Operation**: Vapor cycle A/C can be powered on ground via GPU or engine generators.",
                    "key_takeaways": ["R-134a Vapor Cycle A/C system", "Independent Cockpit and Cabin temperature controllers"],
                    "poh_reference": "AFM Section 1, ATA 21-50",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "COOL_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What type of air conditioning system provides cabin cooling in the CJ4?",
                    "options": ["Air cycle machine (ACM) pack", "Vapor cycle refrigeration system", "Absorption chiller", "Thermoelectric peltier cooling"],
                    "correct_answer": "Vapor cycle refrigeration system",
                    "explanation": "The CJ4 utilizes an electrically/belt-driven vapor cycle refrigeration system using R-134a refrigerant.",
                    "poh_reference": "AFM Section 1, ATA 21-50",
                    "draft_status": True
                }
            ]
        },
        "PRESS": {
            "cards": [
                {
                    "card_id": "PRESS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Digital Pressurization Controller & Limits",
                    "content_markdown": "### Pressurization Architecture\n- **Max Differential Pressure**: 9.0 ± 0.1 PSI.\n- **Cabin Altitude at FL450**: Maintains approximately 7,800 ft cabin altitude at maximum ceiling.\n- **Primary Outflow Valve**: Electrically controlled, pneumatically actuated outflow valve in aft bulkhead.\n- **Safety Relief Valve**: Mechanical safety valve opens at 9.4 PSI differential.",
                    "key_takeaways": ["9.0 PSI maximum differential pressure", "7,800 ft cabin altitude at FL450", "Mechanical safety relief valve at 9.4 PSI"],
                    "poh_reference": "AFM Section 2 (Limitations) & ATA 21-30",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "PRESS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum normal pressurization differential in the Citation CJ4?",
                    "options": ["8.5 PSI", "8.9 PSI", "9.0 PSI", "9.4 PSI"],
                    "correct_answer": "9.0 PSI",
                    "explanation": "Maximum normal operating differential pressure is 9.0 ± 0.1 PSI. 9.4 PSI triggers the mechanical safety relief valve.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-12",
                    "draft_status": True
                }
            ]
        },
        "DECOM": {
            "cards": [
                {
                    "card_id": "DECOM_CARD_1",
                    "card_type": "EMERGENCY_PROCEDURE",
                    "title": "Emergency Decompression & Cabin Dump",
                    "content_markdown": "### Rapid Decompression & Memory Actions\n- **Warning Alert**: Red `CABIN ALTITUDE 10,000 FT` Master Warning CAS.\n- **Emergency Dump**: Pressing `PRESS DUMP` switch opens outflow valve to dump cabin pressure.\n- **Emergency Descent Sequence**:\n  1. Oxygen Masks - DON 100% EMERGENCY.\n  2. Throttles - IDLE.\n  3. Speedbrakes - EXTEND.\n  4. Initiate steep descent at VMO / MMO (305 KIAS / 0.77M).",
                    "key_takeaways": ["Red CABIN ALTITUDE at 10,000 ft", "Emergency Descent: Masks 100% -> Throttles IDLE -> Speedbrakes EXTEND -> Descend VMO/MMO"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-2",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "DECOM_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "At what cabin altitude does the red CABIN ALTITUDE warning CAS message illuminate?",
                    "options": ["8,500 ft", "10,000 ft", "12,500 ft", "14,000 ft"],
                    "correct_answer": "10,000 ft",
                    "explanation": "The red CABIN ALTITUDE Master Warning message illuminates when cabin altitude exceeds 10,000 feet.",
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-2",
                    "draft_status": True
                }
            ]
        },
        "OXY": {
            "cards": [
                {
                    "card_id": "OXY_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Crew & Passenger Oxygen Systems",
                    "content_markdown": "### High-Pressure Oxygen Storage\n- **Oxygen Bottle**: 50 cu ft or optional 77 cu ft cylinder charged to 1,850 PSI at 21°C.\n- **Crew Masks**: Quick-donning diluter demand masks with inflator harness and switchable 100%/EMERGENCY settings.\n- **Passenger Drop-down Masks**: Automatically deploy at 14,500 ft cabin altitude (or manual OVERRIDE).",
                    "key_takeaways": ["1,850 PSI rated cylinder", "Passenger masks auto-deploy at 14,500 ft cabin alt"],
                    "poh_reference": "AFM Section 1 & Section 2, ATA 35-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "OXY_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "At what cabin altitude do passenger oxygen masks automatically deploy in the cabin overhead containers?",
                    "options": ["10,000 ft", "12,000 ft", "14,500 ft", "15,000 ft"],
                    "correct_answer": "14,500 ft",
                    "explanation": "Passenger oxygen masks automatically drop from overhead compartments when cabin altitude reaches 14,500 ± 500 feet.",
                    "poh_reference": "AFM Section 1, ATA 35-20",
                    "draft_status": True
                }
            ]
        },

        # PHASE 4
        "HYD": {
            "cards": [
                {
                    "card_id": "HYD_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Main Hydraulic System Architecture",
                    "content_markdown": "### System Operation & Pressure\n- **Pumps**: Dual engine-driven constant displacement hydraulic pumps.\n- **Operating Pressure**: 1,500 PSI nominal operating pressure.\n- **Hydraulic Actuation**: Landing gear extension/retraction, speedbrakes, and ground spoilers.\n- **Shutoff Valves**: Pushing ENG FIRE switchlight closes corresponding hydraulic firewall shutoff valve.",
                    "key_takeaways": ["1,500 PSI nominal pressure", "Powers Landing Gear, Speedbrakes, Ground Spoilers", "Dual engine-driven pumps"],
                    "poh_reference": "AFM Section 1, ATA 29-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "HYD_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "Which aircraft flight control / secondary systems are hydraulically actuated in the CJ4?",
                    "options": ["Elevator trim and flaps", "Speedbrakes, ground spoilers, and landing gear", "Rudder bias and main wheel brakes", "Slats and thrust reversers"],
                    "correct_answer": "Speedbrakes, ground spoilers, and landing gear",
                    "explanation": "The 1,500 PSI main hydraulic system operates the speedbrakes, ground spoilers, and landing gear extension/retraction.",
                    "poh_reference": "AFM Section 1, ATA 29-10",
                    "draft_status": True
                }
            ]
        },
        "GEAR": {
            "cards": [
                {
                    "card_id": "GEAR_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Landing Gear Operation & Emergency Extension",
                    "content_markdown": "### Extension, Retraction & Speeds\n- **Type**: Fully retractable tricycle landing gear with trailing link main gear.\n- **VLO (Operating)**: 200 KIAS extension & retraction.\n- **VLE (Extended)**: 200 KIAS maximum speed extended.\n- **Emergency Extension**: Pulling emergency gear extension control opens hydraulic valve to return and releases high-pressure nitrogen bottle (pneumatic blow-down).",
                    "key_takeaways": ["VLO / VLE = 200 KIAS limit", "Trailing link main gear", "Nitrogen blow-down emergency extension"],
                    "poh_reference": "AFM Section 2 (Limitations) & ATA 32-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "GEAR_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum landing gear operating / extended speed (VLO / VLE) for the CJ4?",
                    "options": ["160 KIAS", "180 KIAS", "200 KIAS", "250 KIAS"],
                    "correct_answer": "200 KIAS",
                    "explanation": "Maximum speed for landing gear extension, retraction, or flight with gear extended is 200 KIAS.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-3",
                    "draft_status": True
                }
            ]
        },
        "BRAKE": {
            "cards": [
                {
                    "card_id": "BRAKE_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Wheel Brakes & Digital Antiskid System",
                    "content_markdown": "### Main Gear Braking & Emergency Brake\n- **Brakes**: Multi-disc carbon brake assemblies on main gear wheels.\n- **Antiskid System**: Fully digital anti-skid protection system active above 10 knots touchdown wheel speed.\n- **Emergency Brake**: Pneumatic emergency brake lever powered by dedicated air bottle; bypasses antiskid.",
                    "key_takeaways": ["Carbon multi-disc brakes with digital antiskid", "Antiskid active >10 kts", "Pneumatic emergency brake handle"],
                    "poh_reference": "AFM Section 1, ATA 32-40",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "BRAKE_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "Is antiskid protection functional when using the emergency brake handle in the CJ4?",
                    "options": ["Yes, fully active", "No, pneumatic emergency braking bypasses antiskid protection", "Only on the left main gear", "Only if battery power is selected to EMER"],
                    "correct_answer": "No, pneumatic emergency braking bypasses antiskid protection",
                    "explanation": "The pneumatic emergency brake system applies pressure directly to the wheel brakes without antiskid modulation. Smooth application is required to avoid blowing tires.",
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-30",
                    "draft_status": True
                }
            ]
        },
        "TRIM": {
            "cards": [
                {
                    "card_id": "TRIM_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Flight Control Trim Systems & Runaway Memory Items",
                    "content_markdown": "### Primary & Secondary Trim\n- **Pitch Trim**: Electric main pitch trim and secondary pitch trim controls.\n- **Roll & Yaw Trim**: Electrically actuated trim tabs on left aileron and rudder.\n- **Runaway Pitch Trim Memory Procedure**:\n  1. Control Wheel Grip - HOLD FIRMLY.\n  2. AP TRIM DISC Switch - PUSH AND HOLD.\n  3. Pitch Trim Circuit Breaker - PULL.",
                    "key_takeaways": ["Electric pitch, roll, and yaw trim", "Runaway Trim: Hold wheel -> AP TRIM DISC push -> Pull Pitch Trim CB"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-4",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "TRIM_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "In the event of an uncommanded pitch trim runaway, what is the immediate first step of the Memory Items?",
                    "options": ["Pull the Pitch Trim circuit breaker", "Firmly grip the control wheel and push/hold AP TRIM DISC switch", "Turn off Autopilot Master", "Select Secondary Pitch Trim switch"],
                    "correct_answer": "Firmly grip the control wheel and push/hold AP TRIM DISC switch",
                    "explanation": "Immediate memory item: Firmly hold control wheel to maintain altitude control, then push and hold AP TRIM DISC switch on control yoke.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-4",
                    "draft_status": True
                }
            ]
        },
        "FLAPS": {
            "cards": [
                {
                    "card_id": "FLAPS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Main Flaps & Ground Spoilers",
                    "content_markdown": "### Flap Detents & Airspeed Limits\n- **Flap Architecture**: Electric motor driven trailing-edge flaps.\n- **Flap Detents**: `UP` (0°), `TAKEOFF/APPROACH` (15°), `LAND` (35°).\n- **Airspeed Limits (VFE)**:\n  - Flaps 15° (TAKEOFF/APPROACH): 200 KIAS\n  - Flaps 35° (LAND): 161 KIAS\n- **Ground Spoilers**: Extend automatically on landing when throttles are IDLE and main gear squat switches sense ground mode.",
                    "key_takeaways": ["VFE Flaps 15° = 200 KIAS", "VFE Flaps 35° = 161 KIAS", "Auto ground spoilers on touchdown"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-3",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "FLAPS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum flap extension speed (VFE) for Full Landing Flaps (35°) in the CJ4?",
                    "options": ["140 KIAS", "161 KIAS", "180 KIAS", "200 KIAS"],
                    "correct_answer": "161 KIAS",
                    "explanation": "Max VFE for Flaps 35° (LAND) is 161 KIAS. For Flaps 15° (TAKEOFF/APPROACH) VFE is 200 KIAS.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-3",
                    "draft_status": True
                }
            ]
        },
        "BIAS": {
            "cards": [
                {
                    "card_id": "BIAS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Pneumatic Rudder Bias System",
                    "content_markdown": "### Asymmetric Engine Thrust Assistance\n- **Operation**: Uses differential bleed air pressure between left and right engines.\n- **Function**: Automatically applies rudder displacement toward the operating engine during asymmetric thrust conditions (engine failure).\n- **Preflight Test**: Rudder bias system check performed during preflight checklist.",
                    "key_takeaways": ["Pneumatic differential pressure driven", "Assists pilot foot force on single engine failure"],
                    "poh_reference": "AFM Section 1, ATA 27-20",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "BIAS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "How is the rudder bias system powered in the Citation CJ4?",
                    "options": ["Electric servo motor", "Hydraulic actuators from 1,500 PSI system", "Bleed air pressure differential between engines", "Mechanical cable tensioning"],
                    "correct_answer": "Bleed air pressure differential between engines",
                    "explanation": "The rudder bias system uses pneumatic bleed air pressure differential between left and right engines to automatically displace the rudder during engine failure.",
                    "poh_reference": "AFM Section 1, ATA 27-20",
                    "draft_status": True
                }
            ]
        },
        "PL21": {
            "cards": [
                {
                    "card_id": "PL21_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "Collins Pro Line 21 Integrated Avionics Suite",
                    "content_markdown": "### Cockpit Displays & FMS\n- **Displays**: Four 8x10 inch active matrix LCD displays (2 PFDs, 2 MFDs).\n- **FMS**: Dual Collins FMS-3000 Flight Management Systems.\n- **Control Units**: Dual Display Control Panels (DCP), Cursor Control Panels (CCP), and Reversionary Switches.",
                    "key_takeaways": ["4 LCD Adaptive Flight Displays", "Dual FMS-3000 units", "DCP and CCP cursor interface"],
                    "poh_reference": "AFM Section 1, ATA 22-00",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "PL21_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What Flight Management System (FMS) model is installed in the Pro Line 21 CJ4 avionics suite?",
                    "options": ["Garmin G3000", "Collins FMS-3000", "Universal UNS-1LW", "Honeywell Primus Epic"],
                    "correct_answer": "Collins FMS-3000",
                    "explanation": "The CJ4 is equipped with the Collins FMS-3000 integrated flight management system.",
                    "poh_reference": "AFM Section 1, ATA 22-00",
                    "draft_status": True
                }
            ]
        },
        "AHRS": {
            "cards": [
                {
                    "card_id": "AHRS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "AHRS & Air Data Computers",
                    "content_markdown": "### Attitude Heading & Air Data Reference\n- **AHRS**: Dual Collins AHC-3000 Attitude Heading Reference Systems.\n- **ADC**: Dual Collins ADC-3000 Air Data Computers.\n- **Miscompare Alerts**: Yellow `ATT`, `PIT`, `ROL`, `ALT`, or `IAS` flags indicate sensor discrepancy between pilot and copilot systems.",
                    "key_takeaways": ["Dual AHC-3000 AHRS & ADC-3000 computers", "Yellow miscompare flags on PFD"],
                    "poh_reference": "AFM Section 1, ATA 34-10",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "AHRS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What visual indication appears on the PFD if a pitch discrepancy occurs between pilot and copilot AHRS units?",
                    "options": ["Red FAIL banner across horizon", "Yellow PIT miscompare flag", "Amber AHRS OFF alert", "Flashing Master Caution"],
                    "correct_answer": "Yellow PIT miscompare flag",
                    "explanation": "A yellow PIT miscompare flag displays on both PFDs when pitch attitude data differs beyond threshold.",
                    "poh_reference": "AFM Section 1, ATA 34-10",
                    "draft_status": True
                }
            ]
        },
        "AP": {
            "cards": [
                {
                    "card_id": "AP_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "FGC-3000 Autopilot & Disconnect Controls",
                    "content_markdown": "### Autopilot & Flight Director\n- **Guidance Computer**: Dual Collins FGC-3000 Flight Guidance Computers.\n- **Disengage**: Pushing red `AP TRIM DISC` button on control wheel, applying manual trim, or pushing AP button on FCP.\n- **Minimum Engagement Altitude**: 180 ft AGL after takeoff; 80 ft AGL on precision ILS approaches.",
                    "key_takeaways": ["Min engagement altitude: 180 ft AGL after takeoff", "Min approach altitude: 80 ft AGL ILS", "Red AP TRIM DISC disconnects autopilot"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-20",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "AP_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the minimum autopilot engagement altitude after takeoff in the CJ4?",
                    "options": ["100 ft AGL", "180 ft AGL", "400 ft AGL", "1,000 ft AGL"],
                    "correct_answer": "180 ft AGL",
                    "explanation": "Minimum autopilot engagement altitude following takeoff is 180 feet AGL.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-20",
                    "draft_status": True
                }
            ]
        },
        "TAWS": {
            "cards": [
                {
                    "card_id": "TAWS_CARD_1",
                    "card_type": "SYSTEM_DESCRIPTION",
                    "title": "TAWS Terrain Escape & TCAS II",
                    "content_markdown": "### Terrain & Traffic Avoidance\n- **TAWS**: Mark VIII EGPWS Class A Terrain Awareness Warning System.\n- **Terrain Escape Maneuver**:\n  1. Disconnect Autopilot.\n  2. Apply MAX TO Thrust.\n  3. Pitch up aggressively to 15°-20° attitude to achieve maximum gradient climb.\n- **Flap Override**: `FLAP OVRD` switch prevents false terrain alerts during landing with reduced flap configurations.",
                    "key_takeaways": ["Class A TAWS EGPWS", "Terrain Escape: Disconnect AP -> Max Thrust -> Pitch 15°-20°", "FLAP OVRD switch for abnormal flap landings"],
                    "poh_reference": "AFM Section 3 (Emergency Procedures), Page 3-38",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "TAWS_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What initial actions must be taken immediately upon receiving a TAWS 'PULL UP' warning in night IMC?",
                    "options": ["Query ATC for terrain clearance", "Disconnect Autopilot, advance throttles to TO, and rotate to maximum climb pitch attitude", "Execute standard 45-degree turn right", "Verify terrain on MFD before acting"],
                    "correct_answer": "Disconnect Autopilot, advance throttles to TO, and rotate to maximum climb pitch attitude",
                    "explanation": "Immediate terrain escape memory item mandates disconnecting AP, setting max thrust, and pitching up aggressively.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-38",
                    "draft_status": True
                }
            ]
        },

        # PHASE 5
        "LIM1": {
            "cards": [
                {
                    "card_id": "LIM1_CARD_1",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Airspeed Operating Redlines (VMO / MMO)",
                    "content_markdown": "### Airspeed Redlines\n- **VMO (Max Operating Speed)**: 305 KIAS (Sea level to 27,884 ft).\n- **MMO (Max Operating Mach)**: 0.77 Mach (Above 27,884 ft).\n- **VSB (Speedbrake Operating Limit)**: No limit (Can be extended up to VMO/MMO).\n- **VWW (Windshield Wiper Operating)**: 200 KIAS.",
                    "key_takeaways": ["VMO = 305 KIAS", "MMO = 0.77 Mach", "Crossover altitude: 27,884 ft"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-2",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "LIM1_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the Maximum Operating Mach number (MMO) for the Citation CJ4 above 27,884 feet?",
                    "options": ["0.72 Mach", "0.75 Mach", "0.77 Mach", "0.80 Mach"],
                    "correct_answer": "0.77 Mach",
                    "explanation": "MMO for the CJ4 is 0.77 Mach above the 27,884 ft crossover altitude.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-2",
                    "draft_status": True
                }
            ]
        },
        "LIM2": {
            "cards": [
                {
                    "card_id": "LIM2_CARD_1",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Powerplant & Engine Operating Limits",
                    "content_markdown": "### ITT & RPM Redlines\n- **Max Takeoff ITT**: 860°C (5 minute limit).\n- **Max Continuous ITT**: 840°C.\n- **Max Start ITT**: 1,000°C (Transient instantaneous peak).\n- **N1 Redline**: 100.5% RPM.\n- **N2 Redline**: 101.0% RPM.",
                    "key_takeaways": ["Max Takeoff ITT 860°C (5 min)", "Max Start ITT 1,000°C peak", "N1 Redline 100.5%, N2 Redline 101.0%"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-6",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "LIM2_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum allowable Interstage Turbine Temperature (ITT) during engine start?",
                    "options": ["840°C", "860°C", "950°C", "1,000°C"],
                    "correct_answer": "1,000°C",
                    "explanation": "Maximum transient start ITT limit is 1,000°C. Exceeding this temperature constitutes a hot start.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-6",
                    "draft_status": True
                }
            ]
        },
        "LIM3": {
            "cards": [
                {
                    "card_id": "LIM3_CARD_1",
                    "card_type": "LIMITATIONS_SUMMARY",
                    "title": "Environmental & Flight Envelope Limits",
                    "content_markdown": "### Operational Envelope\n- **Max Altitude**: 45,000 ft (FL450).\n- **Max Takeoff / Landing Altitude**: 14,000 ft MSL.\n- **Ambient Temp Range**: -54°C to +54°C.\n- **Severe Icing Prohibitions**: Flight into severe icing (freezing rain, ice pellets) is strictly prohibited.",
                    "key_takeaways": ["FL450 Ceiling", "14,000 ft max field elevation", "Severe icing flight prohibited"],
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-1",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "LIM3_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the maximum certified takeoff and landing airport field elevation for the CJ4?",
                    "options": ["8,000 ft MSL", "10,000 ft MSL", "12,000 ft MSL", "14,000 ft MSL"],
                    "correct_answer": "14,000 ft MSL",
                    "explanation": "The CJ4 is certified for airport takeoff and landing operations up to 14,000 feet MSL field elevation.",
                    "poh_reference": "AFM Section 2 (Limitations), Page 2-1",
                    "draft_status": True
                }
            ]
        },
        "TKOFF": {
            "cards": [
                {
                    "card_id": "TKOFF_CARD_1",
                    "card_type": "PERFORMANCE_ANALYSIS",
                    "title": "Takeoff Speeds & Field Length Calculations",
                    "content_markdown": "### Takeoff Performance Factors\n- **V1 (Decision Speed)**: Speed above which takeoff must be continued following engine failure.\n- **VR (Rotation Speed)**: Speed to initiate pitch rotation to takeoff attitude (approx 10-12°).\n- **V2 (Takeoff Safety Speed)**: Target speed at 35 ft obstacle height.\n- **Rolling Takeoff Penalty**: Add 500 ft to takeoff distance calculation if performing rolling takeoff.",
                    "key_takeaways": ["V1 = Decision speed", "V2 reached at 35 ft obstacle", "Rolling takeoff adds 500 ft to field length"],
                    "poh_reference": "AFM Section 4 (Performance), Pages 4-5 to 4-20",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "TKOFF_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "How much distance must be added to the computed takeoff field length if a rolling takeoff is performed instead of a static takeoff?",
                    "options": ["200 feet", "350 feet", "500 feet", "1,000 feet"],
                    "correct_answer": "500 feet",
                    "explanation": "Performing a rolling takeoff requires adding a mandatory 500 feet penalty to the calculated takeoff distance.",
                    "poh_reference": "AFM Section 4 (Performance), Page 4-12",
                    "draft_status": True
                }
            ]
        },
        "LAND": {
            "cards": [
                {
                    "card_id": "LAND_CARD_1",
                    "card_type": "PERFORMANCE_ANALYSIS",
                    "title": "Landing Performance & Flap Multipliers",
                    "content_markdown": "### Landing Speeds & Abnormal Factors\n- **VREF**: Target speed at threshold (50 ft) = 1.3 x VSO.\n- **Flap 35° (Full Flaps)**: Standard landing configuration.\n- **Flaps 15° Landing Multiplier**: Multiply standard landing distance by 1.95x.\n- **Flaps 0° (Flapless) Landing Multiplier**: Multiply standard landing distance by 2.05x.",
                    "key_takeaways": ["VREF = 1.3 VSO", "Flaps 15° landing distance = 1.95x", "Flaps 0° landing distance = 2.05x"],
                    "poh_reference": "AFM Section 4 (Performance), Page 4-35",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "LAND_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What distance multiplier must be applied to landing performance calculations when conducting a zero-flap (Flaps 0°) approach?",
                    "options": ["1.25x", "1.50x", "1.95x", "2.05x"],
                    "correct_answer": "2.05x",
                    "explanation": "A Flaps 0° landing requires multiplying the normal landing distance by 2.05x (Flaps 15° requires 1.95x).",
                    "poh_reference": "AFM Section 4 (Performance), Page 4-35",
                    "draft_status": True
                }
            ]
        },
        "MEM1": {
            "cards": [
                {
                    "card_id": "MEM1_CARD_1",
                    "card_type": "MEMORY_ITEM",
                    "title": "Engine Fire / Engine Shutdown Memory Items",
                    "content_markdown": "### ENG FIRE L or R Memory Sequence\n1. **Throttle (Affected Engine)** — `IDLE`.\n2. **ENG FIRE Switchlight** — `PUSH` (If fire light remains illuminated after 15 sec):\n3. **BOTTLE 1 Switch** — `DISCH` (If fire light stays illuminated after 30 sec):\n4. **BOTTLE 2 Switch** — `DISCH`.",
                    "key_takeaways": ["Throttle IDLE", "ENG FIRE PUSH", "BOTTLE 1 DISCH (15s)", "BOTTLE 2 DISCH (30s)"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-1",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "MEM1_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the second immediate memory step when an ENG FIRE switchlight illuminates in flight?",
                    "options": ["Turn off the fuel boost pump switch", "Push the illuminated ENG FIRE switchlight", "Select Bottle 1 Discharge", "Disengage the autopilot"],
                    "correct_answer": "Push the illuminated ENG FIRE switchlight",
                    "explanation": "The memory sequence is: 1. Throttle IDLE -> 2. Push ENG FIRE Switchlight -> 3. Discharge bottle if light remains lit.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-1",
                    "draft_status": True
                }
            ]
        },
        "MEM2": {
            "cards": [
                {
                    "card_id": "MEM2_CARD_2",
                    "card_type": "MEMORY_ITEM",
                    "title": "Autopilot & Pitch Trim Runaway Memory Items",
                    "content_markdown": "### Trim Runaway Emergency Procedure\n1. **Control Wheel Grip** — `HOLD FIRMLY`.\n2. **AP TRIM DISC Switch** — `PUSH AND HOLD`.\n3. **Pitch Trim Circuit Breakers** — `PULL`.",
                    "key_takeaways": ["Control Wheel HOLD FIRMLY", "AP TRIM DISC PUSH AND HOLD", "Pull Trim CB"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-4",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "MEM2_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the primary switch used on the control yoke to interrupt an uncommanded autopilot or trim pitch motion?",
                    "options": ["Go-Around button", "Red AP TRIM DISC switch", "Elevator trim wheel switch", "Avionics Master switch"],
                    "correct_answer": "Red AP TRIM DISC switch",
                    "explanation": "Pushing and holding the red AP TRIM DISC switch immediately interrupts autopilot servos and pitch trim power.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-4",
                    "draft_status": True
                }
            ]
        },
        "MEM3": {
            "cards": [
                {
                    "card_id": "MEM3_CARD_1",
                    "card_type": "MEMORY_ITEM",
                    "title": "Battery Overtemp & Dual Generator Failure Memory Items",
                    "content_markdown": "### Battery Overtemp & Dual GEN Failure\n- **BATT OVERTEMP CAS (Red)**:\n  1. **BATT Switch** — `OFF`.\n- **Dual Generator Failure (`GEN OFF L-R`)**:\n  1. **Power Switch** — `EMER`.\n  2. **Land at nearest suitable airport**.",
                    "key_takeaways": ["BATT OVERTEMP -> BATT OFF", "Dual GEN Failure -> EMER Power Switch"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-3",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "MEM3_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What memory step is required if the red BATT OVERTEMP CAS message illuminates?",
                    "options": ["Cycle generator switches OFF then ON", "Set Battery Switch to OFF", "Reduce throttle on left engine", "Execute Emergency Descent"],
                    "correct_answer": "Set Battery Switch to OFF",
                    "explanation": "Setting BATT switch to OFF isolates the battery from charging current to prevent thermal runaway.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-3",
                    "draft_status": True
                }
            ]
        },
        "MEM4": {
            "cards": [
                {
                    "card_id": "MEM4_CARD_1",
                    "card_type": "MEMORY_ITEM",
                    "title": "Cabin Altitude 10,000 FT & Emergency Descent Memory Items",
                    "content_markdown": "### Emergency Descent Memory Sequence\n1. **Oxygen Masks** — `DON 100% EMERGENCY`.\n2. **Crew Communication** — `ESTABLISH`.\n3. **Throttles** — `IDLE`.\n4. **Speedbrakes** — `EXTEND`.\n5. **Airspeed** — `TARGET VMO / MMO (305 KIAS / 0.77M)`.",
                    "key_takeaways": ["Oxygen Masks DON 100% EMERGENCY", "Throttles IDLE", "Speedbrakes EXTEND", "Target VMO/MMO"],
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-2",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "MEM4_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What speed should be targeted during an Emergency Descent following cabin depressurization at high altitude?",
                    "options": ["180 KIAS", "200 KIAS", "250 KIAS", "VMO / MMO (305 KIAS / 0.77M)"],
                    "correct_answer": "VMO / MMO (305 KIAS / 0.77M)",
                    "explanation": "Target VMO / MMO speed (305 KIAS or 0.77 Mach) to achieve maximum rate of descent unless structural damage is suspected.",
                    "poh_reference": "AFM Section 3 (Memory Items), Page 3-2",
                    "draft_status": True
                }
            ]
        },

        # PHASE 6
        "SRM1": {
            "cards": [
                {
                    "card_id": "SRM1_CARD_1",
                    "card_type": "CONCEPT_OVERVIEW",
                    "title": "Single-Pilot Resource Management (SRM) & Automation",
                    "content_markdown": "### The 5P SRM Model in Jet Operations\n- **5P Framework**: Plan, Plane, Pilot, Passengers, Programming.\n- **Automation Management**: Maintain appropriate automation level (Level 1 manual control, Level 2 flight director, Level 3 full autopilot/FMS navigation).\n- **Rule of Thumb**: When workload surges or unexpected vectoring occurs, drop down one level of automation to maintain positive aircraft control.",
                    "key_takeaways": ["5P Framework: Plan, Plane, Pilot, Passengers, Programming", "Level 1-3 Automation Management"],
                    "poh_reference": "FAA Single-Pilot Jet Operations SRM Manual & AFM Section 4",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "SRM1_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is recommended when single-pilot workload becomes excessive during a complex FMS reprogramming event in busy terminal airspace?",
                    "options": ["Continue head-down FMS typing until complete", "Revert to a lower automation level (HDG/NAV mode) or request vectoring", "Declare emergency immediately", "Disconnect autopilot completely"],
                    "correct_answer": "Revert to a lower automation level (HDG/NAV mode) or request vectoring",
                    "explanation": "Reverting to basic HDG mode or requesting holding/vectors prevents task saturation and head-down distraction.",
                    "poh_reference": "FAA Single-Pilot SRM Practical Test Standards",
                    "draft_status": True
                }
            ]
        },
        "SRM2": {
            "cards": [
                {
                    "card_id": "SRM2_CARD_1",
                    "card_type": "CONCEPT_OVERVIEW",
                    "title": "DECIDE Framework & Diversion Planning",
                    "content_markdown": "### Emergency Decision Making\n- **DECIDE Model**: Detect, Estimate, Choose, Identify, Do, Evaluate.\n- **Time-Critical Emergencies**: Execute memory items immediately, navigate to safe altitude, then systematically execute abnormal checklists.\n- **Diversion Fuel / Oxygen Reserves**: Continuously evaluate suitable divert airports with minimum 5,000 ft runway length for single-engine or abnormal flap landings.",
                    "key_takeaways": ["DECIDE Model for emergency decision making", "5,000 ft minimum runway recommended for divert planning"],
                    "poh_reference": "FAA Single-Pilot SRM Guidelines",
                    "draft_status": True
                }
            ],
            "quizzes": [
                {
                    "quiz_id": "SRM2_QUIZ_1",
                    "question_type": "MULTIPLE_CHOICE",
                    "question": "What is the recommended minimum runway length when planning an emergency diversion for a CJ4 with abnormal flap/brake configurations?",
                    "options": ["3,500 feet", "4,000 feet", "5,000 feet", "7,000 feet"],
                    "correct_answer": "5,000 feet",
                    "explanation": "A minimum 5,000 ft runway ensures adequate safety margins for abnormal flap or single-engine landing distance multipliers.",
                    "poh_reference": "AFM Section 4 (Performance) & SRM Guidelines",
                    "draft_status": True
                }
            ]
        }
    }

    out_payload = {
        "aircraft_type": "Cessna Citation CJ4 (Model 525C)",
        "total_phases": len(outline["phases"]),
        "total_lessons": 0,
        "total_cards": 0,
        "total_quizzes": 0,
        "phases": []
    }

    for phase in outline["phases"]:
        phase_obj = {
            "phase_id": phase["phase_id"],
            "phase_name": phase["phase_name"],
            "description": phase["description"],
            "units": []
        }
        for unit in phase["units"]:
            unit_obj = {
                "unit_id": unit["unit_id"],
                "unit_name": unit["unit_name"],
                "ata_chapters": unit.get("ata_chapters", unit.get("poh_section", "General")),
                "lessons": []
            }
            for node in unit["lessons"]:
                node_code = node["lesson_code"]
                data = cj4_lesson_data.get(node_code, {
                    "cards": [{
                        "card_id": f"{node_code}_CARD_1",
                        "card_type": "CONCEPT_OVERVIEW",
                        "title": f"{node['title']} Overview",
                        "content_markdown": f"### System Details\n- **Topic**: {node['title']}\n- **Summary**: Key operational principles and procedures.\n- **Key Areas**: {', '.join(node['key_topics'])}",
                        "key_takeaways": node['key_topics'],
                        "poh_reference": f"POH {node.get('ata_chapter', node.get('poh_section', 'General'))}",
                        "draft_status": True
                    }],
                    "quizzes": [{
                        "quiz_id": f"{node_code}_QUIZ_1",
                        "question_type": "MULTIPLE_CHOICE",
                        "question": f"What primary system is covered under {node['title']}?",
                        "options": [node['title'], "Secondary Systems", "Auxiliary Equipment", "Environmental Controls"],
                        "correct_answer": node['title'],
                        "explanation": f"Reference POH section {node.get('ata_chapter', node.get('poh_section', 'General'))}.",
                        "poh_reference": f"POH {node.get('ata_chapter', node.get('poh_section', 'General'))}",
                        "draft_status": True
                    }]
                })

                lesson_entry = {
                    "lesson_code": node_code,
                    "title": node["title"],
                    "ata_chapter": node.get("ata_chapter", "N/A"),
                    "poh_section": node.get("poh_section", "N/A"),
                    "key_topics": node["key_topics"],
                    "cards": data["cards"],
                    "quizzes": data["quizzes"]
                }
                unit_obj["lessons"].append(lesson_entry)
                out_payload["total_lessons"] += 1
                out_payload["total_cards"] += len(data["cards"])
                out_payload["total_quizzes"] += len(data["quizzes"])

            phase_obj["units"].append(unit_obj)
        out_payload["phases"].append(phase_obj)

    scratch_file = "/workspace/scratch/cj4_cards_quizzes/cj4_full_course.json"
    os.makedirs(os.path.dirname(scratch_file), exist_ok=True)
    with open(scratch_file, "w", encoding="utf-8") as f:
        json.dump(out_payload, f, indent=2)

    # Publish to out
    out_file = "/workspace/out/cj4_full_course.json"
    shutil.copy(scratch_file, out_file)

    print(f"Successfully generated Stage 2 CJ4 cards & quizzes JSON!")
    print(f"Stats: {out_payload['total_lessons']} lessons, {out_payload['total_cards']} cards, {out_payload['total_quizzes']} quizzes")

if __name__ == "__main__":
    generate_cj4_stage2_cards_and_quizzes()
