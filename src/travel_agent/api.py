"""常驻服务 HTTP 入口（阶段 6.4）。

目标形态（schedule 6.4）：一个进程、一个 event loop、一个复用的
ConsultationService，对外提供完整业务闭环的 HTTP 接口。CLI 与 HTTP
共用同一 service 层，不各自实现业务逻辑。

端点与 CLI 子命令一一对应（见 schedule 6.4 第 2 节），便于两边对照。

启动：
    PYTHONPATH=src:.deps python -m travel_agent.api --database data/travel_agent.db
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
from pathlib import Path
from typing import Any

from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from .application import create_consultation_service
from .auth import verify_password
from .authn import (
    SESSION_COOKIE,
    end_session,
    resolve_session,
    start_session,
)
from .domain import Consultant, Consultation, utc_now
from .ratelimit import login_limiter


class ChatRequest(BaseModel):
    message: str
    model_name: str | None = None
    api_key: str | None = None
    base_url: str | None = None
    env_file: str | None = None


class LoginRequest(BaseModel):
    """登录凭证。密码走请求体（HTTPS 下安全），绝不放进 URL。"""

    username: str
    password: str


class ConsultantView(BaseModel):
    """对外的顾问信息——**不含** password_hash。"""

    id: str
    username: str
    display_name: str
    role: str
    is_active: bool


class UpdateConsultationRequest(BaseModel):
    """部分更新。只改传了的字段——没传的保持原值。"""

    status: str | None = None
    trip_requirements: dict[str, Any] | None = None


class StartRequest(BaseModel):
    #: 只有管理员能指定负责人（代建）。普通顾问传了也会被忽略——归属由服务端
    #: 根据登录身份决定，不能信任客户端。
    consultant_id: str | None = None
    customer_name: str
    message: str
    customer_id: str | None = None


#: CSRF 防护要求的自定义头。
#:
#: 为什么这一条就够：浏览器里跨站发起请求时，普通表单**无法**设置自定义头，
#: 而带自定义头的跨站 fetch 会先触发 CORS 预检（我们的服务不批准外部来源），
#: 所以攻击者的页面发不出"带头"的请求。这就是 OWASP 说的 "custom request
#: header" 方案，不需要服务端存 token。
CSRF_HEADER = "x-requested-with"

#: 不改变状态的方法，不需要 CSRF 检查。
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def _resolve_web_dir() -> str | None:
    """Locate the built frontend, or ``None`` when it has not been built.

    默认找工作目录下的 ``web/dist``，可用 ``TRAVEL_AGENT_WEB_DIR`` 覆盖。
    目录不存在时**不挂载**而不是报错：后端要能在前端还没构建时正常启动，
    否则开发和 CI 都会被一个纯展示层的缺失挡住。
    """
    import os
    from pathlib import Path

    configured = os.getenv("TRAVEL_AGENT_WEB_DIR", "").strip()
    candidate = Path(configured) if configured else Path("web/dist")
    return str(candidate) if candidate.is_dir() else None


# API 自己的路径前缀。这些路径下没匹配到的请求属于"API 用错了"，必须保持
# 404 JSON，不能回退成 index.html——否则调用方拿到一个 200 的 HTML 页面，
# 错误被掩盖。
_API_PREFIXES = ("auth", "consultations", "customers", "metrics", "health", "docs", "redoc", "openapi.json")


def _is_spa_route(path: str, method: str = "GET") -> bool:
    """Whether a missing static path is a client-side route to hand to index.html.

    三个条件缺一不可：

    - **只回退 GET/HEAD**。浏览器导航只会用这两个方法；把 ``POST /未知路径``
      也回退成 200 的 HTML，会让"接口路径写错"看起来像成功，调用方和测试都
      会被骗过去。
    - **不属于 API 前缀**。``/consultations/nope`` 必须保持 404 JSON，否则
      前端拿到一个 200 的页面，错误被掩盖。
    - **最后一段没有扩展名**。``/assets/app-xxx.js`` 缺失时仍然是 404，否则
      浏览器会把 HTML 当脚本执行，报一个莫名其妙的语法错误。
    """
    if method not in ("GET", "HEAD"):
        return False
    segments = [segment for segment in path.split("/") if segment]
    if not segments:
        return True
    if segments[0] in _API_PREFIXES:
        return False
    return "." not in segments[-1]


class _SpaStaticFiles(StaticFiles):
    """StaticFiles with a history-API fallback to ``index.html``.

    ``StaticFiles(html=True)`` 只会为目录补 index.html，不会为未知路径回退，
    单页应用刷新子路由就会 404。
    """

    async def get_response(self, path: str, scope):  # type: ignore[override]
        # 静态文件是只读的：非 GET/HEAD 一律 404，而不是交给 super 去报 405。
        # 405 会暗示"这个路径存在但方法不对"，而调用方（多半是写错的接口路径）
        # 需要的是"没有这个接口"。
        if scope.get("method", "GET") not in ("GET", "HEAD"):
            raise StarletteHTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as error:
            if error.status_code != 404 or not _is_spa_route(path):
                raise
            return await super().get_response("index.html", scope)


def _cookie_secure() -> bool:
    """Whether to mark the session cookie ``Secure``.

    默认开启：不加密的通道上传输会话凭证等于公开。本机开发时浏览器把
    ``http://localhost`` 视为安全上下文，``Secure`` cookie 仍然可用；
    只有在用明文 HTTP + 非 localhost 的异形环境时才需要关掉。
    """
    raw = os.getenv("TRAVEL_AGENT_COOKIE_SECURE", "").strip().lower()
    if raw in {"0", "false", "no"}:
        return False
    return True


def _client_ip(request: Request) -> str:
    """Best-effort client IP for rate limiting.

    优先取 ``X-Forwarded-For`` 的第一段——部署在反向代理后面时，``request.
    client.host`` 永远是代理的地址，按 IP 限速会变成"所有用户共用一个桶"。

    注意：这个头可以被客户端伪造。所以它只用来**分组计数**，不能当作可信身份
    （真正的身份靠 cookie）。伪造它的后果是自己换个桶，而我们还有按用户名的
    计数兜着。
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _auth_failure_detail(reason: str | None) -> str:
    """Map an internal reason to a message the user can act on."""
    if reason == "missing":
        return "未登录"
    if reason == "expired":
        return "登录已超时，请重新登录"
    if reason == "inactive":
        return "账号已停用"
    return "凭证无效"


def _resolve_api_token(explicit: str | None = None) -> str | None:
    """Token from the argument or the environment; ``None`` means auth off.

    Auth is opt-in so local development stays frictionless, but an unset token
    is loud at startup - see :func:`main`. Anything reachable from a network
    must set ``TRAVEL_AGENT_API_TOKEN``.
    """
    token = explicit if explicit is not None else os.getenv("TRAVEL_AGENT_API_TOKEN")
    return token or None


def create_app(database_path: str | Path, api_token: str | None = None) -> FastAPI:
    """Build the FastAPI app around one shared service instance.

    Business endpoints accept **only cookie sessions** (阶段 12 步骤 ③): every
    record is scoped to the logged-in consultant, and admins see everything.

    ``api_token`` no longer guards business data. It is kept for ``/metrics``
    only - machine probes need a credential, and metrics are aggregates with no
    customer information. Leaving it unset disables that machine path.
    """
    service = create_consultation_service(database_path)
    # 启动时清一次过期会话：长时间运行的服务靠"登录时顺手清"也能收敛，但如果
    # 某一周没人登录，过期的行会一直留着。启动时兜底一次，成本是一条 DELETE。
    service.repository.delete_expired_sessions(utc_now())
    token = _resolve_api_token(api_token)
    app = FastAPI(title="travel-agent", version="6.4")

    # 用 HTTPBearer 而不是 ``Header(default=None)``。后者会把 token 声明成一个
    # 可空的普通 header 参数（OpenAPI 里是 ``anyOf: [string, null]``），Swagger
    # UI 渲染得出输入框却发不出值——填了 token 依然是 401，且 curl 预览里根本
    # 没有 Authorization 头。
    #
    # ``auto_error=False``：缺头/格式错时返回 None 交给我们处理，这样错误响应
    # 的文案与 ``WWW-Authenticate`` 头保持不变（默认的 auto_error=True 会抛
    # FastAPI 自己的 "Not authenticated"）。
    bearer = HTTPBearer(auto_error=False)

    def _current_consultant(session: str | None = Cookie(default=None)):
        """Resolve the cookie into a consultant, or 401 with a reason."""
        state = resolve_session(service.repository, session)
        if state.ok:
            return state.consultant
        raise HTTPException(
            status_code=401,
            detail=_auth_failure_detail(state.reason),
            headers={"WWW-Authenticate": "Cookie"},
        )

    # 只要求"已登录"的端点（不需要归属判断的那些，例如客户偏好——按决定跨顾问共享）。
    auth = [Depends(_current_consultant)]

    @app.exception_handler(KeyError)
    async def _not_found_handler(_request, exc: KeyError) -> JSONResponse:
        """Translate repository KeyErrors into 404.

        领域层用 ``KeyError`` 表示"这个 id 不存在"（见 repository.py）。
        不翻译的话 FastAPI 会返回 500，调用方会以为服务崩了，而实际上
        只是一个查无此物——状态码的语义在这里必须正确。
        """
        detail = exc.args[0] if exc.args else "not found"
        return JSONResponse(status_code=404, content={"detail": str(detail)})

    def _require_owned(consultation_id: str, actor: Consultant) -> Consultation:
        """Fetch a consultation the actor may see, or raise 404.

        **别人的会话也返回 404，不是 403。** 403 等于确认"这个 id 存在"，可以被
        用来枚举真实会话；404 让"不存在"和"不是你的"无法区分。

        归属判断放在这里（入口），而不是给十几个仓储方法各加 owner 参数：入口
        之后的调用都在同一个会话内，不会越权。代价是"新增端点必须过这一关"，
        由 ``test_stage12_ownership`` 里的路由枚举测试守着。
        """
        consultation = _find_consultation(service, consultation_id)
        if consultation is None:
            raise HTTPException(status_code=404, detail="consultation not found")
        if not actor.is_admin and consultation.consultant_id != actor.id:
            raise HTTPException(status_code=404, detail="consultation not found")
        return consultation

    # --- 认证（阶段 12 步骤 ②）与授权（步骤 ③）------------------------------
    #
    # 业务端点现在只认 cookie 会话：共享的 ``TRAVEL_AGENT_API_TOKEN`` 不再能
    # 访问客户数据，仅保留给 ``/metrics``（聚合数字，不含客户信息）供监控探活。

    def _metrics_access(
        credential: HTTPAuthorizationCredentials | None = Depends(bearer),
        session: str | None = Cookie(default=None),
    ) -> None:
        """``/metrics`` 的准入：机器探活用 service token，人用管理员会话。

        为什么允许 service token 进来：这里的数字是聚合量（轮次、延迟、token
        消耗、工具调用数），不含客户姓名或行程，给监控系统看是安全的。

        而**业务端点不接受 service token** —— 那把钥匙能读全部客户资料，
        一旦成为"隐形管理员"，多顾问隔离就有了一个说不清的后门。
        """
        if token is not None and credential is not None:
            # 常量时间比较：普通 != 会按字节短路，泄露 token 前缀。
            if secrets.compare_digest(credential.credentials, token):
                return
        consultant = _current_consultant(session)
        if not consultant.is_admin:
            raise HTTPException(403, "仅管理员可查看全局指标")

    def _set_session_cookie(response: Response, token: str) -> None:
        response.set_cookie(
            key=SESSION_COOKIE,
            value=token,
            httponly=True,          # JS 读不到 → 抗 XSS 窃取
            samesite="lax",         # 跨站 POST 不带 → 挡住大部分 CSRF
            secure=_cookie_secure(),  # 仅 HTTPS 传输
            path="/",
        )

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        """Require a custom header on state-changing cookie-authenticated requests.

        只对**带会话 cookie 的**不安全请求生效。理由是 CSRF 的前提就是"浏览器
        自动带上了凭证"——Bearer token 不会被自动带上，因此那类请求没有 CSRF
        风险，也就不该为此改变既有调用方式。
        """
        if (
            request.method not in _SAFE_METHODS
            and SESSION_COOKIE in request.cookies
            and CSRF_HEADER not in request.headers
        ):
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "缺少 CSRF 头：状态变更请求必须带 "
                    f"{CSRF_HEADER}（跨站请求无法伪造该头）"
                },
            )
        return await call_next(request)

    @app.post("/auth/login")
    def login(request: LoginRequest, response: Response, http_request: Request):
        """用户名 + 密码 → 建会话 → Set-Cookie。

        用户不存在与密码错误返回**同一句文案**：否则攻击者能用响应文案（甚至
        响应时间）枚举出哪些用户名真实存在。
        """
        limiter = login_limiter()
        client_ip = _client_ip(http_request)
        locked = limiter.retry_after(request.username, client_ip)
        if locked > 0:
            # 429 而不是 401：这是"暂时不许试"，不是"凭证错"。
            # Retry-After 让守规矩的客户端知道该等多久。
            raise HTTPException(
                status_code=429,
                detail=f"尝试过于频繁，请 {int(locked) + 1} 秒后再试",
                headers={"Retry-After": str(int(locked) + 1)},
            )

        consultant = service.repository.get_consultant_by_username(request.username)
        # consultant 为 None 时 verify_password 仍会跑一次等价耗时的校验，
        # 避免"用户不存在"比"密码错"快太多而暴露账号是否存在。
        password_ok = verify_password(
            request.password,
            consultant.password_hash if consultant is not None else None,
        )
        if consultant is None or not password_ok:
            # 失败计数按 (用户名, IP)：只按 IP 会连累同办公室的人，
            # 只按用户名则挡不住换 IP 的攻击者，两者一起才合理。
            remaining = limiter.record_failure(request.username, client_ip)
            detail = "用户名或密码错误"
            if remaining > 0:
                detail = f"尝试过于频繁，请 {int(remaining) + 1} 秒后再试"
            raise HTTPException(
                status_code=401 if remaining <= 0 else 429,
                detail=detail,
                headers=(
                    {"Retry-After": str(int(remaining) + 1)}
                    if remaining > 0
                    else None
                ),
            )
        if not consultant.is_active:
            # 停用的账号即使密码正确也不放行——这是"离职当天切断访问"的落点。
            raise HTTPException(401, "账号已停用")

        # 成功即清计数：否则"白天错 4 次、晚上再错 1 次"就会误锁。
        limiter.reset(request.username, client_ip)
        token = start_session(
            service.repository,
            consultant,
            user_agent=http_request.headers.get("user-agent"),
        )
        _set_session_cookie(response, token)
        return ConsultantView(
            id=consultant.id,
            username=consultant.username,
            display_name=consultant.display_name,
            role=consultant.role,
            is_active=consultant.is_active,
        )

    @app.post("/auth/logout", status_code=204)
    def logout(response: Response, session: str | None = Cookie(default=None)):
        """删掉服务端会话并清掉浏览器里的 cookie。

        没带 cookie 也返回 204——登出应当幂等，重复调用不该报错。

        **服务端删除**才是关键：即使浏览器里的 cookie 因故没被清掉，那一行
        session 已经不存在，旧 token 立刻失效。清 cookie 只是顺手收拾干净。
        """
        end_session(service.repository, session)
        response.delete_cookie(SESSION_COOKIE, path="/")

    @app.get("/auth/me")
    def me(consultant=Depends(_current_consultant)) -> ConsultantView:
        """前端启动时确认"我是谁"，并据此决定是否显示管理员入口。"""
        return ConsultantView(
            id=consultant.id,
            username=consultant.username,
            display_name=consultant.display_name,
            role=consultant.role,
            is_active=consultant.is_active,
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        """Unauthenticated liveness probe.

        Deliberately outside the auth dependency: a load balancer must be able
        to check liveness without holding a secret, and this endpoint exposes
        no business data.
        """
        return {"status": "ok", "auth": "bearer" if token else "none"}

    @app.get("/metrics", dependencies=[Depends(_metrics_access)])
    def metrics(window_minutes: int | None = None) -> dict[str, Any]:
        """Turn health for the whole service.

        Behind auth on purpose: the numbers reveal usage volume and token spend,
        which is business data even though no consultation id appears here.
        ``?window_minutes=60`` narrows the sample to the last hour.
        """
        return service.metrics(window_minutes=window_minutes)

    @app.get("/consultations")
    def list_consultations(
        actor: Consultant = Depends(_current_consultant),
        status: str | None = None,
        q: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        """工作台列表：只能看到自己的（管理员看全部）。

        ``limit`` 上限收到 100：前端一页通常 20 条，放开无上限会让一次请求
        拖回几千行摘要，而列表页并不需要。
        """
        if limit < 1 or limit > 100:
            raise HTTPException(422, "limit 必须在 1..100 之间")
        owner = None if actor.is_admin else actor.id
        return service.list_consultations(
            owner,
            limit=limit,
            offset=offset,
            status=status or None,
            query=(q or "").strip() or None,
        )

    @app.post("/consultations")
    def start_consultation(
        request: StartRequest, actor: Consultant = Depends(_current_consultant)
    ) -> dict[str, Any]:
        """建会话。归属由服务端决定，不信任请求体。

        普通顾问只能建在自己名下——否则前端一个 bug 就能把客户挂到别人名下，
        而"客户挂错人"在业务上等于客户丢了（本人列表里找不到）。
        管理员可以指定 ``consultant_id`` 代建。
        """
        owner = request.consultant_id if actor.is_admin else None
        consultation = service.create_consultation(
            owner or actor.id,
            request.customer_name,
            request.message,
            customer_id=request.customer_id,
        )
        return {
            "consultation_id": consultation.id,
            "thread_id": consultation.thread_id,
            "status": consultation.status,
            "trip_requirements": consultation.trip_requirements,
        }

    @app.get("/consultations/{consultation_id}")
    def get_consultation(
        consultation_id: str, actor: Consultant = Depends(_current_consultant)
    ) -> dict[str, Any]:
        consultation = _require_owned(consultation_id, actor)
        # Consultation 是可变聚合根，没有 as_dict（与 CLI status 命令输出保持一致）
        return {
            "consultation_id": consultation.id,
            "thread_id": consultation.thread_id,
            "customer_id": consultation.customer_id,
            "customer_name": consultation.customer_name,
            "status": consultation.status,
            "trip_requirements": consultation.trip_requirements,
            "planning_constraints": consultation.planning_constraints,
            "messages": [message.as_dict() for message in consultation.messages],
            "created_at": consultation.created_at,
            "updated_at": consultation.updated_at,
        }

    @app.post("/consultations/{consultation_id}/chat")
    def chat(
        consultation_id: str,
        request: ChatRequest,
        actor: Consultant = Depends(_current_consultant),
    ) -> dict[str, Any]:
        _require_owned(consultation_id, actor)
        return service.chat_consultation(
            consultation_id,
            request.message,
            model_name=request.model_name,
            api_key=request.api_key,
            base_url=request.base_url,
            env_file=request.env_file,
        )

    @app.get("/consultations/{consultation_id}/itineraries")
    def itineraries(
        consultation_id: str, actor: Consultant = Depends(_current_consultant)
    ) -> list[dict[str, Any]]:
        _require_owned(consultation_id, actor)
        versions = service.repository.list_itinerary_versions(consultation_id)
        # 标出哪一版是客户已确认的：前端要据此高亮，否则它得再发一个请求。
        selected = service.selected_itinerary(consultation_id)
        selected_id = selected["version_id"] if selected else None
        for version in versions:
            version["selected"] = version["id"] == selected_id
        return versions

    @app.patch("/consultations/{consultation_id}")
    def update_consultation(
        consultation_id: str,
        request: UpdateConsultationRequest,
        actor: Consultant = Depends(_current_consultant),
    ) -> dict[str, Any]:
        """部分更新会话：状态、需求。

        这是**新的写入口**，所以归属校验必须在这里——漏了就是"顾问能关掉别人
        的单"。校验顺序是先归属（404）后参数（400），避免用参数错误去探测
        别人的会话是否存在。
        """
        _require_owned(consultation_id, actor)
        if request.status is None and request.trip_requirements is None:
            raise HTTPException(400, "没有要更新的字段")
        if request.status is not None:
            try:
                service.update_consultation_status(consultation_id, request.status)
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
        if request.trip_requirements is not None:
            service.update_requirements(consultation_id, request.trip_requirements)
        consultation = service.get_consultation(consultation_id)
        return {
            "consultation_id": consultation.id,
            "status": consultation.status,
            "trip_requirements": consultation.trip_requirements,
            "updated_at": consultation.updated_at,
        }

    @app.post("/consultations/{consultation_id}/itineraries/{version_id}/select")
    def select_itinerary(
        consultation_id: str,
        version_id: str,
        actor: Consultant = Depends(_current_consultant),
    ) -> dict[str, Any]:
        # 改动 ② 的落点：这一步会改业务状态，必须先确认会话属于当前顾问。
        _require_owned(consultation_id, actor)
        return service.select_itinerary(consultation_id, version_id)

    @app.post("/consultations/{consultation_id}/chat/stream")
    def chat_stream(
        consultation_id: str,
        request: ChatRequest,
        actor: Consultant = Depends(_current_consultant),
    ) -> StreamingResponse:
        """Server-sent events for one agent turn.

        The blocking sync generator from the service layer is drained into SSE
        frames. ``X-Accel-Buffering: no`` stops reverse proxies from buffering
        the stream into uselessness - without it the client sees everything at
        once and streaming buys nothing.
        """
        _require_owned(consultation_id, actor)

        def frames():
            try:
                for event in service.chat_consultation_stream(
                    consultation_id,
                    request.message,
                    model_name=request.model_name,
                    api_key=request.api_key,
                    base_url=request.base_url,
                    env_file=request.env_file,
                ):
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except Exception as error:  # noqa: BLE001 - 必须让客户端知道为什么断了
                payload = {"type": "error", "message": str(error)}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            frames(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.get("/consultations/{consultation_id}/usage")
    def usage(
        consultation_id: str, actor: Consultant = Depends(_current_consultant)
    ) -> dict[str, Any]:
        """Token spend per consultation - the bill-shaped view of a conversation."""
        _require_owned(consultation_id, actor)
        return service.consultation_usage(consultation_id)

    @app.get("/customers/{customer_id}/preferences", dependencies=auth)
    def preferences(customer_id: str) -> list[dict[str, Any]]:
        return [
            preference.as_dict()
            for preference in service.list_customer_preferences(customer_id)
        ]

    @app.put("/customers/{customer_id}/preferences/{key}", dependencies=auth)
    def set_preference(customer_id: str, key: str, body: dict[str, Any]) -> dict[str, Any]:
        service.set_customer_preference(
            customer_id, key, body.get("value"), source=body.get("source", "api")
        )
        return {"ok": True}

    @app.delete("/customers/{customer_id}/preferences/{key}", dependencies=auth)
    def delete_preference(customer_id: str, key: str) -> dict[str, Any]:
        removed = service.delete_customer_preference(customer_id, key)
        if not removed:
            raise HTTPException(status_code=404, detail="preference not found")
        return {"ok": True}

    # --- 前端静态文件（阶段 12 步骤 ④）---------------------------------------
    #
    # 必须挂在所有 API 路由**之后**：``mount("/")`` 会接管剩下的所有路径，
    # 先挂的话 /consultations 之类会被当成静态文件去找，全部 404。
    #
    # 为什么由同一个 FastAPI 提供前端，而不是另起一个服务：**同源**。
    # cookie 只对同源请求自动携带，跨源要处理 CORS + credentials，而且
    # CSRF 防护（要求自定义头）在同源下才天然成立。
    web_dir = _resolve_web_dir()
    if web_dir is not None:
        app.mount("/", _SpaStaticFiles(directory=web_dir, html=True), name="web")

    return app


def _default_database() -> str:
    """Database the module-level app binds to.

    Read from the environment so the standard uvicorn invocation works without
    an argument: ``uvicorn travel_agent.api:app``. The CLI entry point
    (``python -m travel_agent.api``) still takes ``--database`` explicitly.
    """
    import os

    return os.getenv("TRAVEL_AGENT_DATABASE", "data/travel_agent.db")


# ASGI 入口。uvicorn 约定通过 "module:attribute" 定位应用，工厂函数
# create_app() 不是可调用对象，因此必须暴露一个模块级的 app。
app = create_app(_default_database(), _resolve_api_token())


def _find_consultation(service, consultation_id: str):

    try:
        return service.get_consultation(consultation_id)
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(prog="travel-agent-api")
    parser.add_argument("--database", default="data/travel_agent.db")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8077)
    parser.add_argument(
        "--api-token",
        default=None,
        help="bearer token; defaults to $TRAVEL_AGENT_API_TOKEN, else auth is off",
    )
    args = parser.parse_args()

    try:
        import uvicorn
    except ImportError:
        print(
            "uvicorn is required for the persistent service.\n"
            "install it with: pip install uvicorn"
        )
        return 2


    token = _resolve_api_token(args.api_token)
    app = create_app(args.database, token)
    print(f"travel-agent persistent service on http://{args.host}:{args.port}")
    if token:
        print("auth: cookie session required on every business endpoint")
        print("      TRAVEL_AGENT_API_TOKEN only unlocks /metrics")
    else:
        print(
            "auth: DISABLED - every endpoint is open. Set TRAVEL_AGENT_API_TOKEN "
            "before exposing this service beyond localhost."
        )
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
