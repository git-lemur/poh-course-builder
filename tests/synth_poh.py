"""Synthetic POH-like PDFs for the tests (fictional "Model X82T" piston single; numbers are test data only)."""
import fitz

BODY = 10
SECTIONS = [
    (1, "GENERAL", [
        "The Model X82T is a single-engine, high-wing airplane with a turbocharged, fuel injected six-cylinder engine.",
        "This handbook contains the information required by the pilot to operate the airplane safely.",
        "The airplane is certified for operation by one pilot. Minimum flight crew: one pilot.",
        "Read this handbook before flight and keep it in the airplane at all times during operation.",
    ]),
    (2, "LIMITATIONS", "TABLE"),
    (3, "EMERGENCY PROCEDURES", [
        "ENGINE FAILURE DURING TAKEOFF ROLL: Throttle idle. Brakes apply. Wing flaps retract. Mixture idle cutoff.",
        "ENGINE FIRE IN FLIGHT: Mixture idle cutoff. Fuel selector valve off. Master switch off. Cabin heat and air off.",
        "Maximum glide: best glide speed 75 KIAS at 3100 pounds. Select a landing area and attempt a restart.",
        "Electrical fire in flight: master switch off, vents closed, fire extinguisher activate, land as soon as possible.",
    ]),
    (7, "AIRPLANE AND SYSTEMS DESCRIPTION", [
        "Fuel is supplied from two vented integral wing tanks through a fuel selector valve to the fuel injection system.",
        "The turbocharger is driven by exhaust gas and is controlled by an automatic wastegate controller.",
        "The 28-volt electrical system is powered by a 95-amp alternator and a 24-volt battery located in the tailcone.",
        "The vacuum system supplies suction for the standby attitude indicator; a low vacuum annunciator warns the pilot.",
        "Manifold pressure is set with the throttle; the mixture is leaned using the turbine inlet temperature indication.",
    ]),
]
LIMIT_ROWS = [
    ("Never Exceed Speed (VNE)", "175", "Do not exceed this speed in any operation."),
    ("Maximum Structural Cruising Speed (VNO)", "143", "Do not exceed except in smooth air."),
    ("Maneuvering Speed (VA)", "110", "Do not make full control movements above this speed."),
    ("Maximum Flap Extended Speed (VFE)", "100", "Do not exceed with flaps extended."),
]
LIMIT_TEXT = [
    "Maximum takeoff weight: 3100 pounds.",
    "Maximum landing weight: 2950 pounds.",
    "Baggage area A limit: 120 pounds.",
    "Total fuel capacity: 92 gallons. Usable fuel: 87 gallons.",
    "Engine: rated 235 BHP at 2400 RPM. Maximum manifold pressure: 31 in. Hg.",
    "Maximum oil temperature: 240 °F.",
    "Flight load factor, flaps up: +3.8g, -1.52g.",
]


def _filler(i):
    return (f"Page {i} text for the training test. The pilot must use the checklist, monitor the engine instruments "
            "and comply with every limitation in this handbook before and during each flight. ") * 2


def _write_lines(page, lines, y, size=BODY, x=60, width=480):
    for l in lines:
        r = fitz.Rect(x, y, x + width, y + 60)
        page.insert_textbox(r, l, fontsize=size, fontname="helv")
        y += 14 * (1 + len(l) // 85) + 6
    return y


def _limit_table(page, y):
    """A real ruled table (lines + text), so PyMuPDF find_tables()/Docling see a table."""
    cols = [60, 280, 360, 560]
    rows = [("SPEED", "KIAS", "REMARKS")] + LIMIT_ROWS
    h = 26
    for r in range(len(rows) + 1):
        page.draw_line((cols[0], y + r * h), (cols[-1], y + r * h))
    for c in cols:
        page.draw_line((c, y), (c, y + len(rows) * h))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            page.insert_textbox(fitz.Rect(cols[c] + 3, y + r * h + 4, cols[c + 1] - 3, y + (r + 1) * h), text, fontsize=8, fontname="helv")
    return y + len(rows) * h + 20


def build(path, variant="bookmarks", pages_per_section=3):
    """variant: 'bookmarks' (PDF outline), 'gama' (SECTION n running headers, no outline), 'plain' (no structure)."""
    doc = fitz.open()
    toc = []
    for num, title, content in SECTIONS:
        for k in range(pages_per_section):
            page = doc.new_page(width=612, height=792)
            pno = doc.page_count
            y = 50
            if variant == "gama":
                page.insert_text((60, 40), f"SECTION {num}", fontsize=BODY, fontname="helv")
                page.insert_text((400, 40), title, fontsize=BODY, fontname="helv")
                y = 60
            if k == 0:
                if variant != "plain":
                    page.insert_text((60, y + 20), title.title(), fontsize=18, fontname="hebo")
                    y += 40
                toc.append([1, f"SECTION {num} {title}", pno])
                if content == "TABLE":
                    y = _limit_table(page, y + 10)
                    y = _write_lines(page, LIMIT_TEXT, y)
                else:
                    y = _write_lines(page, content, y)
            _write_lines(page, [_filler(pno)], max(y, 520))
            page.insert_text((300, 770), f"{num}-{k + 1}", fontsize=8, fontname="helv")
    if variant == "bookmarks":
        doc.set_toc(toc)
    doc.save(path)
    return path
