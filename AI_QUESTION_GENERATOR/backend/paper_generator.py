"""
paper_generator.py
Handles:
1. Equal unit-wise marks distribution (works for ANY number of units).
2. Rule-based question selection strictly inside each unit (never borrows across units).
3. Duplicate avoidance and marks validation.
4. Professional PDF generation using ReportLab.
"""

import os
import random
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    HRFlowable,
)
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT

from database import GENERATED_PAPERS_DIR
from question_analyzer import normalize_text, questions_are_similar


def calculate_equal_distribution(total_marks, units):
    """
    Distribute total_marks equally across all units.
    Remainder marks are spread +1 each to the first units so no marks are ever lost.

    Examples:
      50 marks, 5 units -> 10, 10, 10, 10, 10 (Sum = 50)
      60 marks, 6 units -> 10, 10, 10, 10, 10, 10 (Sum = 60)
      50 marks, 6 units -> 9, 9, 8, 8, 8, 8 (Sum = 50)
    """
    total_marks = int(total_marks)
    if total_marks <= 0:
        raise ValueError("Total marks must be a positive number.")
    if not units:
        raise ValueError("No syllabus units found for the selected subject.")

    num_units = len(units)
    base_marks = total_marks // num_units
    remainder = total_marks % num_units

    distribution = []
    for index, unit in enumerate(units):
        allocated = base_marks + (1 if index < remainder else 0)
        distribution.append({
            "unit_id": unit["id"],
            "unit_number": unit["unit_number"],
            "unit_name": unit["unit_name"],
            "allocated_marks": allocated,
        })

    # Safety check: sum must ALWAYS equal total_marks
    computed_sum = sum(item["allocated_marks"] for item in distribution)
    if computed_sum != total_marks:
        raise ValueError(f"Distribution mismatch: expected {total_marks}, got {computed_sum}.")

    return distribution


def _deduplicate_candidates(candidates):
    """Keep the best representative of each unique question so duplicates never appear."""
    unique = []
    for q in candidates:
        is_dup = False
        for existing in unique:
            if questions_are_similar(q["question_text"], existing["question_text"]):
                is_dup = True
                break
        if not is_dup:
            unique.append(q)
    return unique


def _sort_candidates(candidates, selection_mode, difficulty_filter, seed=None):
    """
    Order candidate questions within a unit based on teacher's selection mode and difficulty.
    Matching difficulty is always prioritized when a specific difficulty is requested.
    """
    rng = random.Random(seed) if seed is not None else random.Random()

    def parse_year(val):
        digits = "".join(ch for ch in str(val or "") if ch.isdigit())
        return int(digits[:4]) if len(digits) >= 4 else 0

    def diff_rank(q):
        if difficulty_filter in ("Mixed", "", None):
            return 0
        return 0 if (q.get("difficulty") or "Medium").lower() == difficulty_filter.lower() else 1

    def sort_key(q):
        freq = int(q.get("frequency") or 1)
        year = parse_year(q.get("exam_year"))
        jitter = rng.random() if seed is not None else 0

        if selection_mode == "Most Repeated Questions":
            return (diff_rank(q), -freq, -year, jitter)
        elif selection_mode == "Recent Previous-Year Questions":
            return (diff_rank(q), -year, -freq, jitter)
        else:
            # Mixed Questions: balance frequency, recency, and variety
            score = (freq * 2) + (year - 2000) * 0.1 + (jitter * 3.0)
            return (diff_rank(q), -score)

    return sorted(candidates, key=sort_key)


def _select_subset_for_target(candidates, target_marks):
    """
    Choose a subset of questions whose marks sum as close as possible to target_marks
    (never exceeding target_marks), strongly preferring earlier (higher-ranked) questions.
    Returns (selected_questions_list, achieved_marks).
    """
    if target_marks <= 0 or not candidates:
        return [], 0

    # Dynamic programming table: sum_value -> (score, chosen_indices)
    # Earlier items in `candidates` get a higher priority weight.
    n = len(candidates)
    dp = {0: (0.0, [])}

    for idx, q in enumerate(candidates):
        marks = int(q.get("marks") or 0)
        if marks <= 0 or marks > target_marks:
            continue

        # Higher priority for items earlier in the ranked list
        priority = float(n - idx) + (int(q.get("frequency") or 1) * 0.5)
        new_states = {}

        for current_sum, (current_score, chosen) in dp.items():
            next_sum = current_sum + marks
            if next_sum <= target_marks:
                next_score = current_score + priority
                prev_best = dp.get(next_sum)
                cand_best = new_states.get(next_sum)
                if (prev_best is None or next_score > prev_best[0]) and (
                    cand_best is None or next_score > cand_best[0]
                ):
                    new_states[next_sum] = (next_score, chosen + [idx])

        dp.update(new_states)

    # Exact match is always preferred if achievable
    if target_marks in dp:
        chosen_indices = dp[target_marks][1]
        return [candidates[i] for i in chosen_indices], target_marks

    # Otherwise return the closest achievable sum below target_marks
    best_sum = max(dp.keys())
    chosen_indices = dp[best_sum][1]
    return [candidates[i] for i in chosen_indices], best_sum


def generate_question_paper(
    units,
    questions_by_unit,
    total_marks,
    selection_mode="Most Repeated Questions",
    difficulty="Mixed",
    seed=None,
):
    """
    Build a unit-wise question paper strictly using real questions from each unit.
    Never invents questions and never moves questions from one unit to another.
    """
    distribution = calculate_equal_distribution(total_marks, units)
    paper_units = []
    warnings = []
    total_achieved = 0
    global_seen_norms = set()

    for dist_item in distribution:
        unit_id = dist_item["unit_id"]
        target = dist_item["allocated_marks"]
        raw_candidates = questions_by_unit.get(unit_id, [])

        # Remove duplicates within this unit AND across previously picked units
        ordered = _sort_candidates(raw_candidates, selection_mode, difficulty, seed=seed)
        deduped = _deduplicate_candidates(ordered)
        filtered = [q for q in deduped if normalize_text(q["question_text"]) not in global_seen_norms]

        selected, achieved = _select_subset_for_target(filtered, target)

        for q in selected:
            global_seen_norms.add(normalize_text(q["question_text"]))

        # Check difficulty fallback notice
        if difficulty not in ("Mixed", "", None) and selected:
            non_matching = [
                q for q in selected if (q.get("difficulty") or "Medium").lower() != difficulty.lower()
            ]
            if non_matching:
                warnings.append(
                    f"Unit {dist_item['unit_number']} ({dist_item['unit_name']}): "
                    f"Included {len(non_matching)} question(s) of another difficulty level from the same unit "
                    f"because insufficient '{difficulty}' questions were available."
                )

        # Check marks shortfall warning
        if achieved < target:
            missing = target - achieved
            if not raw_candidates:
                warnings.append(
                    f"Unit {dist_item['unit_number']} ({dist_item['unit_name']}): "
                    f"No previous-year questions are assigned to this unit yet (missing {missing} marks)."
                )
            else:
                warnings.append(
                    f"Unit {dist_item['unit_number']} ({dist_item['unit_name']}): "
                    f"Insufficient matching questions to reach {target} marks "
                    f"(allocated {achieved}/{target} marks, missing {missing} marks)."
                )

        formatted_questions = [
            {
                "id": q.get("id"),
                "question_text": q["question_text"],
                "marks": int(q["marks"]),
                "exam_year": str(q.get("exam_year", "")),
                "difficulty": q.get("difficulty", "Medium"),
                "frequency": int(q.get("frequency", 1)),
                "unit_id": unit_id,
                "unit_number": dist_item["unit_number"],
                "unit_name": dist_item["unit_name"],
            }
            for q in selected
        ]

        total_achieved += achieved
        paper_units.append({
            "unit_id": unit_id,
            "unit_number": dist_item["unit_number"],
            "unit_name": dist_item["unit_name"],
            "allocated_marks": target,
            "achieved_marks": achieved,
            "questions": formatted_questions,
        })

    is_complete = (total_achieved == int(total_marks)) and (
        all(u["achieved_marks"] == u["allocated_marks"] for u in paper_units)
    )

    if total_achieved != int(total_marks):
        warnings.append(
            f"Total paper marks validation: Achieved {total_achieved} marks out of {int(total_marks)} required marks. "
            f"Upload more previous-year questions or edit the paper before finalizing."
        )

    return {
        "distribution": distribution,
        "units": paper_units,
        "total_marks": int(total_marks),
        "achieved_marks": total_achieved,
        "is_complete": is_complete,
        "warnings": warnings,
        "analysis_method": "Rule-Based Analysis (Keyword Matching & Frequency Counting)",
    }


def validate_paper_marks(paper_units, expected_total_marks):
    """Re-validate unit-wise and total marks after teacher edits."""
    errors = []
    computed_total = 0

    for unit in paper_units:
        unit_sum = 0
        for q in unit.get("questions", []):
            marks = int(q.get("marks", 0))
            if marks <= 0:
                errors.append(
                    f"Unit {unit['unit_number']}: Question marks must be greater than 0."
                )
            unit_sum += marks
        unit["achieved_marks"] = unit_sum
        computed_total += unit_sum
        if unit_sum != int(unit.get("allocated_marks", 0)):
            errors.append(
                f"Unit {unit['unit_number']} ({unit.get('unit_name', '')}): "
                f"Has {unit_sum} marks, expected {unit.get('allocated_marks', 0)} marks."
            )

    if computed_total != int(expected_total_marks):
        errors.append(
            f"Total marks mismatch: Current total is {computed_total}, expected {int(expected_total_marks)}."
        )

    return {
        "is_valid": len(errors) == 0,
        "computed_total": computed_total,
        "expected_total": int(expected_total_marks),
        "errors": errors,
    }


def build_question_paper_pdf(paper_meta, paper_units, output_filename=None):
    """
    Generate a clean, printable Question Paper PDF using ReportLab.
    Saves the PDF inside generated_papers/ and returns (filename, full_path).
    """
    os.makedirs(GENERATED_PAPERS_DIR, exist_ok=True)

    if not output_filename:
        safe_code = "".join(
            ch for ch in str(paper_meta.get("subject_code", "PAPER")) if ch.isalnum() or ch in ("_", "-")
        )
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"{safe_code}_{paper_meta.get('exam_type', 'Exam')}_{timestamp}.pdf"

    output_filename = os.path.basename(output_filename)
    full_path = os.path.join(GENERATED_PAPERS_DIR, output_filename)

    doc = SimpleDocTemplate(
        full_path,
        pagesize=A4,
        leftMargin=0.65 * inch,
        rightMargin=0.65 * inch,
        topMargin=0.6 * inch,
        bottomMargin=0.6 * inch,
        title=f"{paper_meta.get('subject_name', 'Question Paper')} - {paper_meta.get('exam_type', '')}",
    )

    styles = getSampleStyleSheet()
    college_style = ParagraphStyle(
        "CollegeTitle",
        parent=styles["Heading1"],
        fontSize=15,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "SubTitle",
        parent=styles["Normal"],
        fontSize=11,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#4C1D95"),
        fontName="Helvetica-Bold",
        spaceAfter=6,
    )
    meta_style = ParagraphStyle(
        "MetaText",
        parent=styles["Normal"],
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor("#1E293B"),
    )
    section_style = ParagraphStyle(
        "SectionHeader",
        parent=styles["Heading2"],
        fontSize=11.5,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#FFFFFF"),
        backColor=colors.HexColor("#2563EB"),
        spaceBefore=12,
        spaceAfter=6,
    )
    unit_style = ParagraphStyle(
        "UnitHeader",
        parent=styles["Heading3"],
        fontSize=10.5,
        leading=13,
        textColor=colors.HexColor("#4C1D95"),
        spaceBefore=8,
        spaceAfter=4,
    )
    question_style = ParagraphStyle(
        "QuestionText",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#111827"),
    )
    marks_style = ParagraphStyle(
        "MarksText",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        alignment=TA_RIGHT,
        fontName="Helvetica-Bold",
        textColor=colors.HexColor("#1E3A8A"),
    )
    instr_style = ParagraphStyle(
        "Instructions",
        parent=styles["Normal"],
        fontSize=9,
        leading=12,
        textColor=colors.HexColor("#334155"),
    )
    footer_style = ParagraphStyle(
        "FooterNote",
        parent=styles["Normal"],
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#64748B"),
    )

    story = []

    # Title Header
    story.append(Paragraph(str(paper_meta.get("college_name", "College Examination")).upper(), college_style))
    exam_type = str(paper_meta.get("exam_type", "Examination")).upper()
    academic_year = str(paper_meta.get("academic_year", ""))
    story.append(Paragraph(f"{exam_type} EXAMINATION {('— ' + academic_year) if academic_year else ''}", subtitle_style))

    # Metadata box table
    meta_rows = [
        [
            Paragraph(f"<b>Subject:</b> {paper_meta.get('subject_name', '')}", meta_style),
            Paragraph(f"<b>Subject Code:</b> {paper_meta.get('subject_code', '')}", meta_style),
        ],
        [
            Paragraph(f"<b>Branch:</b> {paper_meta.get('branch', '')}", meta_style),
            Paragraph(f"<b>Semester:</b> {paper_meta.get('semester', '')}", meta_style),
        ],
        [
            Paragraph(f"<b>Duration:</b> {paper_meta.get('duration_hours', '')}", meta_style),
            Paragraph(f"<b>Maximum Marks:</b> {paper_meta.get('total_marks', '')}", meta_style),
        ],
    ]
    meta_table = Table(meta_rows, colWidths=[3.9 * inch, 3.0 * inch])
    meta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F1F5F9")),
        ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 8))

    # General Instructions
    story.append(Paragraph("<b>Instructions:</b>", instr_style))
    story.append(Paragraph("1. Read all questions carefully before answering.", instr_style))
    story.append(Paragraph("2. Marks for each question are indicated on the right side.", instr_style))
    story.append(Paragraph("3. Equal unit-wise marks distribution has been applied across all syllabus units.", instr_style))
    story.append(Spacer(1, 6))
    story.append(HRFlowable(width="100%", thickness=1, color=colors.HexColor("#2563EB")))

    # Split units into Section A (first half) and Section B (second half)
    total_units = len(paper_units)
    split_index = (total_units + 1) // 2 if total_units >= 2 else total_units
    sections = [("SECTION A", paper_units[:split_index])]
    if paper_units[split_index:]:
        sections.append(("SECTION B", paper_units[split_index:]))

    q_counter = 1
    for sec_title, sec_units in sections:
        sec_table = Table([[Paragraph(sec_title, section_style)]], colWidths=[6.9 * inch])
        sec_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#2563EB")),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        story.append(Spacer(1, 10))
        story.append(sec_table)

        for unit in sec_units:
            unit_marks = sum(int(q.get("marks", 0)) for q in unit.get("questions", []))
            allocated = unit.get("allocated_marks", unit_marks)
            label = f"Unit {unit.get('unit_number')}: {unit.get('unit_name')} — {allocated} Marks"
            story.append(Paragraph(label, unit_style))

            q_list = unit.get("questions", [])
            if not q_list:
                story.append(Paragraph("<i>(No questions available for this unit.)</i>", instr_style))
                continue

            rows = []
            for q in q_list:
                q_text = str(q.get("question_text", "")).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                q_marks = int(q.get("marks", 0))
                rows.append([
                    Paragraph(f"<b>Q{q_counter}.</b> {q_text}", question_style),
                    Paragraph(f"[{q_marks} Marks]", marks_style),
                ])
                q_counter += 1

            q_table = Table(rows, colWidths=[5.85 * inch, 1.05 * inch])
            q_table.setStyle(TableStyle([
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (0, -1), 4),
                ("RIGHTPADDING", (-1, 0), (-1, -1), 4),
                ("LINEBELOW", (0, 0), (-1, -2), 0.3, colors.HexColor("#E2E8F0")),
            ]))
            story.append(q_table)

    # Footer summary
    story.append(Spacer(1, 16))
    story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#CBD5E1")))
    story.append(Spacer(1, 6))
    actual_sum = sum(
        int(q.get("marks", 0)) for u in paper_units for q in u.get("questions", [])
    )
    story.append(
        Paragraph(
            f"End of Question Paper | Total Marks: {actual_sum} | Generated by AI Question Generator (Rule-Based Analysis)",
            footer_style,
        )
    )

    def add_page_number(canvas_obj, doc_obj):
        canvas_obj.saveState()
        canvas_obj.setFont("Helvetica", 8)
        canvas_obj.setFillColor(colors.HexColor("#64748B"))
        canvas_obj.drawRightString(A4[0] - 0.65 * inch, 0.35 * inch, f"Page {doc_obj.page}")
        canvas_obj.restoreState()

    doc.build(story, onFirstPage=add_page_number, onLaterPages=add_page_number)
    return output_filename, full_path
