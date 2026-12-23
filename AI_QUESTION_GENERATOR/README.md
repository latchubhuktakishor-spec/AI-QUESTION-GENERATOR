# AI-Based Question Paper Generator

A complete, beginner-friendly, local web application that helps colleges create balanced examination question papers using uploaded syllabus PDFs and previous-year question papers.

> **Important Note on "AI":** This project runs **100% locally with zero paid APIs or external subscriptions**. Question matching, unit assignment, difficulty estimation, and repeated-question detection use transparent **rule-based text analysis** (PyMuPDF text extraction, keyword overlap matching, Jaccard similarity, and frequency counting).

---

## Project Objectives

1. Automate question paper preparation for college faculty.
2. Support different numbers of syllabus units for every subject (e.g., Python: 5 units, Mathematics: 6 units, Physics: 4 units).
3. Distribute total marks equally across all syllabus units (spreading remainder marks evenly so the sum always equals total marks).
4. Analyze previous-year question papers to prioritize frequently repeated or recent questions without inventing fake questions.
5. Enforce strict role-based access control between Teachers and Administrators.
6. Export clean, print-ready examination question paper PDFs using ReportLab.

---

## Technologies Used

- **HTML** — Website structure
- **CSS** — Website styling (white background with blue and purple highlights)
- **JavaScript** — Frontend interactivity and client-side validation (vanilla JS, no frameworks)
- **Python** — Backend programming
- **Flask** — Backend web framework and REST API
- **SQLite** — Local relational database
- **PyMuPDF** — Extracting text from uploaded PDF documents
- **ReportLab** — Generating printable question paper PDFs

---

## Complete Folder Structure

```text
AI_QUESTION_GENERATOR/
│
├── frontend/
│   ├── index.html
│   ├── teacher_login.html
│   ├── teacher_register.html
│   ├── admin_login.html
│   ├── admin_register.html
│   ├── dashboard.html
│   ├── generate.html
│   ├── admin.html
│   │
│   ├── css/
│   │   └── style.css
│   │
│   └── js/
│       └── script.js
│
├── backend/
│   ├── app.py
│   ├── database.py
│   ├── auth.py
│   ├── pdf_extractor.py
│   ├── question_analyzer.py
│   └── paper_generator.py
│
├── database/
│   └── questions.db
│
├── uploads/
│   ├── syllabus/
│   └── previous_papers/
│
├── generated_papers/
│
├── requirements.txt
└── README.md
```

---

## Installation Instructions (Windows)

Open **Command Prompt** or **PowerShell** inside the `AI_QUESTION_GENERATOR` folder:

```powershell
cd AI_QUESTION_GENERATOR
```

### Step 1: Check Python

```powershell
python --version
```

*(If `python` opens the Microsoft Store, use `py` or your full Python path instead.)*

### Step 2: Install Required Python Packages

```powershell
python -m pip install -r requirements.txt
```

Required packages in `requirements.txt`:
- `Flask==3.1.3`
- `Werkzeug==3.1.9`
- `PyMuPDF==2.3`
- `reportlab==5.2.0`

*(SQLite is built directly into Python — no separate install needed.)*

---

## How to Run the Application

From the `AI_QUESTION_GENERATOR` folder, run either:

```powershell
python app.py
```

or:

```powershell
python backend/app.py
```

*(A thin root-level `app.py` wrapper exposes the Flask `app` instance from `backend/app.py` so `flask run` and hosting tools detect the entrypoint automatically.)*

Wait until you see:

```text
  Open in your browser: http://127.0.0.1:5000
  Admin Authorization Code (for adding extra admins): AIQG-ADMIN-2026
```

Then open your browser and visit:

**http://127.0.0.1:5000**

*(Important: Always open the site via `http://127.0.0.1:5000` — do NOT double-click the HTML files directly from File Explorer, because Flask serves the frontend and session cookies together on the same origin.)*

---

## How to Set Up Administrators

1. Click **Admin Login** on the home page, then click **Admin Registration**.
2. **First Admin (Initial Setup):** When no administrator exists in the database yet, you can register the first administrator directly with:
   - Admin Name
   - Email
   - Username
   - Password
   - Confirm Password
3. **Additional Admins (Protected):** Once at least one admin exists, registering another administrator requires either:
   - Being logged in as an existing administrator, **OR**
   - Entering the **Admin Authorization Code** shown in the Flask server terminal (default: `AIQG-ADMIN-2026`; you can customize it by setting the `ADMIN_SETUP_CODE` environment variable in PowerShell before starting Flask: `$env:ADMIN_SETUP_CODE="YOUR-CODE"`).
4. Logged-in teachers are **strictly blocked (HTTP 403 / redirect)** from registering as administrators or opening any admin page/API.

---

## How to Register & Log In as a Teacher

1. Click **Teacher Login** on the home page.
2. Click **Create Teacher Account**.
3. Fill in Full Name, Email, Username, Password, and Confirm Password.
4. After registration succeeds, you are redirected to `teacher_login.html` with a success message.
5. Sign in with your **email or username** and password to open the **Teacher Dashboard**.

---

## How to Upload a Syllabus (Admin Only)

1. Log in on **Admin Login** to open `admin.html`.
2. In **Section A: Upload Syllabus**:
   - Enter College Name, Branch, Academic Year, Semester, Subject Name, and Subject Code.
   - Choose a **text-based Syllabus PDF** (e.g., containing headings like `UNIT 1: ...`, `UNIT - II: ...`, or `Module 1: ...`).
   - Click **Upload Syllabus**.
3. PyMuPDF extracts the text and detects all units automatically — whether the subject has **4, 5, 6, or any other number of units**.
4. Review and edit unit numbers, unit names, and topics (add/remove units if needed).
5. Click **Confirm & Save Syllabus** to store everything in SQLite.

---

## How to Upload Previous-Year Question Papers (Admin Only)

1. In `admin.html`, switch to **Section B: Upload Previous-Year Papers**.
2. Select an existing subject from the dropdown (recommended so questions automatically match that subject's syllabus units) or fill in the academic details.
3. Enter the **Examination Year** (e.g., `2023`, `2024`).
4. Upload a **PDF or TXT** previous-year paper (numbered questions with optional marks like `[10]` or `(5 marks)`).
5. Click **Upload Previous-Year Paper**.
6. The backend extracts questions, assigns matching units using keyword analysis, estimates difficulty, and recalculates repeated-question frequencies across all papers for that subject.
7. Go to **Section C: Manage Uploaded Documents** to **View**, **Process** (re-analyze), or **Delete** any uploaded syllabus or previous-year paper. Clicking **View** on a previous-year paper lets you manually edit text, marks, difficulty, or unit assignments for every extracted question.

---

## How to Generate a Question Paper (Teacher Only)

1. Log in as a teacher and click **Generate Question Paper**.
2. In **Section A**, select College, Branch, Academic Year, Semester, and Subject.
   - The subject's actual syllabus units are loaded automatically from SQLite.
3. In **Section B**, choose Examination Type (`Mid` / `Semester` / `Internal`), Total Marks (`25` / `50` / `60` / `70` / `100`), and Duration (`1` / `2` / `3 Hours`).
4. Observe the **Equal Unit-Wise Marks Distribution** table:
   - Python (5 units, 50 marks) → `10, 10, 10, 10, 10` (Total = 50)
   - Mathematics (6 units, 60 marks) → `10, 10, 10, 10, 10, 10` (Total = 60)
   - Mathematics (6 units, 50 marks) → `9, 9, 8, 8, 8, 8` (Total = 50)
5. In **Section C**, choose Question Selection Mode (`Most Repeated Questions` / `Recent Previous-Year Questions` / `Mixed Questions`) and Difficulty (`Easy` / `Medium` / `Hard` / `Mixed`).
6. Click **Generate Question Paper**.
7. Review the **Section A / Section B** preview:
   - Use **Edit Question** to adjust text/marks or swap with another real question from the **same unit**.
   - Use **Remove** to delete a question.
   - Click **Save & Validate Marks** to re-verify unit-wise and total marks.
   - Click **Regenerate Paper** to build a fresh combination.
   - Click **Download PDF** to generate and download the formatted ReportLab PDF (saved in `generated_papers/`).

---

## Database Tables (`database/questions.db`)

1. `users` — Teacher and Admin accounts with PBKDF2-SHA256 password hashes and roles.
2. `colleges` — Registered colleges.
3. `subjects` — Subjects linked to colleges, branch, academic year, and semester.
4. `syllabuses` — Uploaded syllabus metadata, file paths, and extracted text.
5. `units` — Actual syllabus units for each subject (variable count).
6. `unit_topics` — Topics belonging to each unit.
7. `previous_papers` — Uploaded previous-year paper metadata and text.
8. `questions` — Extracted questions with college, subject, unit, exam year, marks, difficulty, and repetition frequency.
9. `generated_papers` — Generated papers belonging strictly to the teacher who created them.

---

## Troubleshooting Common Issues

- **Login fails / "Could not connect to Flask backend":** Make sure `python backend/app.py` is running and you opened `http://127.0.0.1:5000` in your browser.
- **HTTP 403 Access Denied on Admin pages:** Teachers cannot access admin routes or upload documents. Log out and sign in using the **Admin Login** page.
- **No text extracted from PDF:** Scanned image-based PDFs contain no selectable text. Use a text-based PDF (or upload a `.txt` file for previous-year papers).
- **Insufficient questions warning:** The generator never invents fake questions or moves questions between units. Upload more previous-year papers for that subject (or manually review unassigned questions in Admin → Manage Uploaded Documents → View).
