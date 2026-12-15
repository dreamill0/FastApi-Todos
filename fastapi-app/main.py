import logging
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from prometheus_fastapi_instrumentator import Instrumentator  # Prometheus 메트릭 수집
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from database import Base, engine, get_db

BASE_DIR = Path(__file__).resolve().parent       # main.py 가 있는 폴더
INDEX_FILE = BASE_DIR / "templates" / "index.html"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)        # 테이블이 없으면 생성 (이미 있으면 그대로 둠)
    yield


app = FastAPI(title="To-Do List API", lifespan=lifespan)

# Prometheus 메트릭 엔드포인트(/metrics) 자동 수집 설정
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)

# 액세스 로그를 표준 출력(stdout)으로 기록
# Docker가 stdout을 컨테이너 로그로 저장하고, Alloy가 그 로그를 읽어 Loki로 전송
custom_logger = logging.getLogger("custom.access")
custom_logger.setLevel(logging.INFO)
custom_logger.addHandler(logging.StreamHandler(sys.stdout))
custom_logger.propagate = False                  # 상위 로거로 넘겨 두 번 찍히는 것을 방지

# uvicorn 기본 액세스 로그 끄기 (아래 미들웨어가 대신 기록)
# 켜 두면 요청 1번에 로그가 2줄씩 남아 대시보드 카운트가 2배가 됨
logging.getLogger("uvicorn.access").disabled = True


@app.middleware("http")                          # 모든 요청을 한 줄씩 기록
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    duration = time.perf_counter() - start
    client = request.client.host if request.client else "-"
    # 형식: IP - "METHOD PATH HTTP/1.1" 상태코드 응답시간 → 7번 LogQL 쿼리가 이 형식으로 파싱
    custom_logger.info(
        f'{client} - "{request.method} {request.url.path} HTTP/1.1" '
        f'{response.status_code} {duration:.3f}s'
    )
    return response

class TodoIn(BaseModel):                         # 클라이언트가 보내는 데이터 (id 없음)
    title: str = Field(min_length=1, max_length=100)
    description: str = ""
    category: str = "일반"
    priority: str = "중"
    completed: bool = False

class TodoStatusUpdate(BaseModel):
    completed: bool

class TodoItem(TodoIn):                          # 서버가 돌려주는 데이터 (id 있음)
    model_config = ConfigDict(from_attributes=True)   # SQLAlchemy 객체 → 응답 모델 변환 허용
    id: int


# 정렬 허용 컬럼 (예전 JSON 방식과 동일하게, 그 외 값이면 정렬을 건너뛰고 id 순서 유지)
SORTABLE_COLUMNS = {
    "id": models.Todo.id,
    "title": models.Todo.title,
    "description": models.Todo.description,
    "category": models.Todo.category,
    "priority": models.Todo.priority,
    "completed": models.Todo.completed,
}


def get_todo_or_404(db: Session, todo_id: int) -> models.Todo:
    todo = db.get(models.Todo, todo_id)
    if todo is None:
        raise HTTPException(404, "To-Do item not found")
    return todo


@app.get("/todos")                                            # 목록 조회 (카테고리, 정렬, 페이지네이션 지원)
def get_todos(
    category: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    sort_by: str = "id",
    order: str = "asc",
    db: Session = Depends(get_db),
) -> list[TodoItem]:
    stmt = select(models.Todo)

    # 1. 카테고리 필터링 (전체가 아니거나 값이 있을 때)
    if category and category != "전체":
        stmt = stmt.where(models.Todo.category == category)

    # 2. 정렬 (Sorting) - 값이 같으면 id 오름차순 (예전 파이썬 안정 정렬과 같은 결과)
    column = SORTABLE_COLUMNS.get(sort_by)
    if column is not None:
        if column.type.python_type is str and db.get_bind().dialect.name == "postgresql":
            column = column.collate("C")                     # 파이썬 문자열 비교(코드포인트 순)와 맞춤
        stmt = stmt.order_by(column.desc() if order.lower() == "desc" else column.asc())
    stmt = stmt.order_by(models.Todo.id.asc())

    # 3. 페이지네이션 (Skip & Limit)
    if skip >= 0 and limit >= 0:
        return db.scalars(stmt.offset(skip).limit(limit)).all()
    todos = db.scalars(stmt).all()                           # 음수 값은 예전처럼 파이썬 슬라이싱 규칙 그대로
    return todos[skip : skip + limit]


@app.post("/todos", status_code=201)                           # 할 일 추가
def create_todo(payload: TodoIn, db: Session = Depends(get_db)) -> TodoItem:
    todo = models.Todo(**payload.model_dump())
    db.add(todo)
    db.commit()
    return todo


@app.put("/todos/{todo_id}", responses={404: {"description": "Not Found"}})  # 전체 수정
def update_todo(todo_id: int, payload: TodoIn, db: Session = Depends(get_db)) -> TodoItem:
    todo = get_todo_or_404(db, todo_id)
    for field, value in payload.model_dump().items():
        setattr(todo, field, value)
    db.commit()
    return todo


@app.delete("/todos/{todo_id}", status_code=204, responses={404: {"description": "Not Found"}})  # 삭제
def delete_todo(todo_id: int, db: Session = Depends(get_db)) -> None:
    db.delete(get_todo_or_404(db, todo_id))
    db.commit()


@app.patch("/todos/{todo_id}/status", responses={404: {"description": "Not Found"}})  # 완료 상태만 수정
def update_todo_status(todo_id: int, payload: TodoStatusUpdate, db: Session = Depends(get_db)) -> TodoItem:
    todo = get_todo_or_404(db, todo_id)
    todo.completed = payload.completed
    db.commit()
    return todo


@app.get("/", include_in_schema=False)                         # 프론트엔드 HTML 화면 서빙
def read_root() -> FileResponse:
    return FileResponse(INDEX_FILE, media_type="text/html")
