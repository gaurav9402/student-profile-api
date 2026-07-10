import re
from typing import List

from bs4 import BeautifulSoup
from fastapi import FastAPI, File, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel

app = FastAPI()

app.state.students = {}
app.state.catalog = {}


class HistoryCourse(BaseModel):
    course_code: str
    term: str
    credits_earned: int
    status: str


class HistoryRequest(BaseModel):
    history: List[HistoryCourse]


class PlannedCourse(BaseModel):
    course_code: str
    term: str


class PlanRequest(BaseModel):
    planned_courses: List[PlannedCourse]


@app.get("/")
def home():
    return {"message": "Student Academic Audit API is running"}


@app.head("/")
def home_head():
    return Response(status_code=200)


def clean_text(value):
    return " ".join(value.strip().split())


def normalize_code(course_code):
    return re.sub(r"[\s-]+", "", course_code.upper())


def model_to_dict(model):
    if hasattr(model, "model_dump"):
        return model.model_dump()

    return model.dict()


def number_to_int(value):
    try:
        return int(float(value.strip()))
    except ValueError:
        return 0


def course_codes_from_text(value):
    value = clean_text(value)

    if value == "" or value.lower() == "none":
        return []

    matches = re.findall(r"\b[A-Z]{3,5}\s*[-]?\s*\d{4}\b", value.upper())
    course_codes = []

    for match in matches:
        letters = re.search(r"[A-Z]{3,5}", match)
        numbers = re.search(r"\d{4}", match)

        if letters is None or numbers is None:
            continue

        course_code = letters.group() + " " + numbers.group()

        if course_code not in course_codes:
            course_codes.append(course_code)

    return course_codes


def term_key(term):
    term = clean_text(term).upper()

    match = re.fullmatch(r"(\d{2})(SP|W|S|F)", term)

    if match is None:
        return (999, 999)

    year = int(match.group(1))
    season = match.group(2)

    season_order = {
        "W": 1,
        "SP": 2,
        "S": 3,
        "F": 4,
    }

    return (year, season_order.get(season, 999))


def grade_rank(grade):
    grade = clean_text(grade).upper()

    if grade == "":
        return 0

    if grade == "P":
        return 1

    if re.fullmatch(r"\d+(\.\d+)?%?", grade):
        return 3

    return 2


def get_student(student_id):
    if student_id not in app.state.students:
        raise HTTPException(status_code=404, detail="Student not found")

    return app.state.students[student_id]


def get_header_map(headers):
    header_map = {}

    for index, header in enumerate(headers):
        label = clean_text(header).lower()

        if label in ["course code", "course"]:
            header_map["course"] = index
        elif label == "title":
            header_map["title"] = index
        elif label == "credits":
            header_map["credits"] = index
        elif label == "prerequisites":
            header_map["prerequisites"] = index
        elif label in ["cross-listed", "cross listed", "crosslisted"]:
            header_map["cross_listed"] = index
        elif label == "status":
            header_map["status"] = index
        elif label == "grade":
            header_map["grade"] = index
        elif label == "term":
            header_map["term"] = index

    return header_map


def parse_catalog(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    catalog = {}

    for table in soup.find_all("table"):
        rows = table.find_all("tr")

        if len(rows) < 2:
            continue

        headers = [cell.get_text() for cell in rows[0].find_all(["th", "td"])]
        header_map = get_header_map(headers)

        required = ["course", "title", "credits", "prerequisites", "cross_listed"]

        if not all(column in header_map for column in required):
            continue

        for row in rows[1:]:
            cells = row.find_all(["td", "th"])

            if len(cells) <= max(header_map.values()):
                continue

            course_code = clean_text(cells[header_map["course"]].get_text())
            title = clean_text(cells[header_map["title"]].get_text())
            credits = number_to_int(cells[header_map["credits"]].get_text())
            prerequisites = clean_text(cells[header_map["prerequisites"]].get_text())
            cross_listed = clean_text(cells[header_map["cross_listed"]].get_text())

            if course_code == "":
                continue

            course = {
                "course_code": course_code,
                "title": title,
                "credits": credits,
                "prerequisites": course_codes_from_text(prerequisites),
                "cross_listed": course_codes_from_text(cross_listed),
            }

            catalog[normalize_code(course_code)] = course

    return catalog


@app.post("/api/v1/admin/catalog/import")
async def import_catalog(file: UploadFile = File(...)):
    file_contents = await file.read()
    html_text = file_contents.decode("utf-8", errors="ignore")

    catalog = parse_catalog(html_text)
    app.state.catalog = catalog

    return {
        "message": "Catalog imported successfully",
        "total_courses": len(catalog),
    }


@app.get("/api/v1/catalog/courses/{course_code}")
def get_course(course_code: str):
    course_key = normalize_code(course_code)

    if course_key not in app.state.catalog:
        raise HTTPException(status_code=404, detail="Course not found")

    return app.state.catalog[course_key]


def find_transcript_columns(headers):
    header_map = get_header_map(headers)
    required = ["status", "course", "grade", "term", "credits"]

    if not all(column in header_map for column in required):
        return None

    return header_map


def parse_transcript(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    selected_courses = {}
    valid_statuses = ["Completed", "In-Progress", "Attempted"]

    for table in soup.find_all("table"):
        rows = table.find_all("tr")

        if len(rows) < 2:
            continue

        headers = [cell.get_text() for cell in rows[0].find_all(["th", "td"])]
        columns = find_transcript_columns(headers)

        if columns is None:
            continue

        for row in rows[1:]:
            cells = row.find_all(["td", "th"])

            if len(cells) <= max(columns.values()):
                continue

            status = clean_text(cells[columns["status"]].get_text())
            course_code = clean_text(cells[columns["course"]].get_text())
            grade = clean_text(cells[columns["grade"]].get_text())
            term = clean_text(cells[columns["term"]].get_text())
            credits = number_to_int(cells[columns["credits"]].get_text())

            if status not in valid_statuses:
                continue

            if term == "":
                continue

            record = {
                "course_code": course_code,
                "term": term,
                "credits_earned": credits,
                "status": status,
            }

            course_key = (normalize_code(course_code), term)
            new_grade_rank = grade_rank(grade)

            if course_key not in selected_courses:
                selected_courses[course_key] = {
                    "record": record,
                    "grade_rank": new_grade_rank,
                    "credits": credits,
                }
                continue

            old_course = selected_courses[course_key]
            old_grade_rank = old_course["grade_rank"]
            old_credits = old_course["credits"]

            better_grade = new_grade_rank > old_grade_rank
            same_grade_more_credits = (
                new_grade_rank == old_grade_rank and credits > old_credits
            )

            if better_grade or same_grade_more_credits:
                selected_courses[course_key] = {
                    "record": record,
                    "grade_rank": new_grade_rank,
                    "credits": credits,
                }

    history = []

    for course in selected_courses.values():
        history.append(course["record"])

    return history


@app.post("/api/v1/students/{student_id}/history/import", status_code=201)
async def import_history(student_id: str, file: UploadFile = File(...)):
    file_contents = await file.read()
    html_text = file_contents.decode("utf-8", errors="ignore")

    history = parse_transcript(html_text)

    if student_id not in app.state.students:
        app.state.students[student_id] = {
            "history": [],
            "plan": [],
        }

    app.state.students[student_id]["history"] = history

    return {
        "status": "success",
        "past_courses_imported": len(history),
    }


@app.put("/api/v1/students/{student_id}/history")
def update_history(student_id: str, request: HistoryRequest):
    student = get_student(student_id)
    student["history"] = [model_to_dict(course) for course in request.history]

    return {
        "status": "success",
        "message": "Academic history updated successfully",
    }


@app.delete("/api/v1/students/{student_id}/history")
def delete_history(student_id: str):
    student = get_student(student_id)
    student["history"] = []

    return {
        "status": "success",
        "message": "Academic history cleared successfully",
    }


@app.post("/api/v1/students/{student_id}/plan")
def create_plan(student_id: str, request: PlanRequest):
    student = get_student(student_id)
    student["plan"] = [model_to_dict(course) for course in request.planned_courses]

    return {
        "status": "success",
        "planned_courses_saved": len(student["plan"]),
    }


@app.put("/api/v1/students/{student_id}/plan")
def update_plan(student_id: str, request: PlanRequest):
    student = get_student(student_id)
    student["plan"] = [model_to_dict(course) for course in request.planned_courses]

    return {
        "status": "success",
        "planned_courses_saved": len(student["plan"]),
    }


@app.delete("/api/v1/students/{student_id}/plan")
def delete_plan(student_id: str):
    student = get_student(student_id)
    student["plan"] = []

    return {
        "status": "success",
        "message": "Plan cleared successfully",
    }


@app.get("/api/v1/students/{student_id}/profile")
def get_profile(student_id: str):
    student = get_student(student_id)

    return {
        "student_id": student_id,
        "history": student["history"],
        "plan": student["plan"],
    }


def completed_courses_by_code(history):
    completed = {}

    for course in history:
        if course["status"] != "Completed":
            continue

        course_key = normalize_code(course["course_code"])
        current_term = course["term"]

        if course_key not in completed:
            completed[course_key] = course
            continue

        old_term = completed[course_key]["term"]

        if term_key(current_term) >= term_key(old_term):
            completed[course_key] = course

    return completed


def has_completed_before(history, course_code, planned_term):
    wanted_key = normalize_code(course_code)

    for course in history:
        if course["status"] != "Completed":
            continue

        same_course = normalize_code(course["course_code"]) == wanted_key
        earlier_term = term_key(course["term"]) < term_key(planned_term)

        if same_course and earlier_term:
            return True

    return False


def build_timeline_validation(history, plan):
    errors_by_term = {}

    for planned_course in plan:
        planned_code = planned_course["course_code"]
        planned_term = planned_course["term"]
        catalog_key = normalize_code(planned_code)
        catalog_course = app.state.catalog.get(catalog_key)

        if catalog_course is None:
            continue

        for prerequisite in catalog_course["prerequisites"]:
            if has_completed_before(history, prerequisite, planned_term):
                continue

            error = {
                "course_code": planned_code,
                "type": "MISSING_PREREQUISITE",
                "message": f"Missing prerequisite: {prerequisite}",
            }

            if planned_term not in errors_by_term:
                errors_by_term[planned_term] = []

            errors_by_term[planned_term].append(error)

    timeline = []

    for term in sorted(errors_by_term.keys(), key=term_key):
        timeline.append(
            {
                "term": term,
                "errors": errors_by_term[term],
            }
        )

    return timeline


def build_cross_list_violations(history, plan):
    completed = completed_courses_by_code(history)
    completed_keys = set(completed.keys())
    violations = []

    for planned_course in plan:
        planned_code = planned_course["course_code"]
        catalog_key = normalize_code(planned_code)
        catalog_course = app.state.catalog.get(catalog_key)

        if catalog_course is None:
            continue

        for cross_listed_course in catalog_course["cross_listed"]:
            cross_key = normalize_code(cross_listed_course)

            if cross_key not in completed_keys:
                continue

            violation = {
                "course_code": planned_code,
                "type": "CROSS_LIST_CONFLICT",
                "message": (
                    "Cross-listed with completed course "
                    f"{completed[cross_key]['course_code']}"
                ),
            }

            violations.append(violation)

    return violations


def calculate_total_earned(history):
    completed = completed_courses_by_code(history)
    total = 0

    for course in completed.values():
        total += course["credits_earned"]

    return total


def calculate_total_planned(plan):
    total = 0

    for planned_course in plan:
        catalog_key = normalize_code(planned_course["course_code"])
        catalog_course = app.state.catalog.get(catalog_key)

        if catalog_course is None:
            continue

        total += catalog_course["credits"]

    return total


@app.get("/api/v1/students/{student_id}/audit-report")
def get_audit_report(
    student_id: str,
    strict: bool = Query(default=False),
):
    student = get_student(student_id)
    history = student["history"]
    plan = student["plan"]

    timeline_validation = build_timeline_validation(history, plan)
    cross_list_violations = build_cross_list_violations(history, plan)

    total_earned = calculate_total_earned(history)
    total_planned = calculate_total_planned(plan)
    total_remaining = max(0, 120 - total_earned - total_planned)

    has_issues = bool(timeline_validation or cross_list_violations)

    if has_issues and strict:
        status = "failed"
    elif has_issues:
        status = "warning"
    else:
        status = "ok"

    return {
        "student_id": student_id,
        "status": status,
        "timeline_validation": timeline_validation,
        "cross_list_violations": cross_list_violations,
        "credit_summary": {
            "total_earned": total_earned,
            "total_planned": total_planned,
            "total_remaining_for_graduation": total_remaining,
        },
    }
