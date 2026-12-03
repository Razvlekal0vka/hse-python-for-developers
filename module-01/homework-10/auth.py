# Маршрутизатор /auth и зависимости для проверки доступа
#
# Авторизация по user_token/refresh:
#   - POST /auth/register — регистрация (логин, пароль, флаг read_only)
#   - POST /auth/login    — вход, выдаёт пару access_token + refresh_token
#   - POST /auth/refresh  — обмен refresh_token на новую пару токенов
#   - POST /auth/logout   — выход, сессия (оба токена) становится недействительной
#
# Все остальные эндпоинты требуют заголовок "Authorization: Bearer <access_token>".
# Пользователи с read_only=True могут выполнять только GET-запросы.

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from cache import cache
from database import ACCESS_TOKEN_TTL, User, UserRepository


# --- Схемы ---

class RegisterIn(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)
    # По умолчанию новый пользователь получает права только на чтение
    read_only: bool = True


class LoginIn(BaseModel):
    username: str
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    read_only: bool


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = int(ACCESS_TOKEN_TTL.total_seconds())


# --- Зависимости ---

bearer = HTTPBearer(auto_error=False)
users_repo: UserRepository  # задаётся в main.py через init_auth()


def init_auth(repo: UserRepository) -> None:
    global users_repo
    users_repo = repo


def get_users_repo() -> UserRepository:
    return users_repo


def get_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
) -> str:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return credentials.credentials


def get_current_user(
    token: str = Depends(get_token),
    repo: UserRepository = Depends(get_users_repo),
) -> User:
    user = repo.get_user_by_access_token(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Токен недействителен или истёк",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def check_permissions(request: Request, user: User = Depends(get_current_user)) -> User:
    """Пускает только авторизованных; read_only-пользователям разрешено только чтение"""
    if user.read_only and request.method not in READ_METHODS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="У пользователя права только на чтение",
        )
    return user


# --- Маршрутизатор ---

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterIn, repo: UserRepository = Depends(get_users_repo)):
    user = repo.create_user(data.username, data.password, data.read_only)
    if user is None:
        raise HTTPException(status_code=409, detail="Пользователь уже существует")
    return user


@router.post("/login", response_model=TokensOut)
def login(data: LoginIn, repo: UserRepository = Depends(get_users_repo)):
    user = repo.authenticate(data.username, data.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )
    access, refresh = repo.create_session(user.id)
    return TokensOut(access_token=access, refresh_token=refresh)


@router.post("/refresh", response_model=TokensOut)
def refresh(data: RefreshIn, repo: UserRepository = Depends(get_users_repo)):
    tokens = repo.refresh_session(data.refresh_token)
    if tokens is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh-токен недействителен или истёк",
        )
    access, refresh_token = tokens
    return TokensOut(access_token=access, refresh_token=refresh_token)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    token: str = Depends(get_token),
    repo: UserRepository = Depends(get_users_repo),
):
    if not repo.delete_session(token):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Сессия не найдена",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(response: Response, user: User = Depends(get_current_user)):
    # Ключ кеша свой для каждого пользователя
    value, hit = cache.get_or_set(
        f"/auth/me?user_id={user.id}",
        lambda: UserOut.model_validate(user).model_dump(),
    )
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    return value
