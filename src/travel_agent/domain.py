from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Message:
    role: str
    content: str

    def as_dict(self) -> dict[str, str]:
        return {"role": self.role, "content": self.content}


@dataclass(frozen=True)
class AuditEvent:
    consultation_id: str
    event_type: str
    details: dict[str, Any]
    created_at: str = field(default_factory=utc_now)


@dataclass(frozen=True)
class CustomerPreference:
    customer_id: str
    preference_key: str
    value: Any
    source: str
    created_at: str
    updated_at: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "customer_id": self.customer_id,
            "preference_key": self.preference_key,
            "value": self.value,
            "source": self.source,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


@dataclass
class Consultation:
    id: str
    thread_id: str
    consultant_id: str
    customer_name: str
    status: str
    customer_id: str = ""
    #: 不可变的创建者。``consultant_id`` 是"当前负责人"（将来可转移），
    #: 这个字段保留"谁建的档"，用于业绩归属与历史追溯。空值时按创建者处理。
    created_by: str = ""
    messages: list[Message] = field(default_factory=list)
    trip_requirements: dict[str, Any] = field(default_factory=dict)
    planning_constraints: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)


@dataclass(frozen=True)
class Consultant:
    """使用这个系统的人——顾问或管理员。

    与 ``customer`` 的区别：顾问要登录、拥有会话；客户不登录，只是数据里的
    被服务对象（以 ``customer_id`` 聚合偏好）。

    ``is_active`` 在库里是 INTEGER（0/1），因为双轨 schema 要求 Postgres 与
    SQLite 的 DDL 尽量一致；在代码里用 ``bool`` 更好读，转换发生在仓储层。
    """

    id: str
    username: str
    password_hash: str
    display_name: str
    role: str
    is_active: bool = True
    created_at: str = field(default_factory=utc_now)
    last_login_at: str | None = None

    @property
    def is_admin(self) -> bool:
        return self.role == "ADMIN"


@dataclass(frozen=True)
class Session:
    """一次登录。存在库里所以可撤销——删一行立刻生效。"""

    id: str
    consultant_id: str
    created_at: str
    expires_at: str
    last_seen_at: str | None = None
    user_agent: str | None = None

    def is_expired(self, now: str) -> bool:
        """ISO 字符串可直接比较大小，与库里的时间格式一致。"""
        return self.expires_at <= now
