"""Non-AI fact extraction (regex + Markdown table parsing) and zero-cost template quiz questions.

Every fact keeps the exact line it came from, its page and its section, so each templated card traces to the POH.
Nothing is ever invented: if a value is not found, there is no fact and no card for it."""
import hashlib
import re

NUM = r"(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
UNITS = {
    "speed": re.compile(NUM + r"\s*(KIAS|KCAS|KTAS|knots|kts|KTS|KNOTS|Knots)\b"),
    "weight": re.compile(NUM + r"\s*(lbs?\b\.?|pounds|POUNDS|LBS|kg\b)"),
    "power": re.compile(NUM + r"\s*(BHP|SHP|HP|horsepower)\b"),
    "thrust": re.compile(NUM + r"\s*(lbf|lbs?\.?\s+(?:of\s+)?thrust)\b", re.I),
    "rpm": re.compile(NUM + r"\s*(RPM|rpm)\b"),
    "temp": re.compile(NUM + r"\s*(°\s*[FC]|deg(?:rees)?\.?\s*[FC]\b|º\s*[FC])"),
    "psi": re.compile(NUM + r"\s*(PSI|psi|PSID|psid)\b"),
    "mp": re.compile(r"(\d{2}(?:\.\d)?)\s*(in\.?\s*Hg|inches\s+(?:of\s+)?Hg|\"\s*Hg|IN\.?\s*HG)", re.I),
    "gal": re.compile(NUM + r"\s*(?:U\.?S\.?\s*)?(gallons|gal\b\.?|GAL\b)", re.I),
    "alt": re.compile(NUM + r"\s*(feet|ft\b\.?|FT\b|FEET)"),
    "len": re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(?:ft\.?|feet|')\s*(?:(\d{1,2}(?:\.\d+)?)\s*(?:in\.?|inches|\"))?"),
    "g": re.compile(r"([+-]?\d\.\d{1,2})\s*g\b"),
    "amp": re.compile(r"(\d{2,3})[- ]?(amps?\b|ampere|A\b)"),
    "volt": re.compile(r"(\d{2})[- ]?(volts?\b|V\b|VDC\b)"),
    "cuft": re.compile(NUM + r"\s*(cubic feet|cu\.?\s*ft\.?)", re.I),
    "crew": re.compile(r"\b(one|two|1|2)\s+(pilots?|crew ?members?)\b", re.I),
}
RANGE = {"speed": (30, 450), "weight": (20, 250000), "power": (50, 20000), "thrust": (500, 40000), "rpm": (1000, 50000),
         "temp": (40, 1600), "psi": (1, 5000), "mp": (10, 60), "gal": (5, 10000), "alt": (5000, 60000), "len": (3, 250),
         "g": (-4, 10), "amp": (20, 600), "volt": (12, 115), "cuft": (10, 5000), "crew": (1, 2)}

# (key, label, category, label regex, unit kind)
LEXICON = [
    ("vne", "never-exceed speed (VNE)", "Airspeeds", r"never[- ]exceed|\bV\s?NE\b", "speed"),
    ("vno", "maximum structural cruising speed (VNO)", "Airspeeds", r"maximum structural cruising|\bV\s?NO\b", "speed"),
    ("va", "maneuvering speed (VA)", "Airspeeds", r"maneuvering speed|\bV\s?A\b", "speed"),
    ("vfe", "maximum flap extended speed (VFE)", "Airspeeds", r"maximum flap extended|\bV\s?FE\b", "speed"),
    ("vle", "maximum landing gear extended speed (VLE)", "Airspeeds", r"\bV\s?LE\b|landing gear extended speed", "speed"),
    ("vlo", "maximum landing gear operating speed (VLO)", "Airspeeds", r"\bV\s?LO\b|landing gear operating speed", "speed"),
    ("vmo", "maximum operating speed (VMO)", "Airspeeds", r"\bV\s?MO\b|maximum operating (limit )?speed", "speed"),
    ("vmc", "minimum control speed (VMC)", "Airspeeds", r"\bV\s?MCA?\b|minimum control speed", "speed"),
    ("vs0", "stall speed, landing configuration (VS0)", "Airspeeds", r"\bV\s?S\s?[0O]\b", "speed"),
    ("vs1", "stall speed, clean (VS1)", "Airspeeds", r"\bV\s?S\s?1\b", "speed"),
    ("vx", "best angle-of-climb speed (VX)", "Airspeeds", r"best angle[- ]of[- ]climb|\bV\s?X\b", "speed"),
    ("vy", "best rate-of-climb speed (VY)", "Airspeeds", r"best rate[- ]of[- ]climb|\bV\s?Y\b", "speed"),
    ("vr", "rotation speed (VR)", "Airspeeds", r"\bV\s?R\b|rotation speed", "speed"),
    ("vglide", "best glide speed", "Airspeeds", r"best glide|maximum glide|glide speed", "speed"),
    ("xwind", "maximum demonstrated crosswind", "Operating limits", r"demonstrated crosswind|crosswind (component|velocity)", "speed"),
    ("power", "rated engine power", "Engine", r"rated|horsepower|power rating|maximum (continuous |takeoff )?power|engine", "power"),
    ("thrust", "rated takeoff thrust", "Engine", r"thrust", "thrust"),
    ("flat_rating", "flat rating", "Engine", r"flat[- ]rat", "temp"),
    ("rpm_max", "maximum engine RPM", "Engine", r"maximum|max\.?|red ?line|takeoff|limit", "rpm"),
    ("mp_max", "maximum manifold pressure", "Engine", r"manifold pressure|\bMAP?\b", "mp"),
    ("cht_max", "maximum cylinder head temperature", "Engine", r"cylinder head|\bCHT\b", "temp"),
    ("tit_max", "maximum turbine inlet temperature", "Engine", r"turbine inlet|\bTIT\b", "temp"),
    ("itt_max", "maximum ITT", "Engine", r"\bITT\b|inter-?stage turbine", "temp"),
    ("egt", "EGT limit", "Engine", r"\bEGT\b|exhaust gas temp", "temp"),
    ("oil_temp_max", "maximum oil temperature", "Engine", r"oil temp", "temp"),
    ("oil_press", "oil pressure limit", "Engine", r"oil pressure", "psi"),
    ("mrw", "maximum ramp weight", "Weights", r"ramp weight|maximum ramp|maximum taxi", "weight"),
    ("mtow", "maximum takeoff weight", "Weights", r"maximum take-?off weight|max\.? take-?off weight|\bMTOW\b", "weight"),
    ("mlw", "maximum landing weight", "Weights", r"maximum landing weight|\bMLW\b", "weight"),
    ("mzfw", "maximum zero fuel weight", "Weights", r"zero fuel weight|\bMZFW\b", "weight"),
    ("baggage", "baggage limit", "Baggage", r"baggage", "weight"),
    ("fuel_unusable", "unusable fuel", "Fuel", r"unusable", "gal"),
    ("fuel_usable", "usable fuel", "Fuel", r"usable", "gal"),
    ("fuel_total", "total fuel capacity", "Fuel", r"total (fuel )?capacity|fuel capacity|total fuel", "gal"),
    ("wingspan", "wing span", "Dimensions", r"wing ?span|\bspan\b", "len"),
    ("length", "overall length", "Dimensions", r"\blength\b", "len"),
    ("height", "overall height", "Dimensions", r"\bheight\b", "len"),
    ("crew", "minimum flight crew", "Crew", r"minimum (flight )?crew|flight crew|crew", "crew"),
    ("max_alt", "maximum operating altitude", "Operating limits", r"maximum (operating|certificated|certified) altitude|operating altitude|service ceiling|maximum altitude", "alt"),
    ("max_oat", "maximum operating temperature", "Operating limits", r"maximum (ambient|outside air|operating) temp|\bOAT\b.*max", "temp"),
    ("load_up", "load factor limit, flaps up", "Operating limits", r"flaps? up|flaps? retracted", "g"),
    ("load_down", "load factor limit, flaps down", "Operating limits", r"flaps? down|flaps? (extended|full)", "g"),
    ("alternator", "alternator / generator rating", "Electrical", r"alternator|generator", "amp"),
    ("battery", "battery voltage", "Electrical", r"battery", "volt"),
    ("elec_system", "electrical system voltage", "Electrical", r"electrical system|volt (dc )?system|system voltage", "volt"),
    ("hyd_press", "hydraulic system pressure", "Hydraulics", r"hydraulic", "psi"),
    ("oxygen_cap", "oxygen capacity", "Oxygen", r"oxygen", "cuft"),
    ("oxygen_press", "oxygen bottle pressure", "Oxygen", r"oxygen", "psi"),
    ("press_diff", "maximum cabin pressure differential", "Pressurization", r"differential|cabin pressure", "psi"),
]
CATEGORY_TOPIC = {"Airspeeds": "limitations", "Weights": "limitations", "Operating limits": "limitations",
                  "Baggage": "limitations", "Engine": "powerplant", "Fuel": "fuel", "Dimensions": "general", "Crew": "general",
                  "Flaps": "flight_controls", "Electrical": "electrical", "Hydraulics": "hydraulics", "Oxygen": "oxygen",
                  "Pressurization": "air_conditioning_pressurization"}
PREFERRED = {"limitations"}
FLAP_RE = re.compile(r"flaps?\b[^|]{0,40}?(\d{1,2})\s*°[^|]{0,40}?\|?[^0-9]{0,30}?(\d{2,3})\s*(KIAS|knots|kts)?", re.I)
TABLE_UNIT = re.compile(r"\b(KIAS|KCAS|LBS?|POUNDS|GAL(?:LONS)?|PSI|RPM|°\s*[FC]|FT|FEET|KTS|KNOTS)\b", re.I)


def _num(s):
    return float(s.replace(",", ""))


def _clean(line):
    return re.sub(r"\s+", " ", line.replace("<br>", " ").replace("|", " ").replace("*", "")).strip()[:240]


def _table_rows(text):
    """Yield (line, line_with_units, qualifier). For Markdown table rows the column units from the header are appended
    to bare numbers ('| VNE | 175 |' under 'KIAS' -> '175 KIAS'). When a cell stacks several values (weight- or
    flap-dependent rows) the first value is used and the matching row label (e.g. '2550 Pounds') becomes the qualifier."""
    header = None
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            header = None
            yield line, line, ""
            continue
        cells = [c.replace("*", "").strip() for c in s.strip("|").split("|")]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        if header is None:
            header = cells
            yield line, line, ""
            continue
        out, stacked = [], 0
        for i, c in enumerate(cells):
            hu = TABLE_UNIT.search(header[i]) if i < len(header) else None
            parts = [x.strip() for x in c.split("<br>") if x.strip()]
            if parts and all(re.fullmatch(NUM, x) for x in parts) and len(parts) > 1:
                stacked = max(stacked, len(parts))
            first = parts[0] if parts else ""
            out.append(f"{first} {hu.group(1)}" if hu and re.fullmatch(NUM, first) else c.replace("<br>", " "))
        qual = ""
        if stacked:
            for c in cells:
                parts = [x.strip() for x in c.split("<br>") if x.strip()]
                tail = parts[-stacked:] if len(parts) >= stacked else []
                if tail and all(re.search(r"\d", x) for x in tail) and not all(re.fullmatch(NUM, x) for x in tail):
                    qual = re.sub(r"\s+", " ", tail[0]).strip(" :")
                    break
            if not qual:
                continue  # several values and no row label to tell them apart -> skip (never guess)
        yield line, " | ".join(out), qual


def _match_unit(kind, text):
    ms = list(UNITS[kind].finditer(text))
    if not ms:
        return None
    m = ms[0]
    if kind == "speed":  # prefer indicated airspeed when a row lists KCAS and KIAS
        m = next((x for x in ms[:3] if x.group(2).upper() == "KIAS"), m)
    if kind == "crew":
        n = {"one": 1, "two": 2}.get(m.group(1).lower(), None) or int(m.group(1))
        return n, f"{n} pilot" + ("s" if n > 1 else ""), m
    if kind == "len":
        ft = _num(m.group(1))
        inch = m.group(2)
        return ft, f"{m.group(1)} ft" + (f" {inch} in" if inch else ""), m
    num = _num(m.group(1))
    if kind == "g":
        return num, f"{m.group(1)}g", m
    unit = re.sub(r"\s+", " ", m.group(2)).strip().rstrip(".")
    unit = {"knots": "KIAS", "kts": "KIAS", "KTS": "KIAS", "KNOTS": "KIAS", "Knots": "KIAS", "pounds": "lbs", "POUNDS": "lbs",
            "LBS": "lbs", "lb": "lbs", "gallons": "gal", "GAL": "gal", "horsepower": "HP", "rpm": "RPM", "psi": "PSI"}.get(unit, unit)
    if kind == "temp":
        unit = "°" + unit[-1].upper()
    if kind == "mp":
        unit = "in. Hg"
    return num, f"{m.group(1)} {unit}", m


def extract_facts(pages, sections, flags=None):
    """[{key,label,category,topic,value,num,unit_kind,text,page,section}] - one per key, preferring the Limitations
    section for limits, then the earliest page."""
    sec_for = {}
    for s in sections or []:
        for p in range(s["page_start"], s["page_end"] + 1):
            sec_for[p] = s
    cands = {}
    for i, text in enumerate(pages):
        p = i + 1
        if flags and flags[i] != "c":
            continue
        sec = sec_for.get(p, {"title": "", "topic": "other"})
        rows = list(_table_rows(text))
        for li, (line, uline, qual) in enumerate(rows):
            if not line.lstrip().startswith("|") and li + 1 < len(rows) and not rows[li + 1][0].lstrip().startswith("|"):
                nxt = rows[li + 1][1].strip()
                if re.match(r"^[.\s]*\d", nxt) or not re.search(r"\d", uline):  # value printed on the next line
                    uline = f"{uline} {nxt}"
                    line = f"{line} {nxt}"
            if len(uline) > 400 or not re.search(r"\d", uline):
                continue
            for key, label, cat, lab, kind in LEXICON:
                lm = re.search(lab, uline, re.I)
                if not lm:
                    continue
                if key == "rpm_max" and not re.search(r"engine|propeller|rpm", uline, re.I):
                    continue
                if key == "oil_press":
                    mm = re.search(r"\b(minimum|maximum)\b", uline, re.I)
                    if not mm:
                        continue
                    label = f"{mm.group(1).lower()} oil pressure"
                if key in ("fuel_usable",) and re.search(r"unusable", uline, re.I) and not re.search(r"(?<!un)usable", uline, re.I):
                    continue
                got = _match_unit(kind, uline[lm.start():]) or (_match_unit(kind, uline) if kind not in ("g", "crew") else None)
                if not got:
                    continue
                num, value, _ = got
                lo, hi = RANGE[kind]
                if not (lo <= num <= hi):
                    continue
                q = qual
                if not q:
                    am = re.search(r"\bat ([\d,]+ ?(?:pounds|lbs?\b|feet|ft\b))", uline[lm.start():], re.I)
                    q = am.group(1) if am else ""
                score = (0 if sec.get("topic") in PREFERRED and CATEGORY_TOPIC[cat] == "limitations" else 1, p,
                         0 if line.lstrip().startswith("|") else 1)
                if key not in cands or score < cands[key][0]:
                    cands[key] = (score, {"key": key, "label": label + (f" at {q}" if q and not q.lower().startswith("at") else ""), "category": cat, "topic": CATEGORY_TOPIC[cat],
                                          "value": value, "num": num, "unit_kind": kind, "text": _clean(line),
                                          "page": p, "section": sec.get("title", "")})
            fm = (FLAP_RE.search(uline) if "<br>" not in line and not line.lstrip().startswith("|")
                  and re.search(r"flap", uline, re.I) and re.search(r"KIAS|knots|kts", uline, re.I)
                  and re.search(r"\bV\s?FE\b|flaps? extended|maximum", uline, re.I) else None)
            if fm:
                deg, spd = int(fm.group(1)), int(fm.group(2))
                key = f"vfe_{deg}"
                if 0 < deg <= 45 and 40 <= spd <= 300 and key not in cands:
                    cands[key] = ((1, p), {"key": key, "label": f"maximum speed with flaps {deg}°", "category": "Flaps",
                                           "topic": "flight_controls", "value": f"{spd} KIAS", "num": float(spd),
                                           "unit_kind": "speed", "text": _clean(line), "page": p, "section": sec.get("title", "")})
    order = {k[0]: i for i, k in enumerate(LEXICON)}
    return [v for _, v in sorted(cands.values(), key=lambda c: (order.get(c[1]["key"], 999), c[1]["key"]))]


def aircraft_class(pages, flags=None):
    """Rough aircraft class from the manual text, used to adapt the course units (no LLM)."""
    text = " ".join(t for i, t in enumerate(pages) if not flags or flags[i] == "c").lower()

    def c(p):
        return len(re.findall(p, text))
    jet = c(r"turbofan|thrust reverser|\bn1\b|fadec") >= 5 and c(r"propeller") < 10
    turboprop = not jet and c(r"turboprop|\bshp\b|torque|\bitt\b|\bng\b") >= 8
    engine = "jet" if jet else "turboprop" if turboprop else "piston"
    glass = next((g.upper() for g in ("g1000", "g3000", "g5000", "g500", "proline", "perspective", "avidyne") if g in text), "")
    return {"engine": engine, "pressurized": c(r"pressuriz") >= 6 and c(r"cabin altitude|differential pressure|pressure differential") >= 2,
            "turbocharged": c(r"turbocharg|turbo-charg") >= 3, "fuel_injected": c(r"fuel injec") >= 2,
            "retractable": c(r"gear (up|retract)|retractable") >= 4, "multi_engine": c(r"left engine|right engine|engine inoperative|one engine") >= 6,
            "oxygen": c(r"oxygen") >= 5, "vacuum": c(r"vacuum") >= 3, "glass": glass}


# ---------- template questions ----------

GRAN = {"speed": 5, "rpm": 100, "temp": 10, "mp": 1, "alt": 1000, "len": 2, "g": 0.2, "amp": 10, "volt": 14, "cuft": 10,
        "power": 10, "thrust": 100}


def _h(*parts):
    return int(hashlib.md5("|".join(map(str, parts)).encode()).hexdigest(), 16)


def _gran(f):
    k, n = f["unit_kind"], f["num"]
    if k == "weight":
        return 50 if n >= 1000 else 10
    if k == "psi":
        return 50 if n >= 200 else 5
    if k == "gal":
        return 5 if n >= 60 else 2
    return GRAN.get(k, 1)


def _fmt(f, n):
    """Same formatting as the source value with a different number."""
    if f["unit_kind"] == "crew":
        n = int(n)
        return f"{n} pilot" + ("s" if n > 1 else "")
    s = (f"{n:.1f}" if f["unit_kind"] == "g" else str(int(round(n))))
    if "," in f["value"] and abs(n) >= 1000:
        s = f"{int(round(n)):,}"
    if f["unit_kind"] == "g" and f["value"].startswith("+"):
        s = "+" + s
    return re.sub(r"^[+-]?[\d,]+(?:\.\d+)?", s, f["value"], count=1)


def wrong_values(f, k=3):
    """Plausible wrong numbers near the real one (rounded to the instrument's usual granularity)."""
    if f["unit_kind"] == "crew":
        return [_fmt(f, 2 if f["num"] == 1 else 1)][:k]
    n, g, out = f["num"], _gran(f), []
    for fac in (0.9, 1.1, 0.85, 1.15, 0.8, 1.2, 0.75, 1.25):
        w = round(n * fac / g) * g
        w = round(w, 1) if g < 1 else w
        if w != n and w > 0 and _fmt(f, w) not in out and _fmt(f, w) != f["value"]:
            out.append(_fmt(f, w))
        if len(out) >= k:
            break
    return out


def _shuffle(opts, seed):
    idx = sorted(range(len(opts)), key=lambda i: _h(seed, i))
    return [opts[i] for i in idx], idx


def _base(f, qtype, prompt):
    return {"qtype": qtype, "prompt": prompt, "page": f["page"], "section": f["section"], "origin": "template",
            "fact_keys": [f["key"]], "topic": f["topic"],
            "explanation": f"The POH gives the {f['label']} as {f['value']} (page {f['page']}): \"{f['text'][:180]}\""}


def template_questions(facts, aircraft=""):
    """Zero-cost numeric questions: TF (true or a plausible wrong number), choose-one with neighbouring values,
    select-all per category, match-the-pairs per category."""
    qs, by_kind, by_cat = [], {}, {}
    for f in facts:
        by_kind.setdefault(f["unit_kind"], []).append(f)
        by_cat.setdefault(f["category"], []).append(f)
    for f in facts:
        wrong = wrong_values(f, 3)
        if not wrong:
            continue
        truth = _h(f["key"], "tf") % 2 == 0
        q = _base(f, "tf", f"True or false: the {f['label']} is {f['value'] if truth else wrong[0]}.")
        q.update(options=["True", "False"], correct=[0 if truth else 1])
        if not truth:
            q["explanation"] = f"False - {q['explanation']}"
        qs.append(q)
        # neighbouring values: real numbers of other items with the same unit first, then near misses
        neigh = sorted({o["value"] for o in by_kind[f["unit_kind"]] if o["value"] != f["value"]},
                       key=lambda v: abs(_num(re.search(NUM, v).group(1)) - f["num"]) if re.search(NUM, v) else 1e9)
        distract = (neigh[:2] + [w for w in wrong if w not in neigh])[:3]
        if len(distract) == 3:
            opts, idx = _shuffle([f["value"]] + distract, f["key"])
            q = _base(f, "single", f"What is the {f['label']}?")
            q.update(options=opts, correct=[idx.index(0)])
            qs.append(q)
    for cat, fs in by_cat.items():
        if len(fs) >= 2:
            trues = fs[:3]
            falses = []
            for f in fs:
                for w in wrong_values(f, 2):
                    if len(falses) < 6 - len(trues):
                        falses.append(f"{f['label'][0].upper() + f['label'][1:]}: {w}")
            items = [(f"{f['label'][0].upper() + f['label'][1:]}: {f['value']}", True) for f in trues] + [(x, False) for x in falses]
            if len(items) >= 4:
                opts, idx = _shuffle([t for t, _ in items], cat)
                q = _base(trues[0], "multi", f"{cat}: select all values that match the POH.")
                q.update(options=opts, correct=sorted(idx.index(i) for i, (_, ok) in enumerate(items) if ok),
                         fact_keys=list(dict.fromkeys(f["key"] for f in trues + fs)), explanation="From the POH: " + "; ".join(
                             f"{f['label']} {f['value']} (p{f['page']})" for f in fs[:6]))
                qs.append(q)
        uniq = []
        for f in fs:
            if f["value"] not in {u["value"] for u in uniq}:
                uniq.append(f)
        if len(uniq) >= 4:
            pick = uniq[:4]
            q = _base(pick[0], "match", f"{cat}: match each item to its POH value.")
            q.update(pairs=[[f["label"][0].upper() + f["label"][1:], f["value"]] for f in pick],
                     fact_keys=[f["key"] for f in pick],
                     explanation="From the POH: " + "; ".join(f"{f['label']} {f['value']} (p{f['page']})" for f in pick))
            qs.append(q)
    return qs


def info_card(facts, title=None):
    """Template INFO card listing the exact numbers (bold) with their pages."""
    if not facts:
        return None
    cat = facts[0]["category"]
    body = "\n".join(f"- {f['label'][0].upper() + f['label'][1:]}: **{f['value']}** (p{f['page']})" for f in facts[:8])
    return {"title": title or f"{cat}: numbers to know", "body": body, "page": facts[0]["page"], "section": facts[0]["section"],
            "callout": "Numbers are quoted from the POH; always use the current FAA-approved AFM/POH.", "callout_heading": "SOURCE",
            "origin": "template"}
