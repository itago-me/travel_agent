"""阶段 6.4 / 12：HTTP 入口的认证边界。

未认证的端点能花掉真实的模型预算（``/chat`` 会调用上游 LLM），所以"认证有没有
挡住请求"必须由测试证明，不能靠读代码。

**阶段 12 起语义变了**：

```text
业务端点              只认 cookie 会话（每个顾问只看自己的数据）
/metrics              机器用 TRAVEL_AGENT_API_TOKEN，人用管理员会话
/auth/*               登录入口本身，不需要先登录
```

共享 token 之所以不再能进业务端点，是因为它能读全部客户资料——一旦保留，多顾问
隔离就有个说不清的后门。
"""

import pytest
from fastapi.testclient import TestClient

from conftest import TEST_ADMIN_PASSWORD, TEST_ADMIN_USERNAME, login, seed_account
from travel_agent.api import create_app

TOKEN = "test-secret-token"
JSON_BODY = {"customer_name": "张三", "message": "去杭州"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    """带一个管理员账号的应用；不登录。"""
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = tmp_path / "auth.db"
    seed_account(database)
    return create_app(database, api_token=TOKEN)


@pytest.fixture
def secured(app):
    """未登录的客户端（https：Secure cookie 才会被发送）。"""
    return TestClient(app, base_url="https://testserver")


@pytest.fixture
def logged_in(secured):
    login(secured)
    return secured


# ---------------------------------------------------------------------------
# 业务端点：只认 cookie
# ---------------------------------------------------------------------------


def test_business_endpoint_rejects_missing_session(secured):
    assert secured.post("/consultations", json=JSON_BODY).status_code == 401
    assert secured.get("/customers/c1/preferences").status_code == 401


def test_business_endpoint_rejects_the_service_token(secured):
    """共享 token 不能读客户数据——那是隔离的后门。"""
    response = secured.post(
        "/consultations", json=JSON_BODY, headers={"Authorization": f"Bearer {TOKEN}"}
    )

    assert response.status_code == 401


def test_session_grants_access(logged_in):
    response = logged_in.post("/consultations", json=JSON_BODY)

    assert response.status_code == 200
    assert response.json()["consultation_id"]


def test_every_business_route_is_guarded(secured):
    """逐条验证：新增端点忘了挂认证依赖，这个测试会失败。"""
    schema = secured.get("/openapi.json").json()["paths"]
    open_paths = {"/health", "/openapi.json", "/docs", "/redoc"}

    for path, methods in schema.items():
        if path in open_paths:
            continue
        # /auth/* 是认证入口本身，不能要求"先登录才能登录"：
        #   · /auth/login  必须开放，否则没人能登进来
        #   · /auth/logout 幂等，没带 cookie 也返回 204（服务端早已无会话可删）
        #   · /auth/me     自带 cookie 依赖，未登录时就是 401
        if path.startswith("/auth/"):
            continue
        for method in methods:
            response = secured.request(method.upper(), path.replace("{", "").replace("}", ""))
            assert response.status_code in (401, 422), (
                f"{method.upper()} {path} 未受保护，返回 {response.status_code}"
            )


# ---------------------------------------------------------------------------
# /metrics：机器 token 或管理员会话
# ---------------------------------------------------------------------------


def test_service_token_reaches_metrics(secured):
    """机器探活需要一个凭证；/metrics 只含聚合数字，不含客户信息。"""
    assert secured.get("/metrics").status_code == 401
    assert (
        secured.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"}).status_code
        == 200
    )


def test_metrics_token_from_environment_is_honoured(tmp_path, monkeypatch):
    monkeypatch.setenv("TRAVEL_AGENT_API_TOKEN", "from-env")
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    client = TestClient(create_app(tmp_path / "env.db"), base_url="https://testserver")

    assert client.get("/metrics").status_code == 401
    assert (
        client.get("/metrics", headers={"Authorization": "Bearer from-env"}).status_code
        == 200
    )


def test_metrics_rejects_a_bare_token(secured):
    """``HTTPBearer`` 会拆 scheme 与令牌，所以裸 token 不算通过。"""
    assert secured.get("/metrics", headers={"Authorization": TOKEN}).status_code == 401
    assert (
        secured.get("/metrics", headers={"Authorization": "Bearer wrong"}).status_code
        == 401
    )
    assert (
        secured.get("/metrics", headers={"Authorization": "Basic abc"}).status_code
        == 401
    )


def test_admin_session_also_reaches_metrics(logged_in):
    assert logged_in.get("/metrics").status_code == 200


def test_consultant_gets_403_on_metrics(app, tmp_path):
    """普通顾问不该看到全公司的业务量。"""
    seed_account(
        tmp_path / "auth.db",
        username="employee",
        password="employee-pass",
        role="CONSULTANT",
    )
    client = TestClient(app, base_url="https://testserver")
    login(client, username="employee", password="employee-pass")

    assert client.get("/metrics").status_code == 403


def test_metrics_is_declared_with_the_bearer_scheme(app):
    """``/metrics`` 的机器凭证要能被 Swagger 识别（securityScheme，不是普通参数）。"""
    operation = app.openapi()["paths"]["/metrics"]["get"]

    assert operation["security"] == [{"HTTPBearer": []}]


# ---------------------------------------------------------------------------
# 未配置 token 时的形态
# ---------------------------------------------------------------------------


def test_business_endpoints_still_require_login_without_a_token(tmp_path, monkeypatch):
    """没有配置共享 token，不等于"接口开放"——业务端点仍然要登录。

    这是阶段 12 与之前最大的语义差别：以前"未配置 token"= 开发模式全开放；
    现在唯一的入口是登录。
    """
    for provider in ("HOTEL", "TRANSPORT", "ATTRACTION"):
        monkeypatch.setenv(f"TRAVEL_AGENT_{provider}_PROVIDER", "sqlite")
    database = tmp_path / "open.db"
    seed_account(database)
    client = TestClient(create_app(database), base_url="https://testserver")

    assert client.post("/consultations", json=JSON_BODY).status_code == 401

    login(client)
    assert client.post("/consultations", json=JSON_BODY).status_code == 200
    assert client.get("/health").json()["auth"] == "none"
