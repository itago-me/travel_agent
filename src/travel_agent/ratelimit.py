"""登录限速（阶段 12 步骤 ②-5.4）。

## 为什么需要它

密码哈希把"单次猜测"变得很贵（几十毫秒），但**不限速的话，攻击者可以并发
猜**：1000 个并发请求打同一个账号，几十秒就能试几万次。限速把"每秒能猜多少
次"压下来，让 argon2 的慢真正变成攻击者的成本。

## 为什么存在内存里，而不是数据库

| | 内存 | 数据库 |
|---|---|---|
| 每次请求开销 | 查字典 | 一次 SQL |
| 重启后 | 清零 | 保留 |
| 多进程/多实例 | **各算各的（上限被放大）** | 全局统一 |

本项目**单 worker 部署**，内存版够用，而且不必为一个计数器再加一张表。
**已知限制写在这里**：如果将来跑 `--workers 4`，有效上限会变成 4 倍；那时应该
换成数据库或 Redis 实现，接口不变。

## 计数键为什么是 (用户名, IP) 而不是只看 IP

- 只看 IP：同一个办公室的多个顾问共用出口 IP，一个人被锁会连累别人；
- 只看用户名：攻击者可以换用户名刷，但**针对某个账号的暴力破解会被锁住**。

两个一起用，代价是攻击者可以从大量 IP 攻击单个账号（分布式暴力）。那种场景
只能靠"账号锁定"或"验证码"，超出本步范围——但对内部工具，单 IP 限速已经足够。
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

#: 连续失败多少次后锁定。
DEFAULT_MAX_ATTEMPTS = 5
#: 锁定时长（秒）。
DEFAULT_LOCKOUT_SECONDS = 300

#: 内存里最多保留多少条记录。超过后清理已过期的，仍超就丢最旧的——
#: 否则攻击者可以用海量随机用户名把内存撑爆。
MAX_TRACKED_KEYS = 10_000


def max_attempts() -> int:
    return _positive_int("TRAVEL_AGENT_LOGIN_MAX_ATTEMPTS", DEFAULT_MAX_ATTEMPTS)


def lockout_seconds() -> float:
    return _positive_float("TRAVEL_AGENT_LOGIN_LOCKOUT_SECONDS", DEFAULT_LOCKOUT_SECONDS)


def _positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _positive_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


@dataclass
class _Entry:
    failures: int = 0
    locked_until: float = 0.0
    seen_at: float = field(default_factory=time.monotonic)


class LoginRateLimiter:
    """Fixed-window counter with lockout, keyed by ``(username, ip)``.

    时间源可注入（``clock``），否则测试要么 sleep 要么改系统时间，两者都慢或脏。
    """

    def __init__(
        self,
        *,
        max_attempts: int | None = None,
        lockout: float | None = None,
        clock=time.monotonic,
    ) -> None:
        self._max_attempts = max_attempts
        self._lockout = lockout
        self._clock = clock
        self._entries: dict[tuple[str, str], _Entry] = {}

    # --- 配置（允许运行时由环境变量决定）-------------------------------------

    @property
    def attempts_allowed(self) -> int:
        return self._max_attempts if self._max_attempts is not None else max_attempts()

    @property
    def lockout_for(self) -> float:
        return self._lockout if self._lockout is not None else lockout_seconds()

    # --- 查询 ---------------------------------------------------------------

    def retry_after(self, username: str, ip: str) -> float:
        """Remaining lockout seconds, or 0 when the key is not locked."""
        entry = self._entries.get(self._key(username, ip))
        if entry is None:
            return 0.0
        remaining = entry.locked_until - self._clock()
        return remaining if remaining > 0 else 0.0

    # --- 变更 ---------------------------------------------------------------

    def record_failure(self, username: str, ip: str) -> float:
        """Count one failure; return remaining lockout (0 if not locked yet).

        达到阈值的那一次**立刻**锁定：如果等到下一次才锁，攻击者还能多试一次。
        """
        now = self._clock()
        key = self._key(username, ip)
        entry = self._entries.get(key) or _Entry(seen_at=now)
        entry.failures += 1
        entry.seen_at = now
        if entry.failures >= self.attempts_allowed:
            entry.locked_until = now + self.lockout_for
        self._entries[key] = entry
        self._evict_if_needed(now)
        remaining = entry.locked_until - now
        return remaining if remaining > 0 else 0.0

    def reset(self, username: str, ip: str) -> None:
        """Clear the counter after a successful login.

        不 reset 的后果：用户白天输错 4 次、晚上再错 1 次就被锁，而中间他成功
        登录过——那属于误伤。
        """
        self._entries.pop(self._key(username, ip), None)

    def clear(self) -> None:
        """测试用：清空所有计数（等价于重启进程）。"""
        self._entries.clear()

    # --- 内部 ---------------------------------------------------------------

    @staticmethod
    def _key(username: str, ip: str) -> tuple[str, str]:
        # 用户名统一小写：登录查询本身区分大小写，但限速不该被大小写绕过。
        return (username.strip().lower(), ip or "unknown")

    def _evict_if_needed(self, now: float) -> None:
        if len(self._entries) <= MAX_TRACKED_KEYS:
            return
        # 先清掉"早已解锁且很久没出现"的条目，再不行就按最后出现时间丢最旧的。
        expired = [
            key
            for key, entry in self._entries.items()
            if entry.locked_until < now and now - entry.seen_at > self.lockout_for * 2
        ]
        for key in expired:
            self._entries.pop(key, None)
        while len(self._entries) > MAX_TRACKED_KEYS:
            oldest = min(self._entries.items(), key=lambda item: item[1].seen_at)[0]
            self._entries.pop(oldest, None)


#: 进程级单例。放在模块层而不是 app 上，因为 ``create_app`` 在测试里会被多次
#: 调用，每个 app 一份限速器会让"重启进程就解锁"这个语义变得难以测试。
_login_limiter = LoginRateLimiter()


def login_limiter() -> LoginRateLimiter:
    return _login_limiter
