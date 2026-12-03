"""阶段 12 步骤 ②-5.3：认证端点。

## 为什么测试必须用 ``https://testserver``

会话 cookie 带 ``Secure`` 属性，而 ``Secure`` 的定义就是"只在加密通道发送"。
httpx 的 TestClient 会严格遵守：base_url 是 ``http://testserver`` 时，cookie 会被
**存下来但不发送**，于是登录后紧接着的 ``/auth/me`` 立刻 401。

这不是 bug，是 ``Secure`` 在起作用。真实的本地开发不受影响——浏览器把
``http://localhost`` 视为安全上下文，``Secure`` cookie 仍然可用；只有"明文 HTTP +
非 localhost"这种异形环境才需要 ``TRAVEL_AGENT_COOKIE_SECURE=0``。

## 覆盖的安全性质

- 用户不存在与密码错误返回**同一句文案**（防用户名枚举）
- 停用账号即使密码正确也拒绝
- 会话过期返回可区分的文案，并顺手删掉那一行
- cookie 带 HttpOnly / Secure / SameSite
- 库里存的是 token 的 sha256，不是 token 原文
"""

from __future__ import annotations

import hashlib
import sqlite3
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from travel_agent.api import CSRF_HEADER, create_app
from travel_agent.application import create_consultation_service
from travel_agent.auth import hash_password
from travel_agent.authn import SESSION_COOKIE
from travel_agent.domain import Consultant, Session, utc_now

PASSWORD = "admin-pass-1"


def _iso(offset_hours: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=offset_hours)).isoformat()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """一个带管理员账号的应用，以及能直接用它的测试客户端。"""
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = Path(tempfile.mkdtemp()) / "auth.db"
    app = create_app(database, api_token="shared-token")
    repository = create_consultation_service(database).repository
    repository.create_consultant(
        Consultant(
            id="u-admin",
            username="admin",
            password_hash=hash_password(PASSWORD),
            display_name="管理员",
            role="ADMIN",
        )
    )
    return {
        "app": app,
        "repo": repository,
        "db": database,
        # https：Secure cookie 才会被发送，见模块文档
        "client": TestClient(app, base_url="https://testserver"),
    }


#: 状态变更请求必须带的头。带 cookie 时缺它会被 403（见 test_stage12_guards）。
CSRF = {CSRF_HEADER: "XMLHttpRequest"}


def _login(client, username="admin", password=PASSWORD, headers=None):
    return client.post(
        "/auth/login",
        json={"username": username, "password": password},
        headers=headers,
    )


# ---------------------------------------------------------------------------
# 登录
# ---------------------------------------------------------------------------


def test_login_sets_a_session_cookie(env):
    response = _login(env["client"])

    assert response.status_code == 200
    assert SESSION_COOKIE in response.cookies


def test_login_response_never_leaks_the_password_hash(env):
    body = _login(env["client"]).json()

    assert body["username"] == "admin"
    assert body["role"] == "ADMIN"
    assert "password_hash" not in body
    assert "password" not in body


def test_cookie_carries_the_three_security_attributes(env):
    header = _login(env["client"]).headers["set-cookie"].lower()

    assert "httponly" in header      # JS 读不到 → 抗 XSS 窃取
    assert "secure" in header        # 只走 HTTPS
    assert "samesite=lax" in header  # 跨站 POST 不带 → 挡大部分 CSRF


def test_unknown_user_and_wrong_password_are_indistinguishable(env):
    """两句文案必须完全一致，否则可以用来枚举用户名。"""
    wrong = _login(env["client"], password="definitely-wrong")
    ghost = _login(env["client"], username="no-such-user", password="whatever")

    assert wrong.status_code == ghost.status_code == 401
    assert wrong.json()["detail"] == ghost.json()["detail"]


def test_inactive_account_is_rejected_even_with_the_right_password(env):
    env["repo"].update_consultant("u-admin", is_active=False)

    response = _login(env["client"])

    assert response.status_code == 401
    assert response.json()["detail"] == "账号已停用"


def test_each_login_creates_its_own_session(env):
    """同一顾问多设备登录 → 多条会话，"踢掉某一台"才有意义。"""
    first = TestClient(env["app"], base_url="https://testserver")
    second = TestClient(env["app"], base_url="https://testserver")

    _login(first)
    _login(second)

    assert len(env["repo"].list_sessions("u-admin")) == 2
    assert first.cookies[SESSION_COOKIE] != second.cookies[SESSION_COOKIE]


# ---------------------------------------------------------------------------
# 令牌存储
# ---------------------------------------------------------------------------


def test_database_stores_a_hash_not_the_token(env):
    """库泄露时不能直接拿去当 cookie 用。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]

    rows = sqlite3.connect(env["db"]).execute("SELECT id FROM sessions").fetchall()

    assert [row[0] for row in rows] == [hashlib.sha256(token.encode()).hexdigest()]
    assert token not in [row[0] for row in rows]


# ---------------------------------------------------------------------------
# 读取当前身份
# ---------------------------------------------------------------------------


def test_me_requires_a_cookie(env):
    response = TestClient(env["app"], base_url="https://testserver").get("/auth/me")

    assert response.status_code == 401
    assert response.json()["detail"] == "未登录"


def test_me_returns_the_logged_in_consultant(env):
    _login(env["client"])

    body = env["client"].get("/auth/me").json()

    assert body["id"] == "u-admin"
    assert body["username"] == "admin"
    assert body["is_active"] is True


def test_forged_token_is_rejected(env):
    client = TestClient(env["app"], base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, "not-a-real-token")

    assert client.get("/auth/me").status_code == 401


def test_expired_session_is_rejected_and_cleaned_up(env):
    """过期与"无效"文案不同，且那一行会被顺手删掉。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]
    # 直接改库把过期时间挪到过去，模拟"放置了 8 小时"
    connection = sqlite3.connect(env["db"])
    connection.execute(
        "UPDATE sessions SET expires_at = ?", (_iso(-1),)
    )
    connection.commit()
    connection.close()

    client = TestClient(env["app"], base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, token)

    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.json()["detail"] == "登录已超时，请重新登录"
    assert env["repo"].get_session(
        hashlib.sha256(token.encode()).hexdigest()
    ) is None


def test_login_cleans_up_expired_sessions(env):
    """登录是天然的低频时机，顺手清理比引入定时器便宜。"""
    env["repo"].create_session(
        Session(
            id="stale",
            consultant_id="u-admin",
            created_at=_iso(-10),
            expires_at=_iso(-1),
        )
    )

    _login(env["client"])

    assert env["repo"].get_session("stale") is None


# ---------------------------------------------------------------------------
# 登出
# ---------------------------------------------------------------------------


def test_logout_invalidates_the_session(env):
    _login(env["client"])

    assert env["client"].post("/auth/logout", headers=CSRF).status_code == 204
    assert env["client"].get("/auth/me").status_code == 401


def test_logout_deletes_the_row_not_just_the_cookie(env):
    """只清 cookie 不够：服务端删行才是"立刻失效"的关键。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]

    env["client"].post("/auth/logout", headers=CSRF)

    assert env["repo"].list_sessions("u-admin") == []
    # 即使有人在别处复制了 token，也已经无效
    replay = TestClient(env["app"], base_url="https://testserver")
    replay.cookies.set(SESSION_COOKIE, token)
    assert replay.get("/auth/me").status_code == 401


def test_logout_without_cookie_is_idempotent(env):
    client = TestClient(env["app"], base_url="https://testserver")

    assert client.post("/auth/logout").status_code == 204
    assert client.post("/auth/logout").status_code == 204


def test_logout_clears_the_cookie_header(env):
    _login(env["client"])

    header = env["client"].post("/auth/logout", headers=CSRF).headers.get("set-cookie", "")

    assert SESSION_COOKIE in header
    assert (
        "max-age=0" in header.lower() or 'session=""' in header.lower()
    ), "登出响应应让浏览器把 cookie 删掉"
