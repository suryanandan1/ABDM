"""Rule-based extraction of clinical fields from OCR text (used when no AI model is configured).

Works on the line/tab layout OCR.space engine 2 returns, and on the markdown (headings, | tables |, ✓ for ticked
boxes) engine 3 returns: normalize() turns the latter into the former. Every value keeps the OCR line it came from as evidence, and a
confidence: values read after a clear label ("Date:", "Diagnosis:") score high; values guessed from layout or
corrected OCR mistakes score low, so the review page marks them for checking.
"""
import re

SURE, LIKELY, GUESS = 0.9, 0.82, 0.6

# Labels that start a "key: value" segment inside a line. Longer / more specific spellings first.
LABELS = [
    ("patient_id", r"patient\s*id|uhid|mrn|reg(?:istration)?\.?\s*no\.?\s*\(patient\)"),
    ("ip_no", r"ip\s*no\.?"),
    ("age_sex", r"age\s*/\s*sex|age\s*/\s*gender"),
    ("first_name", r"first\s*name|given\s*name"),
    ("middle_name", r"middle\s*name"),
    ("last_name", r"last\s*name|surname|family\s*name"),
    ("patient", r"patient(?:'s)?\s*name|patient|name"),
    ("age", r"age"),
    ("gender", r"sex|gender"),
    ("dob", r"d\.?o\.?b\.?|date\s*of\s*birth"),
    ("mobile", r"mobile|mob\.?|contact\s*no\.?"),
    ("abha", r"abha(?:\s*(?:no\.?|number|address|id))?"),
    ("admitted", r"admitted(?:\s*on)?|date\s*of\s*admission|admission\s*date|d\.?o\.?a\.?"),
    ("discharged", r"discharged(?:\s*on)?|date\s*of\s*discharge|discharge\s*date|d\.?o\.?d\.?"),
    ("collected", r"collected(?:\s*on)?"),
    ("reported", r"reported(?:\s*on)?"),
    ("date", r"visit\s*date|date"),
    ("complaint", r"chief\s*complaints?|presenting\s*complaints?|complaints?|c/o"),
    ("history", r"history(?:\s*of\s*present\s*illness)?|h/o"),
    ("findings", r"examination|o/e|on\s*examination|findings|clinical\s*findings"),
    ("vitals", r"vitals?|vital\s*signs"),
    ("diagnosis", r"final\s*diagnosis|provisional\s*diagnosis|diagnosis|dx|diagnoses"),
    ("allergy", r"allerg(?:y|ies)|known\s*allerg(?:y|ies)"),
    ("investigations", r"investigations?|tests?\s*advised"),
    ("advice", r"advice|instructions?"),
    ("follow_up", r"follow[\s-]*up|review|next\s*visit"),
    ("course", r"course\s*in\s*(?:the\s*)?hospital|hospital\s*course"),
    ("condition", r"condition\s*(?:at|on)\s*discharge"),
    ("conclusion", r"impression|conclusion|remarks?|interpretation"),
    ("doctor", r"ref(?:erred)?\.?\s*by|consultant|treating\s*doctor|(?:referring\s*)?doctor(?:'s)?\s*name|doctor"),
    ("reg", r"reg(?:istration)?\.?\s*(?:no\.?|number)?"),
    ("ignore", r"ward|bed|sample|barcode|hfr\s*id|ph(?:one)?|tel|email|e-mail|fax|website|gstin|time"),
]
LABEL_RE = re.compile(r"(?<![A-Za-z])(" + "|".join(f"(?P<{k}{i}>{p})" for i, (k, p) in enumerate(LABELS)) + r")\s*[:：]\s*",
                      re.I)
# Section headings: a line that is only one of these words, the following lines belong to it
HEADINGS = {
    "diagnosis": r"(final|provisional)?\s*diagnos[ie]s",
    "complaint": r"(chief|presenting)\s*complaints?",
    "history": r"history(\s*of\s*present\s*illness)?",
    "findings": r"(on\s*)?examination|clinical\s*findings",
    "course": r"course\s*in\s*(the\s*)?hospital|hospital\s*course",
    "condition": r"condition\s*(at|on)\s*discharge",
    "meds": r"rx|r/x|medicines?(\s*(on|at)\s*discharge)?|medications?(\s*(on|at)\s*discharge)?|treatment|discharge\s*medications?",
    "advice": r"advice(\s*(and|&)\s*follow[\s-]*up)?|instructions",
    "conclusion": r"impression|conclusion|remarks",
    "investigations": r"investigations?",
}
HEADING_RE = {k: re.compile(rf"^\s*(?:{p})\s*[:.]?\s*$", re.I) for k, p in HEADINGS.items()}

DATE_RE = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b")
BOXED_DATE_RE = re.compile(r"\b(\d{1,2})\s+(\d{1,2})\s+(\d{4})\b")  # a date written in D D / M M / Y Y Y Y boxes
TICKS = "✓✔☑✅"
TICK_RE = re.compile(rf"^(?:[{TICKS}]|\[[xX✓]\])$")
# Form labels OCR sometimes returns without their colon: "First Name MANIKANDAN", "Age 34"
BARE_LABEL_RE = re.compile(r"^((?:first\s*name|middle\s*name|last\s*name|surname|doctor(?:'s)?\s*name)(?=\s+[A-Za-z0-9])|"
                           r"(?:age|collected\s*on|reported\s*on)(?=\s+\d)|(?:gender|sex)(?=\s+(?:m|f|o|male|female|other)\b))\s+", re.I)
PANEL_WORDS_RE = re.compile(r"test|profile|count|panel|function|haematology|hematology|biochemistry|serology|urine|lipid|"
                            r"thyroid|analysis|examination|culture|hormone|electrolytes|immunology|pathology|report", re.I)
CHOICES = {"Y", "N", "M", "F", "O", "YES", "NO"}  # one-letter boxes printed on forms
# Upper-case section titles of forms that are not lab panels
FORM_SECTION_RE = re.compile(r"patient|doctor|physician|bill|histor|information|details|form|specimen|lab\s*use|"
                             r"consent|declaration|prescription|summary|requisition", re.I)
ICD_RE = re.compile(r"\(\s*([A-TV-Z][0-9]{2}(?:\.[0-9A-Z]{1,4})?)\s*\)")
ICD_OCR_RE = re.compile(r"\(\s*([1l|])([0-9]{2}(?:\.[0-9]{1,4})?)\s*\)")  # I10 read as (110) / (l10)
QUALIFICATIONS = r"MBBS|BAMS|BHMS|BDS|MDS|MD|MS|DM|MCh|DNB|DCH|DGO|DA|DOMS|DLO|FRCS|MRCP|FCPS|PhD|MPH|Dip\.?\s*\w+"
QUAL_RE = re.compile(rf"\b({QUALIFICATIONS})\b")
REG_RE = re.compile(r"reg(?:istration)?\.?\s*(?:no\.?|number)?\s*[:.]?\s*([A-Z]{2,}[A-Z0-9/-]*\d[A-Z0-9/-]*)", re.I)
AGE_SEX_RE = re.compile(r"(\d{1,3}(?:\.\d)?)\s*(y(?:rs?|ears?)?|m(?:onths?|os?)|d(?:ays?)?)\.?\b\s*[/,]?\s*(male|female|m|f|o)?\b", re.I)
GENDERS = {"m": "M", "male": "M", "f": "F", "female": "F", "o": "O"}

FORMS = r"tab(?:let)?s?|cap(?:sule)?s?|syp|syrup|susp(?:ension)?|inj(?:ection)?|drops?|oint(?:ment)?|cream|gel|lotion|" \
        r"inhaler|neb(?:uli[sz]ation)?|sachet|ors|powder|spray|patch|supp(?:ository)?"
STRENGTH = r"\d+(?:\.\d+)?\s*(?:mg|mcg|µg|ug|g|gm|ml|iu|units?|%)(?:\s*/\s*\d*(?:\.\d+)?\s*(?:ml|g))?"
MED_START_RE = re.compile(rf"^\s*(?:\d{{1,2}}\s*[.)]\s*|\d{{1,2}}\s+)?((?:{FORMS})\b.*|[A-Za-z][\w-]*(?:\s+[\w-]+){{0,4}}\s+{STRENGTH}.*)$", re.I)
NUMBER_PREFIX_RE = re.compile(r"^\s*\d{1,2}\s*[.)]?\s+(?=\D)")
FREQ_PATTERNS = [
    (r"\b1\s*-\s*1\s*-\s*1\s*-\s*1\b", "QID"), (r"\b1\s*-\s*1\s*-\s*1\b", "TDS"), (r"\b1\s*-\s*0\s*-\s*1\b", "BD"),
    (r"\b1\s*-\s*0\s*-\s*0\b", "OD"), (r"\b0\s*-\s*0\s*-\s*1\b", "HS"), (r"\b0\s*-\s*1\s*-\s*0\b", "OD"),
    (r"\b1\s*-\s*1\s*-\s*0\b", "BD"), (r"\b0\s*-\s*1\s*-\s*1\b", "BD"),
    (r"\b(?:qid|four\s*times\s*(?:a\s*)?day)\b", "QID"), (r"\b(?:tds|tid|thrice\s*(?:a\s*)?daily|three\s*times\s*(?:a\s*)?day)\b", "TDS"),
    (r"\b(?:bd|bid|twice\s*(?:a\s*)?daily|twice\s*a\s*day)\b", "BD"), (r"\b(?:od|once\s*(?:a\s*)?daily|once\s*a\s*day)\b", "OD"),
    (r"\b(?:hs|at\s*bedtime)\b", "HS"), (r"\b(?:sos|prn|as\s*needed|if\s*needed)\b", "SOS"), (r"\bstat\b", "STAT"),
    (r"\bq\s*6\s*h\b", "Q6H"), (r"\bq\s*8\s*h\b", "Q8H"), (r"\b(?:weekly|once\s*a\s*week)\b", "WEEKLY"),
]
DURATION_RE = re.compile(r"(?:x|×|for|\S)?\s*\b(\d{1,3})\s*(days?|d|weeks?|wks?|months?|mo)\b", re.I)
DOSE_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:tablets?|tabs?|caps?(?:ules?)?|ml|drops?|sachets?|nebs?|puffs?|units?|tsp|tbsp))\b", re.I)
INSTRUCTION_RE = re.compile(r"\b(?:after|before|with|empty)\s+(?:food|meals?|stomach|breakfast|lunch|dinner)\b|\bat\s+night\b|"
                            r"\bin\s+\d+(?:\.\d+)?\s*(?:l|ml|litres?|glass)\s*(?:of\s*)?water\b|\beach\s+nostril\b|\bif\s+fever[^,;]*", re.I)
ROUTE_HINTS = [(r"\b(?:tab|cap|syp|syrup|susp|sachet|ors)", "oral"), (r"\bi\.?v\b|intravenous", "iv"), (r"\bi\.?m\b|intramuscular", "im"),
               (r"\bnasal|nostril", "nasal"), (r"\bneb|inhal", "inhalation"), (r"\beye\b|ophth", "ophthalmic"),
               (r"\bear\b", "otic"), (r"\boint|cream|gel|lotion", "topical"), (r"\binj\b|injection", None)]
FOLLOW_RE = re.compile(r"^\s*(review|repeat|follow)", re.I)

VITAL_PATTERNS = [
    ("Temperature", r"\b(?:temp(?:erature)?|t)\s*[:.]?\s*(\d{2,3}(?:\.\d)?)\s*°?\s*([FC])\b", None),
    ("Pulse", r"\b(?:pulse|pr|hr|heart\s*rate)\s*[:.]?\s*(\d{2,3})\s*(/\s*min|bpm)?", "/min"),
    ("Blood pressure", r"\b(?:bp|blood\s*pressure)\s*[:.]?\s*(\d{2,3}\s*/\s*\d{2,3})\s*(mm\s*hg)?", "mmHg"),
    ("SpO2", r"\bspo\s*2\s*[:.]?\s*(\d{2,3})\s*(%)?", "%"),
    ("Respiratory rate", r"\b(?:rr|resp(?:iratory)?\s*rate)\s*[:.]?\s*(\d{1,2})\s*(/\s*min)?", "/min"),
    ("Weight", r"\b(?:wt|weight)\s*[:.]?\s*(\d{1,3}(?:\.\d)?)\s*(kg)?", "kg"),
    ("Height", r"\b(?:ht|height)\s*[:.]?\s*(\d{2,3}(?:\.\d)?)\s*(cm)?", "cm"),
]
LAB_UNIT = r"(?:%|[a-zµ]*[g/]?/?d?[lL]|mg/[a-z]L|g/dL|mmol/L|µmol/L|umol/L|U/L|IU/L|mIU/L|µIU/mL|uIU/mL|ng/mL|pg/mL|" \
           r"10\^?\d+/[uµ]L|/[uµ]L|cells/[uµ]L|fL|pg|mEq/L|sec|ratio)"
LAB_RESULT_WORDS = r"negative|positive|reactive|non[\s-]*reactive|absent|present|nil|trace|normal|detected|not\s*detected"
LAB_ROW_RE = re.compile(rf"^(?P<name>[A-Za-z][A-Za-z0-9 ()./,'+-]*?)\s+(?P<value>\d+(?:\.\d+)?|{LAB_RESULT_WORDS})\s*(?P<flag>H|L|\*|High|Low)?"
                        rf"\s+(?P<unit>{LAB_UNIT}|-)?\s*(?P<range>(?:<|>|≤|≥)?\s*\d+(?:\.\d+)?(?:\s*(?:-|–|to)\s*\d+(?:\.\d+)?)?|{LAB_RESULT_WORDS})?\s*$",
                        re.I)
LAB_INLINE_RE = re.compile(rf"\b([A-Z][A-Za-z0-9]{{1,12}}(?:\s+[A-Za-z0-9]{{1,12}}){{0,2}})\s*:\s*(\d+(?:\.\d+)?)\s*({LAB_UNIT})(?=\s|$)")
NOISE_RE = re.compile(r"sample\s*document|fictional\s*data|^page\s*\d+\s*(of\s*\d+)?$|^signature$|end\s*of\s*report|"
                      r"valid\s*for\s*\d+\s*days|^#?\s*medicine\b|^test\s+result|^[A-Z]\.\s*[A-Z][a-z]+$", re.I)


def field(value, confidence=SURE, evidence=None):
    if value is None or str(value).strip() == "":
        return {"value": None, "confidence": 0, "evidence": None}
    words = (evidence or "").split()
    return {"value": str(value).strip(" ,;:-"), "confidence": confidence,
            "evidence": " ".join(words[:20]) + (" …" if len(words) > 20 else "") or None}


EMPTY = field(None)


def iso_date(text: str):
    m = DATE_RE.search(text or "") or BOXED_DATE_RE.search(text or "")
    if not m:
        return None
    d, mo, y = int(m[1]), int(m[2]), int(m[3])
    y += 2000 if y < 100 else 0
    if not (1 <= d <= 31 and 1 <= mo <= 12):
        return None
    return f"{y:04d}-{mo:02d}-{d:02d}"  # Indian documents write day/month/year


def label_key(m: re.Match) -> str:
    return re.sub(r"\d+$", "", next(k for k, v in m.groupdict().items() if v is not None))


def segments(line: str):
    """Split "Patient: A  Age/Sex: 45 Y/M  Date: 1/2/2026" into [(None, text-before), ("patient", "A"), ...]."""
    out, pos, key = [], 0, None
    for m in LABEL_RE.finditer(line):
        if m.start() > pos or key is not None:
            out.append((key, line[pos:m.start()].strip()))
        key, pos = label_key(m), m.end()
    out.append((key, line[pos:].strip()))
    return [(k, v) for k, v in out if v or k]


def frequency(text: str):
    for pattern, code in FREQ_PATTERNS:
        if re.search(pattern, text, re.I):
            return code
    return None


def parse_age_sex(text: str):
    m = AGE_SEX_RE.search(text)
    if not m:
        g = re.search(r"\b(male|female|m|f)\b", text, re.I)
        return None, GENDERS.get(g[1].lower()) if g else None, text
    unit = m[2].lower()
    unit = "years" if unit.startswith("y") else "months" if unit.startswith("m") else "days"
    return f"{m[1]} {unit}", GENDERS.get((m[3] or "").lower()), text[:m.start()].strip()


def parse_doctor(line: str, record: dict, confidence=SURE):
    doc = record["doctor"]
    m = re.search(r"\b[Dd][Rr]\.?\s*([A-Z][A-Za-z.]*(?:\s+[A-Z][A-Za-z.]*){0,3})", line)
    if m:
        name = "Dr. " + re.split(rf"\s*,|\s+(?:{QUALIFICATIONS})\b|\s*\(", m[1])[0].strip()
        if doc["name"]["value"] and doc["name"]["value"].split()[-1].lower() != name.split()[-1].lower():
            return  # another doctor on the document (pathologist, a colleague's signature)
        if not doc["name"]["value"]:
            doc["name"] = field(name, confidence, line)
    quals = QUAL_RE.findall(line)
    if quals and not doc["qualification"]["value"]:
        doc["qualification"] = field(", ".join(dict.fromkeys(q.strip() for q in quals)), confidence, line)
    spec = re.search(r"\(([A-Za-z][A-Za-z &]+)\)", line)
    if spec and not doc["specialization"]["value"] and not REG_RE.search(spec[1]):
        doc["specialization"] = field(spec[1], LIKELY, line)
    reg = REG_RE.search(line)
    if reg and not doc["registration_number"]["value"]:
        doc["registration_number"] = field(reg[1], confidence, line)


def split_diagnoses(text: str, line: str, record: dict):
    for part in re.split(r";|\s+\d\.\s+|(?<=\))\s*,\s*", text):
        part = re.sub(r"^\s*\d{1,2}\s*[.)]\s*", "", part).strip(" ,.;-")
        if len(part) < 3:
            continue
        code, conf = None, SURE
        m = ICD_RE.search(part)
        if m:
            code = m[1]
        else:
            m = ICD_OCR_RE.search(part)
            if m:
                code, conf = "I" + m[2], GUESS  # OCR read the letter I as 1
        name = re.sub(r"\s*\([^)]*\)\s*", " ", part) if m else part
        name = re.sub(r"\s+-\s*known\s*case.*$", "", name, flags=re.I).strip(" ,.;-")
        record["diagnoses"].append({"text": field(name, SURE, line), "icd10_code": field(code, conf, line)})


def add_vitals(text: str, line: str, record: dict):
    seen = {v["name"]["value"] for v in record["vitals"]}
    for name, pattern, unit in VITAL_PATTERNS:
        m = re.search(pattern, text, re.I)
        if m and name not in seen:
            u = ("°" + m[2].upper()) if name == "Temperature" else unit
            record["vitals"].append({"name": field(name, SURE, line), "value": field(m[1].replace(" ", ""), SURE, line),
                                     "unit": field(u, SURE, line)})


def classify_med_cells(cells: list[str]):
    """Table row cells (in any order, some may be missing) -> medicine parts."""
    parts = {"name": None, "dosage": None, "frequency": None, "duration": None, "instructions": None}
    for c in cells:
        if re.fullmatch(r"\d{1,2}", c) and parts["name"] is None:
            continue  # row number
        if re.fullmatch(r"\d{1,3}", c):
            parts["duration"] = parts["duration"] or f"{c} days"
        elif parts["name"] is None and MED_START_RE.match(c):
            parts["name"] = NUMBER_PREFIX_RE.sub("", c)
        elif parts["dosage"] is None and DOSE_RE.fullmatch(c.strip()):
            parts["dosage"] = c
        elif parts["frequency"] is None and frequency(c):
            parts["frequency"] = c
        elif parts["name"] is None:
            parts["name"] = c
        else:
            parts["instructions"] = ((parts["instructions"] or "") + " " + c).strip()
    return parts


def route_of(text: str):
    return next((r for pattern, r in ROUTE_HINTS if re.search(pattern, text, re.I)), None)


def duration_of(text: str):
    dur = DURATION_RE.search(text)
    return f"{dur[1]} {dur[2].lower().rstrip('s')}s" if dur else None


def build_med(text: str, cells: list[str], line: str) -> dict:
    table = len(cells) >= 3
    if table:
        p = classify_med_cells(cells)
        name, dose, freq_text, duration, instr = p["name"], p["dosage"], p["frequency"] or "", p["duration"], p["instructions"]
    else:
        body = NUMBER_PREFIX_RE.sub("", text)
        sm = re.search(STRENGTH, body, re.I)
        name = body[:sm.end()] if sm else re.split(r"\s+\d", body)[0]
        freq_text = body[len(name):]
        dm = DOSE_RE.search(freq_text)
        dose, duration = dm[1] if dm else None, duration_of(freq_text)
        instr = ", ".join(INSTRUCTION_RE.findall(freq_text)) or None
    f = lambda v: field(v, LIKELY, line)
    return {"name": f(name), "dosage": f(dose), "route": f(route_of(f"{name or ''} {text}")),
            "frequency": f(frequency(freq_text) or (freq_text if table else None)),
            "duration": f(duration), "quantity": EMPTY, "instructions": f(instr)}


def extend_med(med: dict, text: str, line: str):
    """A continuation line under a medicine ("5 ml TDS x 5 days", a lone "30")."""
    if re.fullmatch(r"\d{1,3}", text.strip()):
        if not med["duration"]["value"]:
            med["duration"] = field(f"{text.strip()} days", GUESS, line)
        return
    if not med["dosage"]["value"] and (dm := DOSE_RE.search(text)):
        med["dosage"] = field(dm[1], LIKELY, line)
    if not med["frequency"]["value"] and (code := frequency(text)):
        med["frequency"] = field(code, LIKELY, line)
    if not med["duration"]["value"] and (dur := duration_of(text)):
        med["duration"] = field(dur, LIKELY, line)
    if extra := INSTRUCTION_RE.findall(text):
        old = med["instructions"]["value"]
        med["instructions"] = field(", ".join([old, *extra] if old else extra), LIKELY, line)
    if med["route"]["value"] is None and (route := route_of(text)):
        med["route"] = field(route, LIKELY, line)


def med_starts(line: str, cells: list[str]) -> bool:
    """New medicine: "1. Tab X", "3) Saline drops", a table row, "Budesonide 0.5 mg"; not "5 ml TDS x 5 days"."""
    body = " ".join(cells[1:]) if len(cells) >= 3 and re.fullmatch(r"\d{1,2}", cells[0]) else line
    if re.match(r"^\s*\d{1,2}\s*[.)]\s*[A-Za-z]", body):
        return True
    if re.match(r"^\s*\d", body):
        return False  # starts with a dose: continuation of the previous medicine
    return bool(re.match(rf"^\s*(?:{FORMS})\b", body, re.I)
                or re.match(rf"^\s*[A-Z][\w-]*(?:\s+[\w-]+){{0,4}}\s+{STRENGTH}", body))


def med_is_complete(med: dict) -> bool:
    return bool(med["frequency"]["value"] and (med["duration"]["value"] or med["dosage"]["value"]))


def lab_row(text: str, cells: list[str], line: str, panel: str | None):
    m = LAB_ROW_RE.match(text)
    if not m or re.search(r"\b(?:tab|cap|syp|mg\s+\d)", text, re.I) or frequency(text):
        return None
    if not (m["unit"] or m["range"]) and len(cells) < 3:
        return None
    flag = (m["flag"] or "").upper()[:1] or None
    unit = None if (m["unit"] or "-") == "-" else m["unit"]
    return {"test_name": field(m["name"], LIKELY, line), "value": field(m["value"], LIKELY, line),
            "unit": field(unit, LIKELY, line), "reference_range": field(m["range"], LIKELY, line),
            "flag": field(flag, LIKELY, line), "panel_name": field(panel, LIKELY, line) if panel else EMPTY}


def append_text(record: dict, path: tuple, text: str, line: str, confidence=SURE):
    target = record
    for p in path[:-1]:
        target = target[p]
    old = target[path[-1]]["value"]
    target[path[-1]] = field(f"{old} {text}".strip() if old else text, confidence, line if not old else
                             (target[path[-1]]["evidence"] or line))


TEXT_TARGETS = {"complaint": ("encounter", "chief_complaint"), "history": ("encounter", "history_of_present_illness"),
                "findings": ("encounter", "examination_findings"), "course": ("encounter", "hospital_course"),
                "advice": ("encounter", "instructions"), "follow_up": ("encounter", "follow_up"),
                "conclusion": ("report_conclusion",), "investigations": ("encounter", "treatment_plan"),
                "condition": ("notes",)}
FIRST_WORD = {"patient_id": ("patient", "hospital_patient_id"), "mobile": ("patient", "mobile"),
              "abha": ("patient", "abha_number"), "reg": ("doctor", "registration_number")}
DATE_FIELDS = {"dob": ("patient", "date_of_birth", SURE), "admitted": ("encounter", "admission_date", LIKELY),
               "discharged": ("encounter", "discharge_date", LIKELY)}


def is_label_cell(cell: str) -> bool:
    m = LABEL_RE.match(cell + ": ")
    return bool(m) and m.end() == len(cell) + 2 and label_key(m) != "ignore"


def table_row(cells: list[str]) -> tuple[list[str], list[str]]:
    """Cells of one form row -> (cells with tick marks resolved, ticked options).

    A tick normally follows its option ("Mr | ✓ | Mrs", "Serum | ✓ | Smear"); before a group of one-letter
    choices it marks the next one ("Gender | ✓ | M | F | O"). Unticked one-letter choice groups are dropped.
    """
    # "M F O" read as one cell: split it so only the ticked choice survives
    cells = [part for c in cells for part in (c.split() if all(t.upper() in CHOICES for t in c.split()) else [c])]
    ticked, keep = [], [True] * len(cells)
    for i, c in enumerate(cells):
        if not TICK_RE.match(c):
            continue
        keep[i] = False
        nxt = cells[i + 1] if i + 1 < len(cells) else ""
        prev = cells[i - 1] if i else ""
        if nxt and len(nxt) <= 2 and not TICK_RE.match(nxt) and (not prev or is_label_cell(prev) or len(prev) > 2):
            target = i + 1
        elif prev and not TICK_RE.match(prev):
            target = i - 1
        else:
            continue
        ticked.append(target)
    out = []
    i = 0
    while i < len(cells):
        # a run of short choices (M F O, Y N): keep only the ticked ones
        j = i
        while j < len(cells) and (not keep[j] or len(cells[j]) <= 2) and not cells[j].isdigit():
            j += 1
        run = range(i, j)
        if j - i >= 2 and (any(not keep[k] for k in run) or all(cells[k].upper() in CHOICES for k in run)):
            out += [cells[k] for k in run if k in ticked]
            i = j
            continue
        if keep[i]:
            out.append(cells[i])
        i += 1
    return out, [cells[k] for k in ticked]


def normalize(text: str) -> tuple[str, list[str]]:
    """Engine 3 markdown -> engine 2 style lines (cells separated by tabs); also returns the ticked options."""
    lines, ticked = [], []
    for raw in text.replace("\r", "").split("\n"):
        line = raw.strip().replace("**", "")
        if re.fullmatch(r"\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?", line):
            continue  # markdown table separator
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^[-*•]\s+(?=\S)", "", line)
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
        else:
            cells = [c.strip() for c in line.split("\t")]
            if len(cells) == 1:  # ticks inside running text: "Mr ✓ Mrs", "✓ Serum"
                cells = [c.strip() for c in re.split(rf"\s*([{TICKS}])\s*", line)]
        cells = [BARE_LABEL_RE.sub(r"\1: ", c) for c in cells if c]
        if not any(TICK_RE.match(c) for c in cells) and not line.startswith("|"):
            lines.append("\t".join(cells) if len(cells) > 1 or "\t" in line else BARE_LABEL_RE.sub(r"\1: ", line))
            continue
        cells, row_ticks = table_row(cells)
        ticked = list(dict.fromkeys(ticked + row_ticks))
        # "First Name | MANIKANDAN" -> "First Name: MANIKANDAN" so the label rules apply
        parts, k = [], 0
        while k < len(cells):
            if is_label_cell(cells[k]):
                label, value = cells[k], []
                k += 1
                while k < len(cells) and not is_label_cell(cells[k]):
                    value.append(cells[k])
                    k += 1
                parts.append(f"{label}: {' '.join(value)}".rstrip())
            else:
                parts.append(cells[k])
                k += 1
        lines.append("\t".join(parts))
    return "\n".join(lines), ticked


def parse(text: str) -> dict:
    """OCR text -> dict shaped like extraction.Extraction[AIField]."""
    record = {
        "document_type": "other", "document_date": EMPTY,
        "patient": {k: EMPTY for k in ("name", "age", "gender", "date_of_birth", "mobile", "abha_number", "hospital_patient_id")},
        "doctor": {k: EMPTY for k in ("name", "registration_number", "qualification", "specialization", "facility_name")},
        "encounter": {k: EMPTY for k in ("visit_date", "admission_date", "discharge_date", "chief_complaint",
                                         "history_of_present_illness", "examination_findings", "hospital_course",
                                         "treatment_plan", "follow_up", "instructions")},
        "diagnoses": [], "allergies": [], "vitals": [], "medications": [], "lab_results": [], "immunizations": [],
        "report_conclusion": EMPTY, "notes": EMPTY,
    }
    text, ticked = normalize(text)
    lines = []
    for raw in text.replace("\r", "").split("\n"):
        cells = [c.strip() for c in raw.split("\t") if c.strip()]
        joined = " ".join(cells)
        if joined and not NOISE_RE.search(joined):
            lines.append((joined, cells))
        elif joined and re.match(r"^#?\s*medicine\b", joined, re.I):
            lines.append(("Rx", ["Rx"]))  # a medicine table header starts the medicine section

    section, panel, current_med, seen_patient = None, None, None, False
    in_form = False  # inside a printed form block ("PATIENT INFORMATION"): empty boxes, no free-text sections
    for i, (line, cells) in enumerate(lines):
        # facility = first line, before any doctor/patient line
        if i == 0 and not re.match(r"^\s*dr\.?\s", line, re.I):
            record["doctor"]["facility_name"] = field(re.split(r"\s+-\s+", line)[0], LIKELY, line)
            continue
        heading = next((k for k, rx in HEADING_RE.items() if rx.match(line)), None)
        if heading:
            if not in_form or heading == "meds":
                section, current_med = heading, None
            continue  # in a form, a heading alone on its line is an empty box ("Provisional Diagnosis")
        if re.search(r"discharge\s*summary", line, re.I):
            record["document_type"] = "discharge_summary"
            continue  # the title, or a "Discharge summary (continued)" page header
        if re.fullmatch(r"[A-Z][A-Z0-9 /()&,-]{5,}", line) and not LABEL_RE.search(line):
            if FORM_SECTION_RE.search(line):
                panel, section, current_med, in_form = None, None, None, True  # "PATIENT INFORMATION", "REFERRING DOCTOR"
            elif in_form and not PANEL_WORDS_RE.search(line):
                pass  # a value filled in capitals on a form ("TAMBARAM"), not a lab panel
            else:
                panel, section, in_form = line.strip(), "lab", False  # an upper-case lab panel title
            continue
        if (re.match(r"^\s*dr\.?\s", line, re.I) or (REG_RE.search(line) and not seen_patient)
                or re.fullmatch(rf"[\s(),.]*(?:(?:{QUALIFICATIONS})[\s(),.]*)+", line)):  # "(MBBS, MD)" under a signature
            parse_doctor(line, record, SURE if not record["doctor"]["name"]["value"] else LIKELY)
            continue

        segs = segments(line)
        labelled = [s for s in segs if s[0]]
        if labelled and section in ("meds", "lab") and not any(k in ("advice", "follow_up", "investigations", "conclusion",
                                                                     "diagnosis") for k, _ in labelled):
            labelled = []  # e.g. "TSH: 8.9" inside a lab table stays a lab row
        if labelled:
            current_med = None
            for key, val in segs:
                if key is None:
                    if val and section in TEXT_TARGETS:
                        append_text(record, TEXT_TARGETS[section], val, line)
                    continue
                seen_patient = seen_patient or key in ("patient", "age_sex", "patient_id")
                section = key if key in TEXT_TARGETS or key == "diagnosis" else None
                if key in ("first_name", "middle_name", "last_name"):
                    seen_patient = True
                    if val:
                        append_text(record, ("patient", "name"), val, line, LIKELY)
                elif key in ("patient", "age_sex", "age", "gender"):
                    age, gender, name = parse_age_sex(val)
                    conf = SURE
                    if key == "patient":
                        record["patient"]["name"] = field(name or val, SURE if not age else LIKELY, line)
                        conf = LIKELY
                    bare = re.match(r"\s*(\d{1,3})\b(?!\s*[-/.\d])", val) if key == "age" else None
                    if not age and bare:
                        age, conf = f"{bare[1]} years", LIKELY  # bare number in an "Age" box
                    if gender is None and key == "gender" and val.strip().lower() in GENDERS:
                        gender = GENDERS[val.strip().lower()]
                    if age:
                        record["patient"]["age"] = field(age, conf, line)
                    if gender:
                        record["patient"]["gender"] = field(gender, conf, line)
                elif key in FIRST_WORD:
                    group, name = FIRST_WORD[key]
                    record[group][name] = field(val.split()[0], SURE, line)
                elif key in DATE_FIELDS:
                    group, name, conf = DATE_FIELDS[key]
                    record[group][name] = field(iso_date(val) or val, conf, line)
                    if key == "discharged":
                        record["document_date"] = field(iso_date(val) or val, LIKELY, line)
                elif key in ("date", "reported", "collected"):
                    d = iso_date(val)
                    if d and (key != "collected" or not record["document_date"]["value"]):
                        record["document_date"] = field(d, LIKELY, line)
                        if key == "date":
                            record["encounter"]["visit_date"] = field(d, LIKELY, line)
                elif key == "doctor":
                    parse_doctor(val if val.lower().startswith("dr") else "Dr. " + val, record)
                elif key == "diagnosis":
                    split_diagnoses(val, line, record)
                elif key == "vitals":
                    add_vitals(val, line, record)
                elif key == "allergy":
                    for a in re.split(r"[;,]", val):
                        if a.strip() and not re.fullmatch(r"\s*(nil|none|nkda|no known.*)\s*", a, re.I):
                            record["allergies"].append({"substance": field(a, SURE, line), "reaction": EMPTY})
                elif key in TEXT_TARGETS:
                    append_text(record, TEXT_TARGETS[key], val, line)
            if re.search(r"\b(temp|bp|pulse|spo\s*2|wt|weight)\b", line, re.I):
                add_vitals(line, line, record)
            for name, val, unit in LAB_INLINE_RE.findall(line):
                if not any(re.search(p, f"{name} {val}", re.I) for _, p, _ in VITAL_PATTERNS):
                    record["lab_results"].append({"test_name": field(name, LIKELY, line), "value": field(val, LIKELY, line),
                                                  "unit": field(unit, LIKELY, line), "reference_range": EMPTY,
                                                  "flag": EMPTY, "panel_name": EMPTY})
            continue

        # unlabelled lines: medicines, lab rows, vitals, or text of the current section
        if re.match(r"^\s*(?:r/?x)\b\s*$", line, re.I):
            section, current_med = "meds", None
            continue
        if section == "meds" or (section is None and not in_form and MED_START_RE.match(line) and re.search(rf"\b(?:{FORMS})\b", line, re.I)):
            section = "meds"
            if med_starts(line, cells):
                current_med = build_med(line, cells, line)
                record["medications"].append(current_med)
                continue
            if current_med and (not med_is_complete(current_med) or re.match(r"^\s*\d", line)):
                extend_med(current_med, line, line)
                continue
            if len(line.split()) <= 2:
                continue  # leftovers of a split table header such as "Days"
            section = "advice"  # free text after the medicines, e.g. "Steam inhalation twice daily"
            append_text(record, ("encounter", "follow_up" if FOLLOW_RE.match(line) else "instructions"), line, line, LIKELY)
            continue
        row = lab_row(line, cells, line, panel)
        if row:
            record["lab_results"].append(row)
            section = "lab"
            continue
        if re.search(r"\bc/o\b", line, re.I):
            append_text(record, ("encounter", "chief_complaint"), re.sub(r"^.*?c/o\s*", "", line, flags=re.I), line)
            continue
        if re.search(r"\b(temp|bp|pulse|spo\s*2|wt|weight)\b\s*[:.]?\s*\d", line, re.I) and section not in ("course",):
            add_vitals(line, line, record)
            if section != "condition":
                continue
        if section == "diagnosis":
            split_diagnoses(line, line, record)
        elif FOLLOW_RE.match(line) and (section == "advice" or section not in TEXT_TARGETS):
            append_text(record, ("encounter", "follow_up"), line, line, LIKELY)
        elif section in TEXT_TARGETS:
            append_text(record, TEXT_TARGETS[section], line, line, LIKELY)

    if ticked:
        # Ticked boxes have no field of their own (specimen type, title...): list them for the reviewer
        record["notes"] = field("; ".join(filter(None, [record["notes"]["value"], "Ticked: " + ", ".join(ticked)])),
                                LIKELY, "Ticked: " + ", ".join(ticked))
        letters = {t.upper() for t in ticked if t.upper() in ("M", "F", "O", "MALE", "FEMALE")}
        if not record["patient"]["gender"]["value"] and len(letters) == 1:
            g = letters.pop()[0]
            record["patient"]["gender"] = field(g, GUESS, f"Gender ✓ {g}")
        if not record["patient"]["gender"]["value"]:
            title = next((t for t in ticked if t.lower().rstrip(".") in ("mr", "mrs", "ms", "miss")), None)
            if title:
                record["patient"]["gender"] = field("M" if title.lower().startswith("mr") and title.lower() != "mrs"
                                                    else "F", GUESS, f"{title} ✓")

    # document type when no explicit title said so
    if record["document_type"] == "other":
        if len(record["lab_results"]) >= 2 and not record["medications"]:
            record["document_type"] = "lab_report"
        elif record["medications"]:
            record["document_type"] = "prescription"
        elif record["diagnoses"] or record["encounter"]["chief_complaint"]["value"]:
            record["document_type"] = "opd_consultation"
        elif any(v["value"] for v in record["encounter"].values()):
            record["document_type"] = "clinical_note"
    return record
