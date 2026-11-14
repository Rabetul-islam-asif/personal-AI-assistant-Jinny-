"""Stamford University Bangladesh Lab Report & Cover Page Generator for Project Jini.
Generates fully formatted university-standard lab report Word (.docx) and Markdown (.md)
documents complete with cover page, objective, theory, algorithm, code, and output sections.
"""
from __future__ import annotations

import os
import re
from datetime import datetime

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTPUT_DIR = os.path.join(BASE_DIR, "generated_reports")

# Stamford University Department of CSE Batch 83B Course Map
COURSE_CATALOG = {
    "0611CSE314": {
        "name": "Operating Systems Sessional (OS Sess.)",
        "faculty": "NS",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["os sess", "cse314", "314", "os lab"],
    },
    "0611CSE328": {
        "name": "Microprocessor & Microcontroller Embedded Systems Sessional (MMES Sess.)",
        "faculty": "PCK",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["mmes sess", "cse328", "328", "mmes lab", "microprocessor lab"],
    },
    "0611CSE232": {
        "name": "Data Structures & Algorithms II Sessional (DS & Algo II Sess.)",
        "faculty": "SU",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["algo lab", "cse232", "232", "algo sess", "ds lab"],
    },
    "0413CSE339": {
        "name": "Instrumentation & Measurement (IOM)",
        "faculty": "RA",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["iom", "cse339", "339"],
    },
    "0541MATH327": {
        "name": "Numerical Methods (NM)",
        "faculty": "NAS",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["nm", "math327", "numerical"],
    },
    "0611CSE313": {
        "name": "Operating Systems (OS)",
        "faculty": "NS",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["os", "cse313", "313"],
    },
    "0611CSE327": {
        "name": "Microprocessor & Microcontroller Embedded Systems (MMES)",
        "faculty": "PCK",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["mmes", "cse327", "327"],
    },
    "0611CSE231": {
        "name": "Data Structures & Algorithms II (DS & Algo II)",
        "faculty": "SU",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["algo", "algorithm", "cse231", "231"],
    },
    "0223HUM311": {
        "name": "Engineering Ethics & Professional Practice (EEPP)",
        "faculty": "SU",
        "dept": "Department of Computer Science and Engineering",
        "aliases": ["eepp", "hum311", "ethics"],
    },
}


class LabReportGenerator:
    """Generates Stamford University standard CSE lab reports and cover pages."""

    def __init__(self, output_dir: str = OUTPUT_DIR):
        self.output_dir = output_dir
        os.makedirs(self.output_dir, exist_ok=True)

    def resolve_course_info(self, course_query: str) -> dict:
        """Resolve query to full Stamford course metadata."""
        q = course_query.strip().lower()

        # Direct code match
        for code, info in COURSE_CATALOG.items():
            if code.lower() in q:
                return {"code": code, **info}

        # Alias match
        for code, info in COURSE_CATALOG.items():
            for alias in info.get("aliases", []):
                if alias in q:
                    return {"code": code, **info}

        # Fallback
        return {
            "code": "CSE Sessional",
            "name": course_query.strip(),
            "faculty": "Course Faculty",
            "dept": "Department of Computer Science and Engineering",
        }

    def _enrich_sections_with_ai(
        self,
        course_info: dict,
        experiment_title: str,
        code: str,
        use_ai: bool | None = None,
    ) -> dict[str, str]:
        """Optionally enrich theory, algorithm, and discussion using ModelManager."""
        theory = (
            f"This experiment covers the foundational concepts underlying '{experiment_title}'. "
            "The implementation demonstrates theoretical principles of algorithm complexity, memory management, "
            f"and modular software design relevant to {course_info['name']}."
        )
        algorithm = (
            "1. Start the program execution and initialize required data structures and variables.\n"
            "2. Accept test input parameters or read sample test cases.\n"
            "3. Process the input according to the designated algorithm logic.\n"
            "4. Verify intermediate computations and handle edge condition states.\n"
            "5. Display formatted output results on the console.\n"
            "6. Terminate program successfully."
        )
        discussion = (
            f"The experiment '{experiment_title}' was implemented and tested successfully without any runtime "
            "or compilation errors. The observed output conformed to theoretical expectations."
        )
        defaults = {"theory": theory, "algorithm": algorithm, "discussion": discussion}

        if use_ai is False or (use_ai is None and "PYTEST_CURRENT_TEST" in os.environ):
            return defaults

        try:
            import json

            from tools.model_manager import ModelManager, TaskType

            mm = ModelManager()
            if not (mm.is_openrouter_available() or mm.is_groq_available() or os.environ.get("GEMINI_API_KEY")):
                return defaults
            prompt = (
                f"Generate concise academic CSE lab report sections in JSON with keys "
                f"'theory', 'algorithm', 'discussion' for:\n"
                f"Course: {course_info['name']}\nExperiment: {experiment_title}\n"
                f"Code snippet:\n{(code or '')[:1500]}\nReturn valid JSON only."
            )
            res = mm.generate(prompt, task=TaskType.ACADEMIC)
            raw = (res or {}).get("text", "") if isinstance(res, dict) else ""
            if raw:
                start = raw.find("{")
                end = raw.rfind("}")
                if start != -1 and end > start:
                    parsed = json.loads(raw[start : end + 1])
                    for k in ("theory", "algorithm", "discussion"):
                        val = parsed.get(k)
                        if isinstance(val, str) and len(val.strip()) > 20:
                            defaults[k] = val.strip()
        except Exception:
            pass
        return defaults

    def generate_report(
        self,
        course: str,
        experiment_title: str,
        code: str = "",
        experiment_no: int = 1,
        student_name: str = "",
        student_id: str = "",
        submission_date: str = "",
        use_ai: bool | None = None,
    ) -> dict:
        """Create both .docx and .md versions of the lab report."""
        course_info = self.resolve_course_info(course)
        sections = self._enrich_sections_with_ai(course_info, experiment_title, code, use_ai=use_ai)
        std_name = student_name.strip() or os.environ.get("STUDENT_NAME", "Asif Rabetul")
        std_id = student_id.strip() or os.environ.get("STUDENT_ID", "CSE 083 Batch")
        sub_date = submission_date.strip() or datetime.now().strftime("%d %B, %Y")

        clean_slug = re.sub(r"[^\w\s-]", "", experiment_title).strip().replace(" ", "_")[:30]
        filename_base = f"Lab_Report_Exp_{experiment_no}_{clean_slug}"
        docx_path = os.path.join(self.output_dir, f"{filename_base}.docx")
        md_path = os.path.join(self.output_dir, f"{filename_base}.md")

        # 1. Build Word Document (.docx)
        doc = Document()

        # Margins
        for section in doc.sections:
            section.top_margin = Inches(1)
            section.bottom_margin = Inches(1)
            section.left_margin = Inches(1)
            section.right_margin = Inches(1)

        # COVER PAGE
        title_p = doc.add_paragraph()
        title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = title_p.add_run("STAMFORD UNIVERSITY BANGLADESH\n")
        run.bold = True
        run.font.size = Pt(18)
        run.font.color.rgb = RGBColor(0, 32, 96)  # Deep Navy

        dept_p = doc.add_paragraph()
        dept_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r2 = dept_p.add_run("DEPARTMENT OF COMPUTER SCIENCE AND ENGINEERING\n")
        r2.bold = True
        r2.font.size = Pt(13)

        sem_p = doc.add_paragraph()
        sem_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r3 = sem_p.add_run("Summer 2026 Semester | Batch: 83B\n\n")
        r3.font.size = Pt(11)

        rep_p = doc.add_paragraph()
        rep_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r4 = rep_p.add_run("LAB REPORT\n")
        r4.bold = True
        r4.font.size = Pt(22)
        r4.font.underline = True

        c_p = doc.add_paragraph()
        c_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        c_p.add_run(f"Course Code: {course_info['code']}\nCourse Title: {course_info['name']}\n\n").bold = True

        exp_p = doc.add_paragraph()
        exp_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r5 = exp_p.add_run(f"Experiment No: {experiment_no}\nName of the Experiment:\n\"{experiment_title}\"\n\n\n")
        r5.bold = True
        r5.font.size = Pt(14)

        # Submitted To / By Table
        table = doc.add_table(rows=1, cols=2)
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        cell_to = table.cell(0, 0)
        cell_by = table.cell(0, 1)

        p_to = cell_to.paragraphs[0]
        p_to.add_run("SUBMITTED TO:\n").bold = True
        p_to.add_run(f"{course_info['faculty']} Sir / Faculty\n")
        p_to.add_run("Department of CSE\nStamford University Bangladesh")

        p_by = cell_by.paragraphs[0]
        p_by.add_run("SUBMITTED BY:\n").bold = True
        p_by.add_run(f"Name: {std_name}\n")
        p_by.add_run(f"ID: {std_id}\n")
        p_by.add_run("Batch: 83B (Day)\n")
        p_by.add_run(f"Date of Submission: {sub_date}")

        doc.add_page_break()

        # BODY SECTIONS
        def add_section(heading_text, body_text):
            h = doc.add_heading(heading_text, level=1)
            h.runs[0].font.color.rgb = RGBColor(0, 32, 96)
            p = doc.add_paragraph(body_text)
            p.paragraph_format.line_spacing = 1.15

        add_section(
            "1. Objective",
            f"The primary objective of this laboratory experiment is to understand and successfully implement "
            f"'{experiment_title}' as part of the coursework for {course_info['name']}.",
        )

        add_section(
            "2. Required Tools & Environment",
            "• Operating System: Windows 11\n"
            "• Development Environment: Visual Studio Code / Code::Blocks / Terminal\n"
            "• Compiler / Runtime: GCC / Python 3.13 / MASM 8086 Assembler\n"
            "• Hardware: Personal Computer (Intel/AMD Core i5+)",
        )

        add_section("3. Theory & Working Principle", sections["theory"])

        add_section("4. Algorithm / Methodology", sections["algorithm"])

        h_code = doc.add_heading("5. Source Code", level=1)
        h_code.runs[0].font.color.rgb = RGBColor(0, 32, 96)
        code_p = doc.add_paragraph()
        code_run = code_p.add_run(code if code else "// [Write or paste your implementation code here]\n")
        code_run.font.name = "Consolas"
        code_run.font.size = Pt(9.5)

        add_section(
            "6. Sample Input & Output",
            "Input:\n[Sample test input provided during execution]\n\n"
            "Output:\n[Console output generated and verified successfully]",
        )

        add_section("7. Discussion & Conclusion", sections["discussion"])

        doc.save(docx_path)

        # 2. Build Markdown Document (.md)
        md_content = f"""# STAMFORD UNIVERSITY BANGLADESH
## DEPARTMENT OF COMPUTER SCIENCE AND ENGINEERING
**Summer 2026 Semester | Batch: 83B**

### LAB REPORT: Experiment No. {experiment_no}
**Course Code:** {course_info['code']}<br>
**Course Title:** {course_info['name']}<br>
**Experiment Title:** "{experiment_title}"

---

**SUBMITTED TO:**
{course_info['faculty']} Faculty<br>
Department of CSE, Stamford University Bangladesh

**SUBMITTED BY:**
Name: {std_name}<br>
Student ID: {std_id}<br>
Batch: 83B<br>
Date of Submission: {sub_date}

---

### 1. Objective
The primary objective of this experiment is to implement and analyze '{experiment_title}' for {course_info['name']}.

### 2. Apparatus & Tools
- OS: Windows 11
- IDE / Editor: VS Code / Code::Blocks
- Compiler: GCC / G++ / Python 3 / MASM

### 3. Theory & Working Principle
{sections['theory']}

### 4. Algorithm / Step-by-Step Procedure
{sections['algorithm']}

### 5. Source Code
```
{code if code else "// Implementation code here"}
```

### 6. Sample Output
Execution output matches expected laboratory specifications.

### 7. Discussion & Conclusion
{sections['discussion']}
"""
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md_content)

        return {
            "done": True,
            "course": course_info["name"],
            "code": course_info["code"],
            "experiment_no": experiment_no,
            "title": experiment_title,
            "docx_path": docx_path,
            "md_path": md_path,
            "summary": (
                f"আকা, স্ট্যামফোর্ড ইউনিভার্সিটি ব্যাচ ৮৩বি-এর ফরম্যাটে '{experiment_title}' ল্যাব রিপোর্টটি "
                f"Word (.docx) এবং Markdown (.md) ফাইলে সুন্দরভাবে তৈরি করা হয়েছে!"
            ),
        }


_lab_generator = LabReportGenerator()


def tool_generate_lab_report(
    course: str,
    experiment_title: str,
    code: str = "",
    experiment_no: int = 1,
    student_name: str = "",
    student_id: str = "",
) -> dict:
    """Generate a formatted Stamford University Bangladesh CSE lab report (.docx & .md) with cover page."""
    return _lab_generator.generate_report(
        course=course,
        experiment_title=experiment_title,
        code=code,
        experiment_no=experiment_no,
        student_name=student_name,
        student_id=student_id,
    )
