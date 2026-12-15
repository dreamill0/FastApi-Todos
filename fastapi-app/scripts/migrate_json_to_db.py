"""todo.json 데이터를 DATABASE_URL 이 가리키는 DB로 옮긴다.

사용법:
    docker compose exec fastapi-app python scripts/migrate_json_to_db.py            # /app/todo.json
    DATABASE_URL=... python scripts/migrate_json_to_db.py path/to/todo.json        # 로컬에서

- id를 그대로 유지해서 넣는다 (화면/북마크 등에서 쓰던 id가 바뀌지 않음).
- 이미 같은 id가 DB에 있으면 건너뛰므로 여러 번 실행해도 중복되지 않는다.
- PostgreSQL이면 마지막에 id 시퀀스를 max(id)로 맞춰, 이후 새로 추가할 때 id가 충돌하지 않게 한다.
"""
import json
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_DIR))                 # database.py / models.py 를 import 하기 위함

from sqlalchemy import func, select, text  # noqa: E402

from database import Base, SessionLocal, engine  # noqa: E402
from models import Todo  # noqa: E402

FIELDS = ("id", "title", "description", "category", "priority", "completed")


def main() -> None:
    json_path = Path(sys.argv[1]) if len(sys.argv) > 1 else APP_DIR / "todo.json"
    items = json.loads(json_path.read_text(encoding="utf-8"))

    Base.metadata.create_all(bind=engine)
    inserted = skipped = 0
    with SessionLocal() as db:
        existing_ids = set(db.scalars(select(Todo.id)))
        for item in items:
            if item["id"] in existing_ids:
                skipped += 1
                continue
            db.add(Todo(**{k: item[k] for k in FIELDS if k in item}))
            inserted += 1
        db.commit()

        if engine.dialect.name == "postgresql":
            max_id = db.scalar(select(func.max(Todo.id)))
            if max_id is not None:
                db.execute(
                    text("SELECT setval(pg_get_serial_sequence('todos', 'id'), :max_id)"),
                    {"max_id": max_id},
                )
                db.commit()

    print(f"{json_path}: {len(items)}건 중 {inserted}건 추가, {skipped}건은 이미 있어서 건너뜀")


if __name__ == "__main__":
    main()
