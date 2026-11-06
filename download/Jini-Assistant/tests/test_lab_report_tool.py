import os
import pytest
from tools.lab_report_tool import LabReportGenerator, tool_generate_lab_report


def test_map_course_info():
    gen = LabReportGenerator()
    info = gen.resolve_course_info("OS Sess")
    assert info["code"] == "0611CSE314"
    assert "Operating Systems" in info["name"]
    assert info["faculty"] == "NS"


def test_map_course_mmes():
    gen = LabReportGenerator()
    info = gen.resolve_course_info("0611CSE328")
    assert "MMES" in info["name"] or "Microprocessor" in info["name"]
    assert info["faculty"] == "PCK"


def test_generate_lab_report_files(tmp_path):
    gen = LabReportGenerator(output_dir=str(tmp_path))
    res = gen.generate_report(
        course="0611CSE314",
        experiment_title="CPU Scheduling Simulation using FCFS",
        code="#include <stdio.h>\nint main() { printf(\"FCFS Done\\n\"); return 0; }",
        experiment_no=1,
        student_name="Asif Rabetul",
        student_id="CSE 083 05001",
    )
    assert res.get("done") is True
    docx_path = res.get("docx_path")
    md_path = res.get("md_path")

    assert os.path.exists(docx_path)
    assert os.path.exists(md_path)
    assert os.path.getsize(docx_path) > 1000

    md_content = open(md_path, "r", encoding="utf-8").read()
    assert "Stamford University Bangladesh" in md_content
    assert "CPU Scheduling Simulation using FCFS" in md_content
    assert "Asif Rabetul" in md_content


def test_tool_generate_lab_report():
    res = tool_generate_lab_report(
        course="Algo Lab",
        experiment_title="Dijkstra Shortest Path Algorithm",
        code="def dijkstra(): pass",
    )
    assert res.get("done") is True
    assert "docx_path" in res
