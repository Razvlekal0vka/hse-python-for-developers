# Модели данных (студенты, пользователи, сессии) на SQLAlchemy и классы-репозитории

import csv
import hashlib
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, List, Optional, Tuple

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    create_engine,
    delete,
    func,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


CSV_PATH = Path(__file__).with_name("students.csv")
# Путь к БД можно переопределить переменной окружения (используется в тестах)
DB_URL = os.environ.get("DB_URL", f"sqlite:///{Path(__file__).with_name('students.db')}")


class Base(DeclarativeBase):
    pass


class Student(Base):
    """Одна строка таблицы: оценка студента по курсу"""

    __tablename__ = "students"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    last_name: Mapped[str] = mapped_column(String(100))
    first_name: Mapped[str] = mapped_column(String(100))
    faculty: Mapped[str] = mapped_column(String(50), index=True)
    course: Mapped[str] = mapped_column(String(100), index=True)
    grade: Mapped[int] = mapped_column(Integer)

    def __repr__(self) -> str:
        return (
            f"Student({self.last_name} {self.first_name}, {self.faculty}, "
            f"{self.course}, {self.grade})"
        )


class User(Base):
    """Зарегистрированный пользователь API"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    # True — пользователь может только читать данные (GET-запросы)
    read_only: Mapped[bool] = mapped_column(Boolean, default=True)


class AuthSession(Base):
    """Сессия пользователя: пара access/refresh токенов (хранятся только хэши)"""

    __tablename__ = "auth_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    access_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    refresh_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime)
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime)


class StudentRepository:
    """INSERT, SELECT, UPDATE и DELETE для модели Student"""

    def __init__(self, db_url: str = DB_URL) -> None:
        self.engine = create_engine(db_url)
        Base.metadata.create_all(self.engine)

    # --- INSERT ---

    def insert(
        self,
        last_name: str,
        first_name: str,
        faculty: str,
        course: str,
        grade: int,
    ) -> Student:
        student = Student(
            last_name=last_name,
            first_name=first_name,
            faculty=faculty,
            course=course,
            grade=grade,
        )
        with Session(self.engine, expire_on_commit=False) as session:
            session.add(student)
            session.commit()
        return student

    def insert_many(self, students: List[Student]) -> None:
        with Session(self.engine) as session:
            session.add_all(students)
            session.commit()

    def load_from_csv(self, path: Path = CSV_PATH, replace: bool = True) -> int:
        """Загружает студентов из CSV. replace=True — старые записи студентов удаляются.

        Удаляются только строки таблицы students: пользователи и сессии не трогаются.
        """
        with open(path, encoding="utf-8") as f:
            rows = [
                Student(
                    last_name=row["Фамилия"],
                    first_name=row["Имя"],
                    faculty=row["Факультет"],
                    course=row["Курс"],
                    grade=int(row["Оценка"]),
                )
                for row in csv.DictReader(f)
            ]
        with Session(self.engine) as session:
            if replace:
                session.execute(delete(Student))
            session.add_all(rows)
            session.commit()
        return len(rows)

    def is_empty(self) -> bool:
        with Session(self.engine) as session:
            return session.scalar(select(func.count(Student.id))) == 0

    # --- SELECT ---

    def select_all(self, offset: int = 0, limit: Optional[int] = None) -> List[Student]:
        stmt = select(Student).order_by(Student.id).offset(offset).limit(limit)
        with Session(self.engine) as session:
            return list(session.scalars(stmt))

    def get_by_id(self, student_id: int) -> Optional[Student]:
        with Session(self.engine) as session:
            return session.get(Student, student_id)

    def get_students_by_faculty(self, faculty: str) -> List[Student]:
        stmt = (
            select(Student)
            .where(Student.faculty == faculty)
            .order_by(Student.last_name, Student.first_name)
        )
        with Session(self.engine) as session:
            return list(session.scalars(stmt))

    def get_unique_courses(self) -> List[str]:
        stmt = select(Student.course).distinct().order_by(Student.course)
        with Session(self.engine) as session:
            return list(session.scalars(stmt))

    def get_low_grade_students(
        self, course: str, threshold: int = 30
    ) -> List[Student]:
        """Студенты выбранного курса с оценкой ниже threshold баллов"""
        stmt = (
            select(Student)
            .where(Student.course == course, Student.grade < threshold)
            .order_by(Student.grade)
        )
        with Session(self.engine) as session:
            return list(session.scalars(stmt))

    def get_average_grade_by_faculty(self, faculty: str) -> Optional[float]:
        stmt = select(func.avg(Student.grade)).where(Student.faculty == faculty)
        with Session(self.engine) as session:
            avg = session.scalar(stmt)
        return round(avg, 2) if avg is not None else None

    # --- UPDATE ---

    def update(self, student_id: int, **fields: Any) -> Optional[Student]:
        """Меняет переданные поля записи. None, если записи нет"""
        allowed = {"last_name", "first_name", "faculty", "course", "grade"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Неизвестные поля: {', '.join(sorted(unknown))}")

        with Session(self.engine, expire_on_commit=False) as session:
            student = session.get(Student, student_id)
            if student is None:
                return None
            for name, value in fields.items():
                setattr(student, name, value)
            session.commit()
            return student

    # --- DELETE ---

    def delete_many(self, student_ids: List[int]) -> int:
        """Удаляет записи по списку id, возвращает число удалённых"""
        with Session(self.engine) as session:
            result = session.execute(delete(Student).where(Student.id.in_(student_ids)))
            session.commit()
            return result.rowcount

    def delete(self, student_id: int) -> bool:
        """Удаляет запись по id. False, если записи нет"""
        with Session(self.engine) as session:
            student = session.get(Student, student_id)
            if student is None:
                return False
            session.delete(student)
            session.commit()
            return True


# --- Пользователи и сессии ---

ACCESS_TOKEN_TTL = timedelta(minutes=15)
REFRESH_TOKEN_TTL = timedelta(days=7)
PBKDF2_ITERATIONS = 200_000


def hash_password(password: str) -> str:
    """PBKDF2-SHA256 с солью, результат в виде 'salt$hash'"""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS
    )
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt, expected = stored.split("$", 1)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITERATIONS
    )
    return secrets.compare_digest(digest.hex(), expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.utcnow()


class UserRepository:
    """Регистрация пользователей и управление их сессиями (токенами)"""

    def __init__(self, engine) -> None:
        self.engine = engine
        Base.metadata.create_all(self.engine)

    # --- пользователи ---

    def create_user(self, username: str, password: str, read_only: bool) -> Optional[User]:
        """None, если такой логин уже занят"""
        with Session(self.engine, expire_on_commit=False) as session:
            if session.scalar(select(User).where(User.username == username)):
                return None
            user = User(
                username=username,
                password_hash=hash_password(password),
                read_only=read_only,
            )
            session.add(user)
            session.commit()
            return user

    def authenticate(self, username: str, password: str) -> Optional[User]:
        with Session(self.engine) as session:
            user = session.scalar(select(User).where(User.username == username))
        if user is None or not verify_password(password, user.password_hash):
            return None
        return user

    # --- сессии ---

    def create_session(self, user_id: int) -> Tuple[str, str]:
        """Создаёт сессию и возвращает (access_token, refresh_token)"""
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = _now()
        with Session(self.engine) as session:
            session.add(
                AuthSession(
                    user_id=user_id,
                    access_hash=_token_hash(access),
                    refresh_hash=_token_hash(refresh),
                    access_expires_at=now + ACCESS_TOKEN_TTL,
                    refresh_expires_at=now + REFRESH_TOKEN_TTL,
                )
            )
            session.commit()
        return access, refresh

    def get_user_by_access_token(self, access: str) -> Optional[User]:
        """Пользователь по действующему access-токену, иначе None"""
        stmt = (
            select(User)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(
                AuthSession.access_hash == _token_hash(access),
                AuthSession.access_expires_at > _now(),
            )
        )
        with Session(self.engine) as session:
            return session.scalar(stmt)

    def refresh_session(self, refresh: str) -> Optional[Tuple[str, str]]:
        """Меняет refresh-токен на новую пару токенов (старая пара перестаёт работать)"""
        with Session(self.engine) as session:
            old = session.scalar(
                select(AuthSession).where(
                    AuthSession.refresh_hash == _token_hash(refresh),
                    AuthSession.refresh_expires_at > _now(),
                )
            )
            if old is None:
                return None
            user_id = old.user_id
            session.delete(old)
            session.commit()
        return self.create_session(user_id)

    def delete_session(self, access: str) -> bool:
        """Завершает сессию по access-токену. False, если сессии нет"""
        with Session(self.engine) as session:
            result = session.execute(
                delete(AuthSession).where(AuthSession.access_hash == _token_hash(access))
            )
            session.commit()
            return result.rowcount > 0
