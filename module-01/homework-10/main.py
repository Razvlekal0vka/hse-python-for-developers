# FastAPI-сервис студентов:
#   ДЗ 7  — CRUD;
#   ДЗ 9  — аутентификация (/auth), доступ только для авторизованных;
#   ДЗ 10 — фоновые задачи (BackgroundTasks) и кеширование ответов в Redis.

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Callable, List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from pydantic import BaseModel, ConfigDict, Field

from auth import check_permissions, init_auth
from auth import router as auth_router
from cache import cache
from database import StudentRepository, UserRepository


logger = logging.getLogger("tasks")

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


class ImportIn(BaseModel):
    csv_path: str = Field(description="Путь к csv-файлу на сервере")
    replace: bool = Field(
        default=False, description="True — перед загрузкой удалить всех студентов"
    )


class DeleteManyIn(BaseModel):
    ids: List[int] = Field(min_length=1, description="Список id студентов для удаления")


class TaskAccepted(BaseModel):
    status: str = "accepted"
    detail: str


# --- Кеширование ---

def cached(request: Request, response: Response, loader: Callable[[], Any]) -> Any:
    """Отдаёт ответ из Redis или вычисляет его через loader() и кладёт в кеш.

    Ключ — путь запроса и отсортированные query-параметры. Заголовок X-Cache
    показывает, был ли ответ взят из кеша (HIT) или посчитан заново (MISS).
    """
    query = "&".join(f"{k}={v}" for k, v in sorted(request.query_params.multi_items()))
    key = f"{request.url.path}?{query}"
    value, hit = cache.get_or_set(key, loader)
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    return value


def students_json(students) -> List[dict]:
    return [StudentOut.model_validate(s).model_dump() for s in students]


# --- Фоновые задачи ---

def import_csv_task(path: str, replace: bool) -> None:
    try:
        count = repo.load_from_csv(Path(path), replace=replace)
        logger.info("Импорт из %s завершён: загружено %d записей", path, count)
    except Exception:
        logger.exception("Ошибка импорта из %s", path)
    finally:
        cache.invalidate()


def delete_students_task(ids: List[int]) -> None:
    try:
        count = repo.delete_many(ids)
        logger.info("Удаление завершено: удалено %d из %d записей", count, len(ids))
    except Exception:
        logger.exception("Ошибка удаления записей %s", ids)
    finally:
        cache.invalidate()


@api.post(
    "/students/import",
    response_model=TaskAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def import_students(data: ImportIn, background_tasks: BackgroundTasks):
    """Наполнение БД данными из csv-файла (выполняется в фоне)"""
    path = Path(data.csv_path).expanduser()
    if not path.is_file():
        raise HTTPException(status_code=400, detail=f"Файл не найден: {data.csv_path}")
    background_tasks.add_task(import_csv_task, str(path), data.replace)
    return TaskAccepted(detail=f"Импорт из {path} запущен в фоне")


@api.post(
    "/students/delete",
    response_model=TaskAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def delete_students(data: DeleteManyIn, background_tasks: BackgroundTasks):
    """Удаление записей по списку id (выполняется в фоне)"""
    ids = sorted(set(data.ids))
    background_tasks.add_task(delete_students_task, ids)
    return TaskAccepted(detail=f"Удаление {len(ids)} записей запущено в фоне")


# --- CRUD ---

@api.post("/students", response_model=StudentOut, status_code=status.HTTP_201_CREATED)
def create_student(data: StudentCreate, repo: StudentRepository = Depends(get_repo)):
    student = repo.insert(**data.model_dump())
    cache.invalidate()
    return student


@api.get("/students", response_model=List[StudentOut])
def list_students(
    request: Request,
    response: Response,
    faculty: Optional[str] = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    repo: StudentRepository = Depends(get_repo),
):
    def load():
        if faculty is not None:
            return students_json(repo.get_students_by_faculty(faculty)[offset:offset + limit])
        return students_json(repo.select_all(offset=offset, limit=limit))

    return cached(request, response, load)


@api.get("/students/{student_id}", response_model=StudentOut)
def read_student(
    student_id: int,
    request: Request,
    response: Response,
    repo: StudentRepository = Depends(get_repo),
):
    def load():
        student = repo.get_by_id(student_id)
        if student is None:
            raise HTTPException(status_code=404, detail="Студент не найден")
        return StudentOut.model_validate(student).model_dump()

    return cached(request, response, load)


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
    cache.invalidate()
    return student


@api.delete("/students/{student_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_student(student_id: int, repo: StudentRepository = Depends(get_repo)):
    if not repo.delete(student_id):
        raise HTTPException(status_code=404, detail="Студент не найден")
    cache.invalidate()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Выборки из ДЗ 6 ---

@api.get("/courses", response_model=List[str])
def unique_courses(
    request: Request,
    response: Response,
    repo: StudentRepository = Depends(get_repo),
):
    return cached(request, response, repo.get_unique_courses)


@api.get("/courses/{course}/low-grades", response_model=List[StudentOut])
def low_grade_students(
    course: str,
    request: Request,
    response: Response,
    threshold: int = Query(30, ge=0, le=100),
    repo: StudentRepository = Depends(get_repo),
):
    return cached(
        request,
        response,
        lambda: students_json(repo.get_low_grade_students(course, threshold)),
    )


@api.get("/faculties/{faculty}/average", response_model=AverageOut)
def faculty_average(
    faculty: str,
    request: Request,
    response: Response,
    repo: StudentRepository = Depends(get_repo),
):
    def load():
        avg = repo.get_average_grade_by_faculty(faculty)
        if avg is None:
            raise HTTPException(status_code=404, detail="Факультет не найден")
        return {"faculty": faculty, "average_grade": avg}

    return cached(request, response, load)


app.include_router(auth_router)
app.include_router(api)
