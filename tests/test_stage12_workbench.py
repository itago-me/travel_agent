"""阶段 12 步骤 ④：工作台列表、部分更新、选中标记。

这三块是"前端能用起来"的最小闭环：

```text
GET   /consultations              我有哪些客户（分页 / 筛选 / 搜索）
PATCH /consultations/{id}         关单、改需求
GET   /consultations/{id}/itineraries   哪一版是客户确认的
```
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import login, seed_account
from travel_agent.api import create_app

ALICE_PASSWORD = "alice-password"
BOB_PASSWORD = "bob-password"


@pytest.fixture
def world(tmp_path, monkeypatch):
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = tmp_path / "list.db"
    seed_account(database, display_name="店长")
    seed_account(
        database,
        username="alice",
        password=ALICE_PASSWORD,
        role="CONSULTANT",
        display_name="爱丽丝",
    )
    seed_account(
        database,
        username="bob",
        password=BOB_PASSWORD,
        role="CONSULTANT",
        display_name="鲍勃",
    )
    app = create_app(database)

    def client_for(username: str, password: str) -> TestClient:
        client = TestClient(app, base_url="https://testserver")
        login(client, username=username, password=password)
        return client

    return {
        "database": database,
        "app": app,
        "client_for": client_for,
        "alice": client_for("alice", ALICE_PASSWORD),
        "bob": client_for("bob", BOB_PASSWORD),
        "admin": client_for("test-admin", "test-admin-pass"),
    }


def _create(client, name: str) -> str:
    response = client.post(
        "/consultations", json={"customer_name": name, "message": f"想去{name}"}
    )
    assert response.status_code == 200, response.text
    return response.json()["consultation_id"]


# ---------------------------------------------------------------------------
# GET /consultations
# ---------------------------------------------------------------------------


def test_list_is_scoped_to_the_logged_in_consultant(world):
    _create(world["alice"], "张三")
    _create(world["bob"], "李四")

    alice = world["alice"].get("/consultations").json()
    bob = world["bob"].get("/consultations").json()
    admin = world["admin"].get("/consultations").json()

    assert [item["customer_name"] for item in alice["items"]] == ["张三"]
    assert [item["customer_name"] for item in bob["items"]] == ["李四"]
    assert admin["total"] == 2


def test_list_reports_total_for_pagination(world):
    for name in ("张三", "李四", "王五"):
        _create(world["alice"], name)

    body = world["alice"].get("/consultations?limit=2&offset=0").json()

    assert len(body["items"]) == 2
    assert body["total"] == 3, "分页控件需要总数，否则算不出页数"
    assert body["limit"] == 2
    assert body["offset"] == 0


def test_pagination_pages_do_not_overlap(world):
    for name in ("张三", "李四", "王五"):
        _create(world["alice"], name)

    first = world["alice"].get("/consultations?limit=2&offset=0").json()["items"]
    second = world["alice"].get("/consultations?limit=2&offset=2").json()["items"]

    assert {i["id"] for i in first}.isdisjoint({i["id"] for i in second})
    assert len(first) + len(second) == 3


def test_list_includes_the_owner_display_name(world):
    """管理员视角下只给一串 uuid 没有意义。"""
    _create(world["alice"], "张三")

    item = world["admin"].get("/consultations").json()["items"][0]

    assert item["consultant_name"] == "爱丽丝"


def test_list_filters_by_status(world):
    closed = _create(world["alice"], "已结束")
    _create(world["alice"], "进行中")
    world["alice"].patch(f"/consultations/{closed}", json={"status": "CLOSED"})

    body = world["alice"].get("/consultations?status=CLOSED").json()

    assert [item["customer_name"] for item in body["items"]] == ["已结束"]
    assert body["total"] == 1, "总数必须跟着筛选条件走，否则页数会算错"


def test_list_searches_by_customer_name(world):
    _create(world["alice"], "张三")
    _create(world["alice"], "张三丰")
    _create(world["alice"], "李四")

    body = world["alice"].get("/consultations?q=张三").json()

    assert {item["customer_name"] for item in body["items"]} == {"张三", "张三丰"}


def test_search_wildcards_are_escaped(world):
    """用户输入 ``%`` 不能被当成 SQL 通配符，否则它会匹配到全部。"""
    _create(world["alice"], "张三")
    _create(world["alice"], "李四")

    assert world["alice"].get("/consultations?q=%25").json()["total"] == 0


def test_list_rejects_absurd_page_sizes(world):
    assert world["alice"].get("/consultations?limit=0").status_code == 422
    assert world["alice"].get("/consultations?limit=1000").status_code == 422


def test_list_requires_login(world):
    anonymous = TestClient(world["app"], base_url="https://testserver")

    assert anonymous.get("/consultations").status_code == 401


# ---------------------------------------------------------------------------
# PATCH /consultations/{id}
# ---------------------------------------------------------------------------


def test_patch_closes_a_consultation(world):
    consultation_id = _create(world["alice"], "张三")

    response = world["alice"].patch(
        f"/consultations/{consultation_id}", json={"status": "CLOSED"}
    )

    assert response.status_code == 200
    assert response.json()["status"] == "CLOSED"


def test_patch_is_partial(world):
    """只传 status 时，需求不能被清空。"""
    consultation_id = _create(world["alice"], "张三")
    before = world["alice"].get(f"/consultations/{consultation_id}").json()

    world["alice"].patch(f"/consultations/{consultation_id}", json={"status": "CLOSED"})

    after = world["alice"].get(f"/consultations/{consultation_id}").json()
    assert after["trip_requirements"] == before["trip_requirements"]


def test_patch_updates_requirements(world):
    consultation_id = _create(world["alice"], "张三")

    response = world["alice"].patch(
        f"/consultations/{consultation_id}",
        json={"trip_requirements": {"destination": "成都", "traveler_count": 3}},
    )

    assert response.json()["trip_requirements"]["destination"] == "成都"


def test_patch_rejects_unknown_status(world):
    consultation_id = _create(world["alice"], "张三")

    response = world["alice"].patch(
        f"/consultations/{consultation_id}", json={"status": "DONE"}
    )

    assert response.status_code == 400


def test_patch_rejects_an_empty_body(world):
    consultation_id = _create(world["alice"], "张三")

    assert (
        world["alice"].patch(f"/consultations/{consultation_id}", json={}).status_code
        == 400
    )


def test_patch_cannot_touch_someone_elses_consultation(world):
    """新写入口必须过归属校验——否则顾问能关掉别人的单。"""
    consultation_id = _create(world["alice"], "张三")

    response = world["bob"].patch(
        f"/consultations/{consultation_id}", json={"status": "CLOSED"}
    )

    assert response.status_code == 404
    # 且确实没被改
    assert (
        world["alice"].get(f"/consultations/{consultation_id}").json()["status"]
        == "OPEN"
    )


def test_ownership_is_checked_before_parameter_validation(world):
    """先 404 再 400：否则可以用"参数错"与"不是你的"的差异探测别人的会话。"""
    consultation_id = _create(world["alice"], "张三")

    response = world["bob"].patch(
        f"/consultations/{consultation_id}", json={"status": "NOT-A-STATUS"}
    )

    assert response.status_code == 404


def test_patch_writes_an_audit_event(world):
    consultation_id = _create(world["alice"], "张三")

    world["alice"].patch(f"/consultations/{consultation_id}", json={"status": "CLOSED"})

    from travel_agent.application import create_consultation_service

    events = create_consultation_service(world["database"]).repository.list_audit_events(
        consultation_id
    )
    assert any(event.event_type == "STATUS_CHANGED" for event in events)


# ---------------------------------------------------------------------------
# itineraries 的 selected 标记
# ---------------------------------------------------------------------------


def test_itineraries_marks_the_selected_version(world):
    from travel_agent.application import create_consultation_service

    consultation_id = _create(world["alice"], "张三")
    repository = create_consultation_service(world["database"]).repository
    first_id, _ = repository.save_itinerary_version(
        consultation_id, {"summary": "方案一"}, [], {}
    )
    repository.save_itinerary_version(consultation_id, {"summary": "方案二"}, [], {})
    repository.select_itinerary_version(consultation_id, first_id)

    versions = world["alice"].get(
        f"/consultations/{consultation_id}/itineraries"
    ).json()

    selected = [version for version in versions if version["selected"]]
    assert len(selected) == 1
    assert selected[0]["id"] == first_id


def test_no_selection_means_no_version_is_marked(world):
    from travel_agent.application import create_consultation_service

    consultation_id = _create(world["alice"], "张三")
    repository = create_consultation_service(world["database"]).repository
    repository.save_itinerary_version(consultation_id, {"summary": "方案一"}, [], {})

    versions = world["alice"].get(
        f"/consultations/{consultation_id}/itineraries"
    ).json()

    assert versions and not any(version["selected"] for version in versions)


# ---------------------------------------------------------------------------
# 静态前端托管
# ---------------------------------------------------------------------------


def test_frontend_is_not_mounted_when_absent(tmp_path, monkeypatch):
    """前端还没构建时后端必须能正常启动，否则开发和 CI 会被展示层挡住。"""
    monkeypatch.delenv("TRAVEL_AGENT_WEB_DIR", raising=False)
    # 默认路径 web/dist 相对工作目录;切到空目录,不受开发机上是否构建过前端影响
    monkeypatch.chdir(tmp_path)
    app = create_app(tmp_path / "no_web.db")

    assert not any(getattr(route, "name", "") == "web" for route in app.routes)
    assert TestClient(app).get("/health").status_code == 200


def test_frontend_is_served_from_the_same_origin(tmp_path, monkeypatch):
    """同源是 cookie 方案的前提：跨源要 CORS + credentials，麻烦且容易错。"""
    built = tmp_path / "dist"
    built.mkdir()
    (built / "index.html").write_text("<!doctype html><h1>工作台</h1>")
    (built / "app.js").write_text("console.log('ok')")
    monkeypatch.setenv("TRAVEL_AGENT_WEB_DIR", str(built))

    client = TestClient(create_app(tmp_path / "web.db"))

    assert client.get("/").status_code == 200
    assert "工作台" in client.get("/").text
    assert client.get("/app.js").status_code == 200


def test_static_mount_does_not_shadow_the_api(tmp_path, monkeypatch):
    """挂载必须在所有 API 路由之后，否则 /health 会被当成静态文件去找。"""
    built = tmp_path / "dist"
    built.mkdir()
    (built / "index.html").write_text("<!doctype html><h1>x</h1>")
    monkeypatch.setenv("TRAVEL_AGENT_WEB_DIR", str(built))

    client = TestClient(create_app(tmp_path / "shadow.db"))

    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").json()["info"]["title"]


def _spa_client(tmp_path, monkeypatch) -> TestClient:
    built = tmp_path / "dist"
    (built / "assets").mkdir(parents=True)
    (built / "index.html").write_text("<!doctype html><h1>SPA</h1>")
    (built / "assets" / "app.js").write_text("console.log('ok')")
    monkeypatch.setenv("TRAVEL_AGENT_WEB_DIR", str(built))
    return TestClient(create_app(tmp_path / "spa.db"))


def test_client_side_routes_fall_back_to_index(tmp_path, monkeypatch):
    """刷新 /c/<id> 这类前端路由时浏览器直接请求后端，必须拿到 index.html。"""
    client = _spa_client(tmp_path, monkeypatch)

    for path in ("/login", "/c/cff55bb2-4277-4407-9ba1-42ee89d25599"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert "SPA" in response.text
    assert client.get("/assets/app.js").text == "console.log('ok')"


def test_spa_fallback_never_swallows_api_or_asset_misses(tmp_path, monkeypatch):
    """API 用错与资源缺失都要保持 404，回退成 HTML 只会掩盖错误。"""
    client = _spa_client(tmp_path, monkeypatch)

    assert client.get("/consultations/x/no-such-route").status_code == 404
    assert client.get("/auth/nope").status_code == 404
    missing_asset = client.get("/assets/app-missing.js")
    assert missing_asset.status_code == 404
    assert "SPA" not in missing_asset.text


def test_spa_fallback_only_serves_get(tmp_path, monkeypatch):
    """只有浏览器导航（GET/HEAD）才回退到 index.html。

    如果 POST 也回退，一个写错的接口路径会返回 200 的 HTML——
    调用方以为成功，测试也会被骗过去（阶段 11 遗留的两条测试就是这么"通过"的）。
    """
    built = tmp_path / "dist"
    built.mkdir()
    (built / "index.html").write_text("<!doctype html><h1>工作台</h1>")
    monkeypatch.setenv("TRAVEL_AGENT_WEB_DIR", str(built))

    client = TestClient(create_app(tmp_path / "spa.db"), base_url="https://testserver")

    # 前端路由：刷新可用
    assert client.get("/c/abc-123").status_code == 200
    assert client.head("/c/abc-123").status_code == 200
    # 写接口写错路径：必须是 404，不能是 200/405
    assert client.post("/no-such-endpoint").status_code == 404
    # 缺失的静态资源：404，不能回退成 HTML（否则浏览器把 HTML 当脚本执行）
    assert client.get("/assets/missing.js").status_code == 404
    # API 前缀下的未知路径：404 JSON
    assert client.get("/consultations/nope").status_code == 401
