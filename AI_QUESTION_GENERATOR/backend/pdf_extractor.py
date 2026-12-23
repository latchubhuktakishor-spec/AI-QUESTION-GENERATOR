"""
pdf_extractor.py
Extracts text from PDF documents (using PyMuPDF) and TXT files.
Uses simple, beginner-friendly rule-based parsing to identify:
1. Syllabus units (supports ANY number of units: 3, 4, 5, 6, etc.) and topics.
2. Previous-year examination questions and their marks.
"""

import os
import re
import pymupdf


ROMAN_MAP = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
    "X": 10,
    "XI": 11,
    "XII": 12,
}

# Matches headings like:
#   UNIT - I: Introduction to Python
#   Unit 2 – Data Structures
#   UNIT III
#   Module 4: Databases
#   Chapter 1 - Basics
UNIT_HEADING_PATTERN = re.compile(
    r"^\s*(?:UNIT|MODULE|CHAPTER)\s*[-–—:.]?\s*([IVX]{1,4}|\d{1,2})\s*(?:[-–—:.]\s*(.*))?$",
    re.IGNORECASE,
)

# Noise lines to skip when parsing syllabus or question papers
NOISE_PATTERNS = [
    re.compile(r"^\s*page\s+\d+(?:\s+of\s+\d+)?\s*$", re.IGNORECASE),
    re.compile(r"^\s*[-_=*]{3,}\s*$"),
    re.compile(r"^\s*max(?:imum)?\.?\s*marks\b", re.IGNORECASE),
    re.compile(r"^\s*time\s*[:\-]", re.IGNORECASE),
    re.compile(r"^\s*duration\s*[:\-]", re.IGNORECASE),
    re.compile(r"^\s*note\s*[:\-]?\s*answer\s+all", re.IGNORECASE),
    re.compile(r"^\s*answer\s+any\s+", re.IGNORECASE),
    re.compile(r"^\s*instructions?\s*[:\-]?\s*$", re.IGNORECASE),
    re.compile(r"^\s*all\s+questions\s+carry", re.IGNORECASE),
    re.compile(r"^\s*(?:part|section)\s*[-–—:]?\s*[A-D]\b", re.IGNORECASE),
]

# Matches numbered questions like:
#   1. Explain OOP concepts. [10]
#   Q1. Define inheritance. (5 marks)
#   Q.2) What is polymorphism? [5M]
#   2(a) Explain lists and tuples. [5]
#   (a) Define recursion. (2)
QUESTION_START_PATTERN = re.compile(
    r"^\s*(?:Q\.?\s*(\d{1,2})(?:\s*[\(\.]?\s*([a-zA-Z])\s*[\)\.]?)?|(\d{1,2})(?:\s*\(\s*([a-zA-Z])\s*\)|\s*[\.\)])|\(\s*([a-zA-Z])\s*\))\s*[:\.\-\)]?\s*(.+)$",
    re.IGNORECASE,
)

# Matches marks at the end (or inline) such as [10], (5 Marks), [5M], - 10 Marks
MARKS_PATTERNS = [
    re.compile(r"[\[\(]\s*(\d{1,2})\s*(?:marks?|m|pts?)?\s*[\]\)]\s*$", re.IGNORECASE),
    re.compile(r"[-–—]\s*(\d{1,2})\s*(?:marks?|m)\s*$", re.IGNORECASE),
    re.compile(r"(\d{1,2})\s*(?:marks?)\s*$", re.IGNORECASE),
]


def roman_or_int_to_int(value):
    """Convert a Roman numeral (I..XII) or digit string to an integer."""
    val = str(value).strip().upper()
    if val.isdigit():
        return int(val)
    return ROMAN_MAP.get(val)


def extract_text_from_file(file_path):
    """
    Extract plain text from a PDF (using PyMuPDF) or TXT file.
    Raises ValueError with a friendly message if the file cannot be read or is empty.
    """
    if not os.path.exists(file_path):
        raise ValueError("Uploaded file could not be found on the server.")

    ext = os.path.splitext(file_path)[1].lower()

    if ext == ".txt":
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            with open(file_path, "r", encoding="latin-1") as f:
                text = f.read()
        text = text.strip()
        if not text:
            raise ValueError("The uploaded TXT file is empty.")
        return text

    if ext == ".pdf":
        try:
            doc = pymupdf.open(file_path)
        except Exception as exc:
            print(f"[PDF ERROR] Cannot open PDF {file_path}: {exc}")
            raise ValueError("Invalid or corrupted PDF file. Please upload a valid PDF document.")

        try:
            pages_text = []
            for page in doc:
                page_text = page.get_text("text")
                if page_text:
                    pages_text.append(page_text)
        except Exception as exc:
            print(f"[PDF ERROR] Failed extracting text from {file_path}: {exc}")
            raise ValueError("Could not extract text from this PDF file.")
        finally:
            doc.close()

        full_text = "\n".join(pages_text).strip()
        if not full_text:
            raise ValueError(
                "No readable text found in this PDF. It may be a scanned image PDF. "
                "Please upload a text-based PDF."
            )
        return full_text

    raise ValueError("Unsupported file format. Please upload a PDF or TXT file.")


def is_noise_line(line):
    """Check whether a line is a header/footer/instruction rather than content."""
    stripped = line.strip()
    if not stripped:
        return True
    for pattern in NOISE_PATTERNS:
        if pattern.match(stripped):
            return True
    return False


def split_topics_line(line):
    """Split a syllabus content line into clean individual topics."""
    # Remove leading bullet characters
    cleaned = re.sub(r"^\s*[•●▪◦\-*–—]+\s*", "", line).strip()
    if not cleaned:
        return []

    # Ignore pure metadata lines like "Hours: 8" or "CO1: Understand..."
    if re.match(r"^(?:hours?|lectures?|periods?|co\d|total\s+hours)\s*[:\-]", cleaned, re.IGNORECASE):
        return []

    # If line contains semicolons or multiple comma-separated phrases, split cleanly
    if ";" in cleaned:
        parts = [p.strip(" .") for p in cleaned.split(";")]
    elif cleaned.count(",") >= 2 and len(cleaned) > 40:
        parts = [p.strip(" .") for p in cleaned.split(",")]
    else:
        parts = [cleaned.strip(" .")]

    return [p for p in parts if len(p) >= 2]


def parse_syllabus_text(raw_text):
    """
    Parse syllabus text into a list of units with any number of units.
    Returns:
      {
        "units": [
          {"unit_number": 1, "unit_name": "...", "topics": ["...", "..."]},
          ...
        ],
        "unit_count": N,
        "notes": [...]
      }
    """
    lines = [ln.rstrip() for ln in raw_text.splitlines()]
    units = []
    current_unit = None
    notes = []

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        # Check if this line starts a new Unit / Module / Chapter
        match = UNIT_HEADING_PATTERN.match(line)
        if match:
            unit_num = roman_or_int_to_int(match.group(1))
            unit_title = (match.group(2) or "").strip(" :-–—.")

            # Save the previous unit
            if current_unit:
                units.append(current_unit)

            if unit_num is None:
                unit_num = len(units) + 1

            # Remove trailing "(8 Hours)" style annotations from unit titles
            unit_title = re.sub(r"\(\s*\d+\s*(?:hrs?|hours?|lectures?)\s*\)\s*$", "", unit_title, flags=re.IGNORECASE).strip()

            current_unit = {
                "unit_number": unit_num,
                "unit_name": unit_title if unit_title else f"Unit {unit_num}",
                "topics": [],
            }
            continue

        # Skip page numbers and generic separators
        if re.match(r"^\s*page\s+\d+", line, re.IGNORECASE) or re.match(r"^\s*[-_=*]{3,}\s*$", line):
            continue

        if current_unit is not None:
            # If the unit name was generic ("Unit 1") and the very next short line looks like a title
            if (
                current_unit["unit_name"] == f"Unit {current_unit['unit_number']}"
                and not current_unit["topics"]
                and len(line) <= 70
                and "," not in line
                and ";" not in line
                and not line.startswith(("-", "•", "*"))
            ):
                current_unit["unit_name"] = line.strip(" :-–—.")
                continue

            # Ignore stop markers like "Textbooks:", "Reference Books:", "Course Outcomes:"
            if re.match(r"^(?:text\s*books?|references?|reference\s+books?|course\s+outcomes?|suggested\s+readings?)\b", line, re.IGNORECASE):
                units.append(current_unit)
                current_unit = None
                continue

            topics = split_topics_line(line)
            current_unit["topics"].extend(topics)

    if current_unit:
        units.append(current_unit)

    # Deduplicate units by unit_number (keep first occurrence and merge topics)
    merged = {}
    for unit in units:
        num = unit["unit_number"]
        if num not in merged:
            merged[num] = unit
        else:
            existing_topics_lower = {t.lower() for t in merged[num]["topics"]}
            for t in unit["topics"]:
                if t.lower() not in existing_topics_lower:
                    merged[num]["topics"].append(t)
                    existing_topics_lower.add(t.lower())

    final_units = [merged[k] for k in sorted(merged.keys())]

    # Deduplicate topics inside each unit while keeping order
    for unit in final_units:
        seen = set()
        clean_topics = []
        for topic in unit["topics"]:
            key = topic.lower().strip()
            if key and key not in seen:
                seen.add(key)
                clean_topics.append(topic.strip())
        unit["topics"] = clean_topics

    if not final_units:
        notes.append(
            "No unit headings (such as 'UNIT 1:', 'Unit - I', or 'Module 1:') were automatically detected. "
            "You can add the units and topics manually below before saving."
        )

    return {
        "units": final_units,
        "unit_count": len(final_units),
        "notes": notes,
    }


def extract_marks_and_clean(text):
    """Pull marks from a question line if present, returning (clean_text, marks_or_none)."""
    cleaned = text.strip()
    found_marks = None

    for pattern in MARKS_PATTERNS:
        m = pattern.search(cleaned)
        if m:
            try:
                val = int(m.group(1))
                if 1 <= val <= 50:
                    found_marks = val
                    cleaned = cleaned[: m.start()].strip(" -–—:;,")
                    break
            except ValueError:
                pass

    return cleaned, found_marks


def parse_questions_text(raw_text):
    """
    Extract individual questions and marks from previous-year paper text.
    Returns a list of dicts: [{"question_text": "...", "marks": 5}, ...]
    """
    lines = [ln.rstrip() for ln in raw_text.splitlines()]
    questions = []
    current_lines = []
    current_unit_hint = None

    def flush_current():
        nonlocal current_lines
        if not current_lines:
            return
        combined = " ".join(part.strip() for part in current_lines if part.strip())
        combined = re.sub(r"\s+", " ", combined).strip()
        current_lines = []

        # Skip OR separators or very short fragments
        if combined.upper() in ("OR", "(OR)", "AND"):
            return
        if len(combined) < 10:
            return

        q_text, marks = extract_marks_and_clean(combined)
        if len(q_text) < 8:
            return

        # Skip lines that are just header metadata even after cleanup
        if re.match(r"^(?:college|university|department|subject|branch|semester|date|roll\s+no|reg\.?\s*no|total\s+marks)\s*[:\-]", q_text, re.IGNORECASE):
            return

        questions.append({
            "question_text": q_text,
            "marks": marks if marks is not None else 5,
            "unit_hint": current_unit_hint,
        })

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        # Detect optional unit hint in previous-year paper (e.g., "UNIT 1" or "Unit - II")
        unit_match = UNIT_HEADING_PATTERN.match(line)
        if unit_match:
            flush_current()
            current_unit_hint = roman_or_int_to_int(unit_match.group(1))
            continue

        # Standalone "OR" divides alternative questions
        if re.match(r"^\(?OR\)?$", line, re.IGNORECASE):
            flush_current()
            continue

        # Skip common headers / instructions
        if is_noise_line(line):
            flush_current()
            continue

        # Check if a new question begins on this line
        q_match = QUESTION_START_PATTERN.match(line)
        if q_match:
            flush_current()
            body = q_match.group(6).strip()
            if body:
                current_lines.append(body)
            continue

        # Continuation line for the current question
        if current_lines:
            current_lines.append(line)

    flush_current()
    return questions
