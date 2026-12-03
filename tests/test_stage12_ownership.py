"""阶段 12 步骤 ③：归属隔离。

四个改动解决同一个业务问题的四个环节，测试也要分开证明：

1. **业务端点认 cookie** —— 共享 token 进不来（否则隔离有后门）
2. **查单校验归属** —— A 读 B 的会话得到 404（不是 403，403 会暴露 id 存在）
3. **创建强制归属** —— 请求体里的 consultant_id 对普通顾问无效
4. **管理员视角** —— 能看全部，能代建

第 2 条的核心不是"挡住"，而是**返回 404 而非 403**：403 等于告诉对方
"这个 id 真实存在"，可以被用来枚举。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import login, seed_account
from travel_agent.api import create_app

ALICE = "alice"
ALICE_PASSWORD = "alice-password"
BOB = "bob"
BOB_PASSWORD = "bob-password"


@pytest.fixture
def world(tmp_path, monkeypatch):
    """一个应用 + 两个顾问 + 一个管理员。"""
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = tmp_path / "ownership.db"
    admin = seed_account(database)             # 默认管理员
    alice = seed_account(
        database, username=ALICE, password=ALICE_PASSWORD, role="CONSULTANT"
    )
    bob = seed_account(
        database, username=BOB, password=BOB_PASSWORD, role="CONSULTANT"
    )
    app = create_app(database)

    def client_for(username: str | None = None, password: str | None = None):
        client = TestClient(app, base_url="https://testserver")
        if username is not None:
            login(client, username=username, password=password)
        return client

    return {
        "app": app,
        "database": database,
        "admin": admin,
        "alice": alice,
        "bob": bob,
        "client_for": client_for,
    }


def _create_consultation(client, name: str) -> str:
    response = client.post(
        "/consultations", json={"customer_name": name, "message": f"想去{name}"}
    )
    assert response.status_code == 200, response.text
    return response.json()["consultation_id"]


# ---------------------------------------------------------------------------
# ③ 创建时强制归属
# ---------------------------------------------------------------------------


def test_consultant_owns_what_they_create(world):
    client = world["client_for"](ALICE, ALICE_PASSWORD)
    consultation_id = _create_consultation(client, "杭州")

    body = client.get(f"/consultations/{consultation_id}").json()

    assert body["customer_name"] == "杭州"
    # 归属来自登录身份：bob 看不到这条，说明它确实挂在 alice 名下
    assert (
        world["client_for"](BOB, BOB_PASSWORD)
        .get(f"/consultations/{consultation_id}")
        .status_code
        == 404
    )


def test_request_body_cannot_assign_someone_else(world):
    """普通顾问传别人的 consultant_id 会被忽略。"""
    client = world["client_for"](ALICE, ALICE_PASSWORD)

    response = client.post(
        "/consultations",
        json={
            "consultant_id": world["bob"].id,      # 试图挂到 bob 名下
            "customer_name": "张三",
            "message": "去杭州",
        },
    )

    assert response.status_code == 200
    created = response.json()["consultation_id"]
    # bob 看不到它 → 说明归属确实是 alice
    assert (
        world["client_for"](BOB, BOB_PASSWORD)
        .get(f"/consultations/{created}")
        .status_code
        == 404
    )


def test_admin_may_assign_the_owner(world):
    """管理员代建：显式指定负责人。"""
    client = world["client_for"](world["admin"].username, "test-admin-pass")

    response = client.post(
        "/consultations",
        json={
            "consultant_id": world["bob"].id,
            "customer_name": "李四",
            "message": "去成都",
        },
    )

    assert response.status_code == 200
    created = response.json()["consultation_id"]
    # bob 能看到 → 归属生效
    assert (
        world["client_for"](BOB, BOB_PASSWORD)
        .get(f"/consultations/{created}")
        .status_code
        == 200
    )


# ---------------------------------------------------------------------------
# ② 查单校验归属
# ---------------------------------------------------------------------------


def test_consultant_reading_another_consultants_record_gets_404(world):
    """核心断言：不是 403，是 404——403 会确认这个 id 存在。"""
    alice_consultation = _create_consultation(
        world["client_for"](ALICE, ALICE_PASSWORD), "杭州"
    )

    response = world["client_for"](BOB, BOB_PASSWORD).get(
        f"/consultations/{alice_consultation}"
    )

    assert response.status_code == 404
    # 与"真的不存在"返回完全一致，无法区分
    missing = world["client_for"](BOB, BOB_PASSWORD).get("/consultations/nope")
    assert missing.status_code == 404
    assert missing.json() == response.json()


def test_every_id_scoped_route_enforces_ownership(world):
    """逐条验证：新增 id 端点忘了调 _require_owned，这个测试会失败。

    这是"归属校验只放在入口"这个取舍的守门人——没有它，漏一个端点就是漏洞。
    """
    alice_consultation = _create_consultation(
        world["client_for"](ALICE, ALICE_PASSWORD), "杭州"
    )
    bob = world["client_for"](BOB, BOB_PASSWORD)

    probes = [
        ("GET", f"/consultations/{alice_consultation}", None),
        ("PATCH", f"/consultations/{alice_consultation}", {"status": "CLOSED"}),
        ("POST", f"/consultations/{alice_consultation}/chat", {"message": "x"}),
        ("GET", f"/consultations/{alice_consultation}/itineraries", None),
        (
            "POST",
            f"/consultations/{alice_consultation}/itineraries/v1/select",
            None,
        ),
        ("POST", f"/consultations/{alice_consultation}/chat/stream", {"message": "x"}),
        ("GET", f"/consultations/{alice_consultation}/usage", None),
    ]
    for method, path, body in probes:
        response = bob.request(method, path, json=body) if body else bob.request(method, path)
        assert response.status_code == 404, (
            f"{method} {path} 没有校验归属，返回 {response.status_code}"
        )


def test_list_endpoint_never_reveals_other_consultants_records(world):
    """列表是"批量出口"，泄漏一次就是整批，所以单独断言。"""
    _create_consultation(world["client_for"](ALICE, ALICE_PASSWORD), "杭州")
    _create_consultation(world["client_for"](BOB, BOB_PASSWORD), "成都")

    bob_items = world["client_for"](BOB, BOB_PASSWORD).get("/consultations").json()

    assert [item["customer_name"] for item in bob_items["items"]] == ["成都"]
    assert bob_items["total"] == 1


def test_admin_can_read_any_record(world):
    alice_consultation = _create_consultation(
        world["client_for"](ALICE, ALICE_PASSWORD), "杭州"
    )

    response = world["client_for"](
        world["admin"].username, "test-admin-pass"
    ).get(f"/consultations/{alice_consultation}")

    assert response.status_code == 200


# ---------------------------------------------------------------------------
# ① 业务端点只认 cookie
# ---------------------------------------------------------------------------


def test_unauthenticated_request_gets_401(world):
    anonymous = world["client_for"]()

    assert anonymous.get("/consultations/anything").status_code == 401


def test_customer_preferences_stay_shared(world):
    """按阶段 12 的决定：客户偏好跨顾问共享。"""
    alice = world["client_for"](ALICE, ALICE_PASSWORD)
    bob = world["client_for"](BOB, BOB_PASSWORD)

    alice.put("/customers/cust-1/preferences/seat", json={"value": "靠窗"})

    response = bob.get("/customers/cust-1/preferences")
    assert response.status_code == 200
    assert response.json()[0]["value"] == "靠窗"


# ---------------------------------------------------------------------------
# 列表隔离（仓储层已有，这里证明端点拿到的是"我的"）
# ---------------------------------------------------------------------------


def test_each_consultant_sees_only_their_own_records(world):
    alice_client = world["client_for"](ALICE, ALICE_PASSWORD)
    bob_client = world["client_for"](BOB, BOB_PASSWORD)
    _create_consultation(alice_client, "杭州")
    _create_consultation(bob_client, "成都")

    # 没有列表端点（步骤 ④ 才做），用仓储直接验证过滤条件生效
    from travel_agent.application import create_consultation_service

    repository = create_consultation_service(world["database"]).repository
    alice_rows = repository.list_consultations(world["alice"].id)
    bob_rows = repository.list_consultations(world["bob"].id)
    admin_rows = repository.list_consultations(None)

    assert [row["customer_name"] for row in alice_rows] == ["杭州"]
    assert [row["customer_name"] for row in bob_rows] == ["成都"]
    assert len(admin_rows) == 2
