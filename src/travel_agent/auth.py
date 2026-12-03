"""密码哈希（阶段 12 步骤 ②-5.2）。

## 为什么用 argon2 而不是 md5/sha256

密码哈希的目标不是"快"，而是**让暴力破解足够贵**。普通哈希（sha256）每秒能算
几十亿次，GPU 集群几小时就能穷举常见密码；argon2 故意设计成**占用大量内存且
慢**（默认约 64 MiB、几十毫秒一次），把攻击成本抬高几个数量级。

`argon2id` 是当前推荐变体（2015 年密码哈希竞赛胜出），兼顾抗 GPU 与抗侧信道。

## 三个容易做错的地方

1. **比对不能是相等比较**。哈希值里带着随机盐，同一个密码每次算出来都不同，
   所以必须用库提供的 `verify`（它在内部按存储的参数重算，并做常量时间比较）。
2. **非法哈希不能抛异常**。数据库里可能存着旧格式或被写坏的值，登录流程不该
   因此 500——统一按"验证失败"处理。
3. **用户名不存在时也要付出等价耗时**。否则攻击者可以用响应时间区分"用户
   存在但密码错"和"用户不存在"，从而枚举账号。见 ``verify_password`` 的
   ``password_hash=None`` 分支。
"""

from __future__ import annotations

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

#: 采用库的默认参数（argon2id / m=64MiB / t=3 / p=4）。不自己调参是有意的：
#: 这些值是安全社区给出的平衡点，随手调低会让破解成本骤降。
_hasher = PasswordHasher()

#: 最短密码长度。8 是下限而非目标——真正的强度靠长度，但拒绝过短的密码能挡住
#: "123456" 这类一眼可猜的值。上限不设：argon2 的耗时与密码长度几乎无关。
MIN_PASSWORD_LENGTH = 8

#: 用户不存在时拿来做"等价耗时"的哑哈希。它的明文是随机且不会被用到的，
#: 存在的唯一目的就是让 verify 走完与真实校验相同的计算量。
_DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalization")


def hash_password(password: str) -> str:
    """把一个明文密码算成可入库的哈希串。

    返回 PHC 字符串，形如 ``$argon2id$v=19$m=65536,t=3,p=4$<盐>$<摘要>``——
    **算法与参数都写在串里**，所以以后调整参数时旧密码仍可校验（见
    ``needs_rehash``）。
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码至少需要 {MIN_PASSWORD_LENGTH} 个字符")
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """校验密码是否匹配哈希。

    ``password_hash`` 为 ``None`` 表示"账号不存在"。此时仍然执行一次等价耗时
    的校验再返回 False——**这是刻意的**：如果账号不存在就立刻返回，攻击者能
    通过响应时间枚举出哪些用户名真实存在。

    任何异常（哈希被写坏、算法未知）都归为"验证失败"，而不是向上抛。
    """
    candidate = password_hash if password_hash is not None else _DUMMY_HASH
    try:
        return _hasher.verify(candidate, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """当前哈希是否用了过时的参数（需要在校验成功后重算一次）。

    登录流程里可以这样用：验证通过后如果 ``needs_rehash`` 为真，就用新参数
    重新哈希并写回——用户无感知地完成参数升级。

    非法哈希同样返回 False：它的问题不是"参数过时"，重算也解决不了。
    """
    try:
        return _hasher.check_needs_rehash(password_hash)
    except (InvalidHashError, VerificationError):
        return False
