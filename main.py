from fastapi import FastAPI, UploadFile, File, HTTPException, Response
from pydantic import BaseModel
from bs4 import BeautifulSoup
from typing import List
import re

app = FastAPI()

app.state.students = {}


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
    return {"message": "Student Profile API is running"}


@app.head("/")
def home_head():
    return Response(status_code=200)


def text_from_cell(cell):
    return " ".join(cell.get_text().strip().split())


def credits_to_int(value):
    value = value.strip()

    try:
        return int(float(value))
    except ValueError:
        return 0


def grade_rank(grade):
    grade = grade.strip().upper()

    if grade == "":
        return 0

    if grade == "P":
        return 1

    if re.fullmatch(r"\d+(\.\d+)?%?", grade):
        return 3

    return 2


def get_model_data(model):
    if hasattr(model, "model_dump"):
        return model.model_dump()

    return model.dict()


def get_student(student_id):
    students = app.state.students

    if student_id not in students:
        raise HTTPException(status_code=404, detail="Student not found")

    return students[student_id]


def find_column_indexes(headers):
    columns = {}

    for index, header in enumerate(headers):
        header = header.lower()

        if header == "status":
            columns["status"] = index
        elif header == "course":
            columns["course"] = index
        elif header == "grade":
            columns["grade"] = index
        elif header == "term":
            columns["term"] = index
        elif header == "credits":
            columns["credits"] = index

    required = ["status", "course", "grade", "term", "credits"]

    for column in required:
        if column not in columns:
            return None

    return columns


def parse_transcript(html_text):
    soup = BeautifulSoup(html_text, "html.parser")
    selected_courses = {}

    valid_statuses = ["Completed", "In-Progress", "Attempted"]

    for table in soup.find_all("table"):
        rows = table.find_all("tr")

        if len(rows) < 2:
            continue

        headers = [text_from_cell(cell) for cell in rows[0].find_all(["th", "td"])]
        columns = find_column_indexes(headers)

        if columns is None:
            continue

        for row in rows[1:]:
            cells = row.find_all(["td", "th"])

            if len(cells) <= max(columns.values()):
                continue

            status = text_from_cell(cells[columns["status"]])
            course_code = text_from_cell(cells[columns["course"]])
            grade = text_from_cell(cells[columns["grade"]])
            term = text_from_cell(cells[columns["term"]])
            credits = credits_to_int(text_from_cell(cells[columns["credits"]]))

            if status not in valid_statuses:
                continue

            if term == "":
                continue

            course_record = {
                "course_code": course_code,
                "term": term,
                "credits_earned": credits,
                "status": status
            }

            course_key = (course_code, term)
            new_rank = grade_rank(grade)

            if course_key not in selected_courses:
                selected_courses[course_key] = {
                    "record": course_record,
                    "grade_rank": new_rank,
                    "credits": credits
                }
            else:
                old_course = selected_courses[course_key]

                if new_rank > old_course["grade_rank"]:
                    selected_courses[course_key] = {
                        "record": course_record,
                        "grade_rank": new_rank,
                        "credits": credits
                    }
                elif new_rank == old_course["grade_rank"] and credits > old_course["credits"]:
                    selected_courses[course_key] = {
                        "record": course_record,
                        "grade_rank": new_rank,
                        "credits": credits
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

    students = app.state.students

    if student_id not in students:
        students[student_id] = {
            "history": [],
            "plan": []
        }

    students[student_id]["history"] = history

    return {
        "status": "success",
        "past_courses_imported": len(history)
    }


@app.put("/api/v1/students/{student_id}/history")
def update_history(student_id: str, request: HistoryRequest):
    student = get_student(student_id)
    student["history"] = [get_model_data(course) for course in request.history]

    return {
        "status": "success",
        "message": "Academic history updated successfully"
    }


@app.delete("/api/v1/students/{student_id}/history")
def delete_history(student_id: str):
    student = get_student(student_id)
    student["history"] = []

    return {
        "status": "success",
        "message": "Academic history cleared successfully"
    }


@app.post("/api/v1/students/{student_id}/plan")
def create_plan(student_id: str, request: PlanRequest):
    student = get_student(student_id)
    student["plan"] = [get_model_data(course) for course in request.planned_courses]

    return {
        "status": "success",
        "planned_courses_saved": len(student["plan"])
    }


@app.put("/api/v1/students/{student_id}/plan")
def update_plan(student_id: str, request: PlanRequest):
    student = get_student(student_id)
    student["plan"] = [get_model_data(course) for course in request.planned_courses]

    return {
        "status": "success",
        "planned_courses_saved": len(student["plan"])
    }


@app.delete("/api/v1/students/{student_id}/plan")
def delete_plan(student_id: str):
    student = get_student(student_id)
    student["plan"] = []

    return {
        "status": "success",
        "message": "Plan cleared successfully"
    }


@app.get("/api/v1/students/{student_id}/profile")
def get_profile(student_id: str):
    student = get_student(student_id)

    return {
        "student_id": student_id,
        "history": student["history"],
        "plan": student["plan"]
    }