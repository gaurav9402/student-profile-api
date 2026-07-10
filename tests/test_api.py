import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import app

client = TestClient(app)


CATALOG_HTML = """
<html>
<body>
<table>
<tr>
<th>Course Code</th>
<th>Title</th>
<th>Credits</th>
<th>Prerequisites</th>
<th>Cross-listed</th>
</tr>
<tr>
<td>COSC 2007</td>
<td>Programming Fundamentals II</td>
<td>3</td>
<td>None</td>
<td></td>
</tr>
<tr>
<td>COSC 3506</td>
<td>Software Systems Development</td>
<td>3</td>
<td>COSC 2007</td>
<td>ITEC 3506</td>
</tr>
<tr>
<td>ITEC 3506</td>
<td>Software Systems Development</td>
<td>3</td>
<td>COSC 2007</td>
<td>COSC 3506</td>
</tr>
</table>
</body>
</html>
"""


def reset_state():
    app.state.students = {}
    app.state.catalog = {}


def import_test_catalog():
    return client.post(
        "/api/v1/admin/catalog/import",
        files={"file": ("catalog.html", CATALOG_HTML, "text/html")},
    )


def test_home():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["message"] == "Student Academic Audit API is running"


def test_catalog_import_and_lookup():
    reset_state()

    response = import_test_catalog()

    assert response.status_code == 200
    assert response.json()["total_courses"] == 3

    lookup = client.get("/api/v1/catalog/courses/COSC-3506")

    assert lookup.status_code == 200
    assert lookup.json()["credits"] == 3


def test_missing_prerequisite_and_strict_failed():
    reset_state()
    import_test_catalog()

    client.post(
        "/api/v1/students/111/history/import",
        files={
            "file": (
                "history.html",
                """
                <table>
                <tr>
                <th>Status</th><th>Course</th><th>Title</th>
                <th>Grade</th><th>Term</th><th>Credits</th>
                </tr>
                <tr>
                <td>Completed</td><td>COSC 1047</td><td>Intro</td>
                <td>85</td><td>23F</td><td>3</td>
                </tr>
                </table>
                """,
                "text/html",
            )
        },
    )

    client.post(
        "/api/v1/students/111/plan",
        json={"planned_courses": [{"course_code": "COSC-3506", "term": "26F"}]},
    )

    response = client.get("/api/v1/students/111/audit-report?strict=true")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "failed"
    assert body["timeline_validation"][0]["term"] == "26F"
    assert body["timeline_validation"][0]["errors"][0]["type"] == (
        "MISSING_PREREQUISITE"
    )


def test_cross_list_violation():
    reset_state()
    import_test_catalog()

    client.post(
        "/api/v1/students/222/history/import",
        files={
            "file": (
                "history.html",
                """
                <table>
                <tr>
                <th>Status</th><th>Course</th><th>Title</th>
                <th>Grade</th><th>Term</th><th>Credits</th>
                </tr>
                <tr>
                <td>Completed</td><td>COSC 3506</td><td>Systems</td>
                <td>90</td><td>25F</td><td>3</td>
                </tr>
                <tr>
                <td>Completed</td><td>COSC 2007</td><td>Programming II</td>
                <td>90</td><td>24F</td><td>3</td>
                </tr>
                </table>
                """,
                "text/html",
            )
        },
    )

    client.post(
        "/api/v1/students/222/plan",
        json={"planned_courses": [{"course_code": "ITEC-3506", "term": "26F"}]},
    )

    response = client.get("/api/v1/students/222/audit-report")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "warning"
    assert body["cross_list_violations"][0]["type"] == "CROSS_LIST_CONFLICT"


def test_retake_no_double_count_and_ok_status():
    reset_state()
    import_test_catalog()

    client.post(
        "/api/v1/students/333/history/import",
        files={
            "file": (
                "history.html",
                """
                <table>
                <tr>
                <th>Status</th><th>Course</th><th>Title</th>
                <th>Grade</th><th>Term</th><th>Credits</th>
                </tr>
                <tr>
                <td>Attempted</td><td>COSC-2007</td><td>Programming II</td>
                <td>F</td><td>24F</td><td>3</td>
                </tr>
                <tr>
                <td>Completed</td><td>COSC 2007</td><td>Programming II</td>
                <td>80</td><td>25F</td><td>3</td>
                </tr>
                <tr>
                <td>Completed</td><td>COSC-2007</td><td>Programming II</td>
                <td>85</td><td>26W</td><td>3</td>
                </tr>
                </table>
                """,
                "text/html",
            )
        },
    )

    client.post(
        "/api/v1/students/333/plan",
        json={"planned_courses": [{"course_code": "COSC 3506", "term": "26F"}]},
    )

    response = client.get("/api/v1/students/333/audit-report")
    body = response.json()

    assert response.status_code == 200
    assert body["status"] == "ok"
    assert body["credit_summary"]["total_earned"] == 3
    assert body["credit_summary"]["total_planned"] == 3
    assert body["credit_summary"]["total_remaining_for_graduation"] == 114


def test_unknown_student_returns_404():
    reset_state()

    response = client.get("/api/v1/students/999/audit-report")

    assert response.status_code == 404
