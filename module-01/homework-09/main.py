# FastAPI-сервис с CRUD для студентов (ДЗ 7) + сервис аутентификации (ДЗ 9)
#
# Все эндпоинты, кроме /auth/*, доступны только авторизованным пользователям.

from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field

from auth import check_permissions, init_auth
from auth import router as auth_router
from database import StudentRepository, UserRepository


repo = StudentRepository()
init_auth(UserRepository(repo.engine))


@asynccontextmanager
async def lifespan(app: FastAPI):
    # При первом запуске заполняем пустую базу данными из students.csv
    if repo.is_empty():
        repo.load_from_csv()
    yield


app = FastAPI(title="Students CRUD", lifespan=lifespan)

# Все маршруты этого роутера требуют access-токен (и права на запись для изменений)
api = APIRouter(dependencies=[Depends(check_permissions)])


def get_repo() -> StudentRepository:
    return repo


# --- Схемы ---

class StudentCreate(BaseModel):
    last_name: str = Field(min_length=1, max_length=100)
    first_name: str = Field(min_length=1, max_length=100)
    faculty: str = Field(min_length=1, max_length=50)
    course: str = Field(min_length=1, max_length=100)
    grade: int = Field(ge=0, le=100)


class StudentUpdate(BaseModel):
    """Все поля необязательны: меняются только переданные"""

    last_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    faculty: Optional[str] = Field(default=None, min_length=1, max_length=50)
    course: Optional[str] = Field(default=None, min_length=1, max_length=100)
    grade: Optional[int] = Field(default=None, ge=0, le=100)


class StudentOut(StudentCreate):
    model_config = ConfigDict(from_attributes=True)

    id: int


class AverageOut(BaseModel):
    faculty: str
    average_grade: float


# --- CRUD ---

@api.post("/students", response_model=StudentOut, status_code=status.HTTP_201_CREATED)
def create_student(data: StudentCreate, repo: StudentRepository = Depends(get_repo)):
    return repo.insert(**data.model_dump())


@api.get("/students", response_model=List[StudentOut])
def list_students(
    faculty: Optional[str] = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    repo: StudentRepository = Depends(get_repo),
):
    if faculty is not None:
        return repo.get_students_by_faculty(faculty)[offset:offset + limit]
    return repo.select_all(offset=offset, limit=limit)


@api.get("/students/{student_id}", response_model=StudentOut)
def read_student(student_id: int, repo: StudentRepository = Depends(get_repo)):
    student = repo.get_by_id(student_id)
    if student is None:
        raise HTTPException(status_code=404, detail="Студент не найден")
    return student


@api.patch("/students/{student_id}", response_model=StudentOut)
def update_student(
    student_id: int,
    data: StudentUpdate,
    repo: StudentRepository = Depends(get_repo),
):
    fields = data.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(status_code=400, detail="Нет полей для обновления")
    student = repo.update(student_id, **fields)
    if student is None:
        raise HTTPException(status_code=404, detail="Студент не найден")
    return student


@api.delete("/students/{student_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_student(student_id: int, repo: StudentRepository = Depends(get_repo)):
    if not repo.delete(student_id):
        raise HTTPException(status_code=404, detail="Студент не найден")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Выборки из ДЗ 6 ---

@api.get("/courses", response_model=List[str])
def unique_courses(repo: StudentRepository = Depends(get_repo)):
    return repo.get_unique_courses()


@api.get("/courses/{course}/low-grades", response_model=List[StudentOut])
def low_grade_students(
    course: str,
    threshold: int = Query(30, ge=0, le=100),
    repo: StudentRepository = Depends(get_repo),
):
    return repo.get_low_grade_students(course, threshold)


@api.get("/faculties/{faculty}/average", response_model=AverageOut)
def faculty_average(faculty: str, repo: StudentRepository = Depends(get_repo)):
    avg = repo.get_average_grade_by_faculty(faculty)
    if avg is None:
        raise HTTPException(status_code=404, detail="Факультет не найден")
    return AverageOut(faculty=faculty, average_grade=avg)


app.include_router(auth_router)
app.include_router(api)
