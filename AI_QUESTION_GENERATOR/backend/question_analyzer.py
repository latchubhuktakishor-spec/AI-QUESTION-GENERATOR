"""
question_analyzer.py
Performs RULE-BASED question analysis (no external AI API required):
- Text normalization
- Unit matching using syllabus unit names and topics (keyword overlap)
- Difficulty estimation (Easy / Medium / Hard) based on action verbs and marks
- Repeated question detection and frequency counting using token similarity
"""

import re
from database import get_db_connection

# Common English stop words ignored during keyword matching
STOP_WORDS = {
    "a", "an", "the", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with",
    "by", "from", "as", "is", "are", "was", "were", "be", "been", "being", "it", "its",
    "this", "that", "these", "those", "into", "about", "what", "which", "who", "whom",
    "how", "why", "when", "where", "can", "could", "will", "would", "shall", "should",
    "may", "might", "must", "do", "does", "did", "have", "has", "had", "any", "all",
    "give", "write", "explain", "describe", "discuss", "define", "briefly", "detail",
    "short", "note", "notes", "example", "examples", "suitable", "neat", "diagram",
    "between", "using", "used", "use", "their", "them", "they", "your", "you", "two",
    "three", "four", "five", "different", "types", "various", "following", "show",
    "also", "with", "without", "respect", "program", "question", "answer", "marks",
}

EASY_VERBS = (
    "define", "list", "state", "name", "mention", "identify", "what is", "what are",
    "who", "when", "expand", "recall", "short note", "syntax of",
)

HARD_VERBS = (
    "design", "develop", "implement", "evaluate", "analyze", "analyse", "prove",
    "derive", "critically", "optimize", "justify", "construct", "synthesize",
    "compare and contrast", "architect", "debug", "algorithm and program",
)


def normalize_text(text):
    """Lowercase, strip punctuation, and collapse whitespace for comparison."""
    cleaned = text.lower()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def simple_stem(word):
    """Very light suffix trimming so 'trees'/'tree' or 'functions'/'function' match."""
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("ing") and len(word) > 5:
        return word[:-3]
    if word.endswith("ed") and len(word) > 4:
        return word[:-2]
    if word.endswith("es") and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss") and len(word) > 3:
        return word[:-1]
    return word


def extract_keywords(text):
    """Return a set of stemmed keywords excluding stop words."""
    tokens = normalize_text(text).split()
    return {simple_stem(t) for t in tokens if len(t) > 1 and t not in STOP_WORDS}


def estimate_difficulty(question_text, marks=5):
    """Rule-based difficulty classifier using action verbs and marks."""
    lower = question_text.lower()

    if marks <= 2:
        return "Easy"
    if marks >= 10:
        return "Hard"

    for phrase in HARD_VERBS:
        if phrase in lower:
            return "Hard"

    for phrase in EASY_VERBS:
        if phrase in lower:
            return "Easy"

    if marks <= 3:
        return "Easy"
    if marks >= 8:
        return "Hard"
    return "Medium"


def match_question_to_unit(question_text, units_with_topics, unit_hint=None):
    """
    Match a question to the most relevant syllabus unit using keyword/phrase matching.
    units_with_topics: list of dicts [{"id": ..., "unit_number": ..., "unit_name": ..., "topics": [...]}]
    Returns (best_unit_id_or_None, confidence_score_float).
    """
    if not units_with_topics:
        return None, 0.0

    # If the paper explicitly had a heading like "UNIT 2" right above the question, honor it
    if unit_hint is not None:
        for unit in units_with_topics:
            if int(unit["unit_number"]) == int(unit_hint):
                return unit["id"], 1.0

    q_norm = normalize_text(question_text)
    q_keywords = extract_keywords(question_text)

    if not q_keywords:
        return None, 0.0

    best_unit_id = None
    best_score = 0.0

    for unit in units_with_topics:
        score = 0.0

        # Phrase match against unit topics (strong signal)
        for topic in unit.get("topics", []):
            topic_norm = normalize_text(topic)
            if len(topic_norm) >= 4 and topic_norm in q_norm:
                score += 3.0
            else:
                t_kw = extract_keywords(topic)
                if t_kw:
                    overlap = len(q_keywords & t_kw)
                    score += overlap * 1.2

        # Keyword overlap against unit name
        name_norm = normalize_text(unit.get("unit_name", ""))
        if len(name_norm) >= 4 and name_norm in q_norm:
            score += 2.5
        else:
            name_kw = extract_keywords(unit.get("unit_name", ""))
            score += len(q_keywords & name_kw) * 1.5

        if score > best_score:
            best_score = score
            best_unit_id = unit["id"]

    # Require at least a small positive match; do NOT guess randomly
    if best_score < 1.0:
        return None, 0.0

    return best_unit_id, round(best_score, 2)


def jaccard_similarity(set_a, set_b):
    """Calculate similarity between two keyword sets (0.0 to 1.0)."""
    if not set_a or not set_b:
        return 0.0
    intersection = len(set_a & set_b)
    union = len(set_a | set_b)
    return intersection / union if union else 0.0


def questions_are_similar(text_a, text_b, threshold=0.72):
    """Check if two questions are identical or very closely worded duplicates."""
    norm_a = normalize_text(text_a)
    norm_b = normalize_text(text_b)
    if norm_a == norm_b:
        return True
    kw_a = extract_keywords(text_a)
    kw_b = extract_keywords(text_b)
    if not kw_a or not kw_b:
        return False
    return jaccard_similarity(kw_a, kw_b) >= threshold


def recalculate_subject_frequencies(subject_id, db_path=None):
    """
    Analyze all stored questions for a subject and update each question's `frequency`
    column based on how many times it (or a very similar question) appears.
    """
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, question_text, normalized_text FROM questions WHERE subject_id = ? ORDER BY id ASC",
            (subject_id,),
        ).fetchall()

        if not rows:
            return 0

        # Group similar questions together
        groups = []  # each item: {"rep_text": str, "rep_kw": set, "ids": [int, ...]}
        for row in rows:
            q_kw = extract_keywords(row["question_text"])
            placed = False
            for grp in groups:
                if row["normalized_text"] == normalize_text(grp["rep_text"]):
                    grp["ids"].append(row["id"])
                    placed = True
                    break
                if q_kw and grp["rep_kw"] and jaccard_similarity(q_kw, grp["rep_kw"]) >= 0.72:
                    grp["ids"].append(row["id"])
                    placed = True
                    break
            if not placed:
                groups.append({
                    "rep_text": row["question_text"],
                    "rep_kw": q_kw,
                    "ids": [row["id"]],
                })

        # Update frequency count for every question in each group
        repeated_groups = 0
        for grp in groups:
            freq = len(grp["ids"])
            if freq > 1:
                repeated_groups += 1
            for q_id in grp["ids"]:
                conn.execute(
                    "UPDATE questions SET frequency = ? WHERE id = ?",
                    (freq, q_id),
                )

        conn.commit()
        return repeated_groups
    finally:
        conn.close()
