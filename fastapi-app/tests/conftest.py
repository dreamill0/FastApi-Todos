import base64
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from pytest_html import extras
from pytest_metadata.plugin import metadata_key
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from tests.ui_config import BASE_URL

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def pytest_configure(config):
    config.stash[metadata_key]["Target URL"] = BASE_URL
    config.stash[metadata_key]["UI Frameworks"] = "Selenium (Chrome headless), Playwright (Chromium headless)"
    config.stash[metadata_key]["Scope"] = "To-Do List UI: 추가/완료토글/수정/삭제"


@pytest.fixture(autouse=True)
def test_db():
    """TestClient로 main을 직접 호출하는 테스트는 테스트마다 새 in-memory SQLite DB를 쓴다."""
    import main
    from database import Base, get_db

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,                    # 모든 세션이 같은 in-memory 연결을 공유
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_get_db
    yield TestingSession
    main.app.dependency_overrides.pop(get_db, None)
    engine.dispose()


@pytest.fixture(scope="session")
def live_server(tmp_path_factory):
    """UI 테스트 동안 임시 SQLite DB를 쓰는 로컬 uvicorn 서버를 띄운다."""
    db_file = tmp_path_factory.mktemp("live_server") / "todos.db"

    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8765"],
        cwd=PROJECT_ROOT,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db_file}"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 15
        ready = False
        while time.monotonic() < deadline:
            try:
                urlopen(f"{BASE_URL}/todos", timeout=1)
                ready = True
                break
            except URLError:
                time.sleep(0.3)
        if not ready:
            raise RuntimeError("UI 테스트용 로컬 서버가 기동되지 않았습니다.")
        yield BASE_URL
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed:
        return

    extra = getattr(report, "extras", [])
    driver = item.funcargs.get("driver")
    page = item.funcargs.get("page")
    try:
        if driver is not None:
            png = driver.get_screenshot_as_png()
        elif page is not None:
            png = page.screenshot()
        else:
            png = None
        if png is not None:
            extra.append(extras.image(base64.b64encode(png).decode("ascii")))
    except Exception:
        pass
    report.extras = extra
