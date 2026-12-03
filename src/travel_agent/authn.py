"""登录会话的领域逻辑（阶段 12 步骤 ②-5.3）。

与 HTTP 解耦：这里不碰 Cookie、不抛 HTTPException、不知道 FastAPI 的存在。
``api.py`` 负责把结果映射成响应码与 Set-Cookie。这样做的好处是登录流程能直接
单测，不必启动服务。

## 一个刻意的设计：库里存 token 的哈希，不存 token 原文

```
浏览器 cookie 里:  <43 字符随机串>
sessions.id     :  sha256(<随机串>)      ← 单向
```

如果直接存原文，**数据库一旦被读（备份泄露、SQL 注入、误导出），攻击者拿这些
串当 cookie 用就能接管所有在线会话**。存哈希后，泄露的只是"无法反推的摘要"。

和密码的区别：token 本身已经是高熵随机值（不需要盐，也没有彩虹表可查），所以
只做一次 sha256 就够。

## 两种过期（绝对上限 + 闲置超时）

```
expires_at   = 绝对上限：登录后 N 小时，无论多活跃都作废
last_seen_at + 闲置窗口 = 闲置超时：N 分钟没动静就作废
```

只做绝对上限的问题：一个顾问早上登录、中午出去吃饭忘了锁屏，那个会话会一直
有效到晚上。闲置超时把"人走了但没登出"的窗口压短。两者都要——闲置超时防"忘
登出"，绝对上限防"一直用就一直有效"。

## 为什么"过期"要和"不存在"分开

两者都导致 401，但对用户的意义不同（"登录超时"vs"凭证无效"），而且过期时可以
顺手清理那一行。``resolve_session`` 因此返回带原因的状态，而不是单纯的
``Consultant | None``。
"""

from __future__ import annotations

import hashlib
import os
import secrets
from dataclasses import dataclass

from .domain import Consultant, Session, utc_now

#: Cookie 名字。前端不关心它（浏览器自动带），但调试与测试需要一致。
SESSION_COOKIE = "session"

#: 会话绝对上限（小时）。可用 ``TRAVEL_AGENT_SESSION_TTL_HOURS`` 覆盖。
DEFAULT_SESSION_TTL_HOURS = 8

#: 闲置超时（分钟）：超过这么久没有请求就作废，可用
#: ``TRAVEL_AGENT_SESSION_IDLE_MINUTES`` 覆盖。默认 60 分钟。
DEFAULT_SESSION_IDLE_MINUTES = 60


def session_ttl_hours() -> float:
    """Read the configured TTL, falling back to 8 hours on a bad value."""
    raw = os.getenv("TRAVEL_AGENT_SESSION_TTL_HOURS", "").strip()
    if not raw:
        return DEFAULT_SESSION_TTL_HOURS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_SESSION_TTL_HOURS
    return value if value > 0 else DEFAULT_SESSION_TTL_HOURS


def session_idle_minutes() -> float:
    """Read the configured idle timeout, falling back to 60 minutes."""
    raw = os.getenv("TRAVEL_AGENT_SESSION_IDLE_MINUTES", "").strip()
    if not raw:
        return DEFAULT_SESSION_IDLE_MINUTES
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_SESSION_IDLE_MINUTES
    return value if value > 0 else DEFAULT_SESSION_IDLE_MINUTES


def hash_token(token: str) -> str:
    """What we actually store as ``sessions.id``."""
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class SessionState:
    """认证结果。

    ``reason`` 取值：

    - ``None``：有效，``consultant`` 有值
    - ``"missing"``：请求没带凭证
    - ``"unknown"``：凭证查不到（伪造、已登出、已清理）
    - ``"expired"``：查到了但过期
    - ``"inactive"``：顾问存在但已停用（离职）

    分开的原因是响应文案不同："登录已超时"能引导用户重新登录，"凭证无效"则
    说明别的东西出了问题。
    """

    consultant: Consultant | None = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        return self.consultant is not None


def start_session(
    repository,
    consultant: Consultant,
    *,
    user_agent: str | None = None,
    now: str | None = None,
) -> str:
    """Create a session and return the **raw** token for the cookie.

    每次登录生成一个新的 token（不是每个用户一个）：同一顾问在手机和电脑各登
    一次就是两条会话，这样"查看登录设备"和"踢掉某一台"才有意义。

    顺手清理该顾问已过期的会话——登录是天然的低频时机，比引入定时器便宜。
    """
    issued = now or utc_now()
    token = secrets.token_urlsafe(32)

    repository.delete_expired_sessions(issued)
    repository.create_session(
        Session(
            id=hash_token(token),
            consultant_id=consultant.id,
            created_at=issued,
            expires_at=_expiry(issued),
            user_agent=user_agent,
        )
    )
    repository.touch_last_login(consultant.id, issued)
    return token


def resolve_session(
    repository, token: str | None, *, now: str | None = None
) -> SessionState:
    """Turn a cookie value into a consultant, or explain why not."""
    if not token:
        return SessionState(reason="missing")

    moment = now or utc_now()
    stored = repository.get_session(hash_token(token))
    if stored is None:
        return SessionState(reason="unknown")

    if stored.is_expired(moment):
        # 过期的行立刻删掉：它再也不可能有效，留着只会让表变脏。
        repository.delete_session(stored.id)
        return SessionState(reason="expired")

    if _idle_too_long(stored, moment):
        repository.delete_session(stored.id)
        return SessionState(reason="expired")

    try:
        consultant = repository.get_consultant(stored.consultant_id)
    except KeyError:
        # 会话指向一个已被删除的顾问——数据不一致，按无效处理并清掉这一行。
        repository.delete_session(stored.id)
        return SessionState(reason="unknown")

    if not consultant.is_active:
        return SessionState(reason="inactive")

    # 滑动过期：记录活跃时间，供"查看登录设备"和安全排查使用。
    repository.touch_session(stored.id, moment)
    return SessionState(consultant=consultant)


def end_session(repository, token: str | None) -> bool:
    """Delete one session. Idempotent: an unknown token is not an error."""
    if not token:
        return False
    return repository.delete_session(hash_token(token))


def _idle_too_long(session: Session, moment: str) -> bool:
    """Whether the session has been untouched for longer than the idle window.

    用 ``last_seen_at``（没有则退回 ``created_at``）：一个刚登录、还没发过第二个
    请求的会话，闲置时间应该从登录算起，而不是从"从没活跃过"算成永远不过期。
    """
    from datetime import datetime, timedelta

    reference = session.last_seen_at or session.created_at
    idle_deadline = datetime.fromisoformat(reference) + timedelta(
        minutes=session_idle_minutes()
    )
    return datetime.fromisoformat(moment) >= idle_deadline


def _expiry(issued: str) -> str:
    """``issued`` 是 ISO 字符串，加 TTL 后仍是同样格式（便于字符串比较）。"""
    from datetime import datetime, timedelta

    moment = datetime.fromisoformat(issued)
    return (moment + timedelta(hours=session_ttl_hours())).isoformat()
