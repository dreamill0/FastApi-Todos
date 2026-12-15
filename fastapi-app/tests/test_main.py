from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def create(**fields):
    res = client.post("/todos", json=fields)
    assert res.status_code == 201
    return res.json()


def test_get_todos_with_category_filter():
    # 서로 다른 카테고리를 가진 두 개의 투두 생성
    create(title="공부하기", description="파이썬 공부", category="공부", priority="상")
    create(title="운동하기", description="헬스장 가기", category="개인", priority="중")

    # 1. "공부" 카테고리로 필터링 조회 요청
    response = client.get("/todos?category=공부")
    assert response.status_code == 200
    data = response.json()

    # "공부" 카테고리 항목만 1개 반환되는지 확인
    assert len(data) == 1
    assert data[0]["title"] == "공부하기"
    assert data[0]["category"] == "공부"

    # 2. "전체"는 필터링하지 않음
    assert len(client.get("/todos?category=전체").json()) == 2

    # 3. 존재하지 않는 카테고리로 조회 시 빈 리스트 반환 확인
    response_empty = client.get("/todos?category=존재안함")
    assert response_empty.status_code == 200
    assert response_empty.json() == []


def test_crud_flow():
    todo = create(title="할 일")
    assert todo == {
        "id": todo["id"], "title": "할 일", "description": "",
        "category": "일반", "priority": "중", "completed": False,
    }

    res = client.put(f"/todos/{todo['id']}", json={"title": "수정됨", "completed": True})
    assert res.status_code == 200
    assert res.json()["title"] == "수정됨" and res.json()["completed"] is True

    res = client.patch(f"/todos/{todo['id']}/status", json={"completed": False})
    assert res.status_code == 200 and res.json()["completed"] is False

    assert client.delete(f"/todos/{todo['id']}").status_code == 204
    assert client.get("/todos").json() == []


def test_not_found_and_validation():
    assert client.put("/todos/999", json={"title": "x"}).status_code == 404
    assert client.patch("/todos/999/status", json={"completed": True}).status_code == 404
    assert client.delete("/todos/999").status_code == 404
    assert client.post("/todos", json={"description": "no title"}).status_code == 422


def test_sort_and_pagination():
    for title in ["b", "a", "c"]:
        create(title=title)

    titles = lambda q: [t["title"] for t in client.get(f"/todos?{q}").json()]  # noqa: E731
    assert titles("") == ["b", "a", "c"]                         # 기본: id 오름차순
    assert titles("sort_by=title") == ["a", "b", "c"]
    assert titles("sort_by=title&order=desc") == ["c", "b", "a"]
    assert titles("sort_by=id&order=desc") == ["c", "a", "b"]
    assert titles("sort_by=없는필드&order=desc") == ["b", "a", "c"]  # 잘못된 필드명은 정렬 생략
    assert titles("skip=1&limit=1") == ["a"]
