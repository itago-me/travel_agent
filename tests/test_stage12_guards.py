"""阶段 12 步骤 ②-5.4：三个防护。

三件事各自防的是不同的攻击，测试也要分开看：

1. **登录限速**：密码哈希让"每一次猜测"很贵，但不限速就能并发猜。限速把每秒
   可猜次数压下来。测试用**可注入时钟**驱动，不 sleep。
2. **CSRF**：浏览器会自动带 cookie，所以跨站请求也带着凭证。要求一个自定义头
   ——普通表单无法设置，跨站 fetch 会触发 CORS 预检。
3. **会话过期**：绝对上限（8 小时）+ 闲置超时（60 分钟）。前者防"一直用就一直
   有效"，后者防"人走了但没登出"。
"""

from __future__ import annotations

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
from travel_agent.domain import Consultant
from travel_agent.ratelimit import LoginRateLimiter, login_limiter

PASSWORD = "admin-pass-1"


def _iso(offset_minutes: float = 0) -> str:
    return (
        datetime.now(timezone.utc) + timedelta(minutes=offset_minutes)
    ).isoformat()


# ---------------------------------------------------------------------------
# 限速器（纯逻辑，用假时钟）
# ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_limiter_locks_only_after_the_configured_number_of_failures():
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=3, lockout=60, clock=clock)

    assert limiter.record_failure("alice", "1.1.1.1") == 0
    assert limiter.record_failure("alice", "1.1.1.1") == 0
    # 达到阈值的那一次立刻锁定——等到下一次才锁，攻击者还能多试一次
    assert limiter.record_failure("alice", "1.1.1.1") > 0
    assert limiter.retry_after("alice", "1.1.1.1") > 0


def test_limiter_counts_are_per_key():
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=2, lockout=60, clock=clock)

    limiter.record_failure("alice", "1.1.1.1")
    limiter.record_failure("alice", "1.1.1.1")

    assert limiter.retry_after("alice", "1.1.1.1") > 0
    assert limiter.retry_after("bob", "1.1.1.1") == 0
    assert limiter.retry_after("alice", "2.2.2.2") == 0


def test_limiter_username_comparison_ignores_case():
    """登录查询本身区分大小写，但限速不能被大小写绕过。"""
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=2, lockout=60, clock=clock)

    limiter.record_failure("Alice", "1.1.1.1")
    limiter.record_failure("alice", "1.1.1.1")

    assert limiter.retry_after("ALICE", "1.1.1.1") > 0


def test_limiter_lock_expires():
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=1, lockout=60, clock=clock)

    limiter.record_failure("alice", "1.1.1.1")
    clock.advance(61)

    assert limiter.retry_after("alice", "1.1.1.1") == 0


def test_successful_login_clears_the_counter():
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=3, lockout=60, clock=clock)
    limiter.record_failure("alice", "1.1.1.1")
    limiter.record_failure("alice", "1.1.1.1")

    limiter.reset("alice", "1.1.1.1")

    # 重置后重新计数：白天错 4 次、晚上再错 1 次不该被误锁
    assert limiter.record_failure("alice", "1.1.1.1") == 0


# ---------------------------------------------------------------------------
# 限速（HTTP 层）
# ---------------------------------------------------------------------------


@pytest.fixture
def env(tmp_path, monkeypatch):
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    monkeypatch.setenv("TRAVEL_AGENT_LOGIN_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("TRAVEL_AGENT_LOGIN_LOCKOUT_SECONDS", "30")
    monkeypatch.setenv("TRAVEL_AGENT_API_TOKEN", "shared-token")
    login_limiter().clear()

    database = Path(tempfile.mkdtemp()) / "guard.db"
    app = create_app(database, api_token="shared-token")
    create_consultation_service(database).repository.create_consultant(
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
        "db": database,
        "client": TestClient(app, base_url="https://testserver"),
    }


def _login(client, password=PASSWORD, username="admin", headers=None):
    return client.post(
        "/auth/login",
        json={"username": username, "password": password},
        headers=headers,
    )


def test_login_is_locked_after_the_configured_failures(env):
    client = env["client"]
    assert _login(client, "wrong").status_code == 401
    assert _login(client, "wrong").status_code == 401
    response = _login(client, "wrong")

    assert response.status_code == 429
    assert response.headers["retry-after"].isdigit()


def test_locked_account_rejects_even_the_correct_password(env):
    """锁定的意义就是"这段窗口内不许再试"，与密码对不对无关。"""
    client = env["client"]
    for _ in range(3):
        _login(client, "wrong")

    assert _login(client, PASSWORD).status_code == 429


def test_successful_login_resets_the_failure_count(env):
    client = env["client"]
    _login(client, "wrong")
    _login(client, "wrong")
    assert _login(client, PASSWORD).status_code == 200

    # 计数已清零：还能再错两次而不被锁。
    # 注意这两次请求**带着上一轮成功的 cookie**，所以必须带 CSRF 头——
    # 见 test_login_with_an_existing_cookie_also_needs_the_csrf_header。
    headers = {CSRF_HEADER: "XMLHttpRequest"}
    assert _login(client, "wrong", headers=headers).status_code == 401
    assert _login(client, "wrong", headers=headers).status_code == 401


def test_login_with_an_existing_cookie_also_needs_the_csrf_header(env):
    """登录本身就是状态变更（会建会话），所以带 cookie 时同样要 CSRF 头。

    这条守的是"登录 CSRF"：攻击者诱导受害者登录成**攻击者的账号**，之后受害者
    的所有操作都落在攻击者账号里。

    代价是"已登录状态下再登录"需要带那个头——前端统一用 fetch 带
    ``X-Requested-With`` 即可，不影响任何正常流程。
    """
    client = env["client"]
    _login(client)

    assert _login(client, PASSWORD).status_code == 403
    assert (
        _login(client, PASSWORD, headers={CSRF_HEADER: "XMLHttpRequest"}).status_code
        == 200
    )


def test_rate_limit_is_per_username_not_global(env):
    """一个人被锁不该连累别人。"""
    client = env["client"]
    for _ in range(3):
        _login(client, "wrong", username="admin")

    assert _login(client, "wrong", username="someone-else").status_code == 401


# ---------------------------------------------------------------------------
# CSRF
# ---------------------------------------------------------------------------


def test_cookie_request_without_csrf_header_is_rejected(env):
    client = env["client"]
    _login(client)

    response = client.post(
        "/consultations",
        json={"consultant_id": "c", "customer_name": "张三", "message": "去杭州"},
    )

    assert response.status_code == 403
    assert CSRF_HEADER in response.json()["detail"]


def test_cookie_request_with_csrf_header_passes_the_guard(env):
    """加上头之后 CSRF 这一层就放行（随后因业务端点仍要 Bearer 而 401）。"""
    client = env["client"]
    _login(client)

    response = client.post(
        "/consultations",
        json={"consultant_id": "c", "customer_name": "张三", "message": "去杭州"},
        headers={CSRF_HEADER: "XMLHttpRequest"},
    )

    assert response.status_code != 403


def test_service_token_cannot_reach_business_endpoints(env):
    """CSRF 只保护"带 cookie 的请求"，而共享 token 根本进不了业务端点。

    阶段 12 之前这条测的是"Bearer 请求免 CSRF"；现在语义变了：业务端点只认
    cookie 会话，共享 token 仅解锁 ``/metrics``。所以这里断言它被挡在门外——
    这比"免 CSRF"更重要：一把能读全部客户资料的钥匙不该存在。
    """
    client = TestClient(env["app"], base_url="https://testserver")

    response = client.post(
        "/consultations",
        json={"consultant_id": "c", "customer_name": "李四", "message": "去杭州"},
        headers={"Authorization": "Bearer shared-token"},
    )

    assert response.status_code == 401


def test_safe_methods_are_not_affected(env):
    client = env["client"]
    _login(client)

    assert client.get("/auth/me").status_code == 200


# ---------------------------------------------------------------------------
# 会话过期
# ---------------------------------------------------------------------------


def _shift(env, column: str, value: str) -> None:
    connection = sqlite3.connect(env["db"])
    connection.execute(f"UPDATE sessions SET {column} = ?", (value,))
    connection.commit()
    connection.close()


def _client_with_token(env, token: str) -> TestClient:
    client = TestClient(env["app"], base_url="https://testserver")
    client.cookies.set(SESSION_COOKIE, token)
    return client


def test_session_past_its_absolute_expiry_is_rejected(env):
    token = _login(env["client"]).cookies[SESSION_COOKIE]
    _shift(env, "expires_at", _iso(-1))

    response = _client_with_token(env, token).get("/auth/me")

    assert response.status_code == 401
    assert response.json()["detail"] == "登录已超时，请重新登录"


def test_idle_session_is_rejected_before_the_absolute_expiry(env):
    """闲置 60 分钟即作废——即使绝对上限（8 小时）还没到。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]
    _shift(env, "last_seen_at", _iso(-120))

    response = _client_with_token(env, token).get("/auth/me")

    assert response.status_code == 401
    assert response.json()["detail"] == "登录已超时，请重新登录"


def test_recently_used_session_stays_valid(env):
    """刚用过几分钟的会话不能因为闲置检查而失效。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]
    _shift(env, "last_seen_at", _iso(-5))

    assert _client_with_token(env, token).get("/auth/me").status_code == 200


def test_activity_refreshes_last_seen(env):
    """每个有效请求都会更新 last_seen_at，滑动窗口才有意义。"""
    token = _login(env["client"]).cookies[SESSION_COOKIE]
    _shift(env, "last_seen_at", _iso(-30))
    client = _client_with_token(env, token)

    assert client.get("/auth/me").status_code == 200

    seen = sqlite3.connect(env["db"]).execute(
        "SELECT last_seen_at FROM sessions"
    ).fetchone()[0]
    assert seen > _iso(-30)


def test_startup_removes_expired_sessions(tmp_path, monkeypatch):
    """长时间无人登录时，启动兜底清理一次。"""
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = Path(tempfile.mkdtemp()) / "startup.db"
    repository = create_consultation_service(database).repository
    repository.create_consultant(
        Consultant(
            id="u1",
            username="admin",
            password_hash=hash_password(PASSWORD),
            display_name="管理员",
            role="ADMIN",
        )
    )
    from travel_agent.domain import Session

    repository.create_session(
        Session(
            id="stale",
            consultant_id="u1",
            created_at=_iso(-600),
            expires_at=_iso(-1),
        )
    )

    create_app(database, api_token="tok")   # 构造 app 触发启动清理

    assert repository.get_session("stale") is None
