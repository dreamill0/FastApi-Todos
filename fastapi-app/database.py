"""DB 연결 설정.

접속 정보는 DATABASE_URL 환경변수로 받는다.
- docker compose: postgresql+psycopg://<user>:<pw>@postgres:5432/<db>
- 로컬 실행/테스트: 값이 없으면 sqlite 파일(todos.db)을 사용
"""
import os
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATABASE_URL = f"sqlite:///{BASE_DIR / 'todos.db'}"


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        # FastAPI는 동기 엔드포인트를 스레드풀에서 돌리므로 같은 연결을 여러 스레드가 쓸 수 있게 허용
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


DATABASE_URL = os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)
engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """요청마다 세션을 하나 열고 끝나면 닫는 FastAPI 의존성."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
