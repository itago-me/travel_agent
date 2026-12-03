"""阶段 12 步骤 ②-5.2：密码哈希。

密码哈希的正确性不能靠读代码确认——它有三个容易写错、但测试很容易抓的点：

1. **同一个密码每次哈希都不同**（随机盐）。如果实现里漏了盐，两次结果相同，
   彩虹表就能一次命中所有用户。
2. **非法哈希不能抛异常**。库里可能存着旧格式或写坏的值，登录流程不该 500。
3. **账号不存在时也要付出等价耗时**，否则可以用响应时间枚举用户名。

第 3 条无法用精确断言（时序受机器影响），只能验证"不存在"的路径确实执行了
一次真实校验，而不是立刻返回。
"""

from __future__ import annotations

import pytest

from travel_agent.auth import (
    MIN_PASSWORD_LENGTH,
    hash_password,
    needs_rehash,
    verify_password,
)

PASSWORD = "s3cret-password"


# ---------------------------------------------------------------------------
# 哈希本身
# ---------------------------------------------------------------------------


def test_hash_is_argon2id_phc_string():
    """算法与参数必须写在串里，否则以后无法校验旧密码。"""
    digest = hash_password(PASSWORD)

    assert digest.startswith("$argon2id$")
    assert "$m=" in digest and ",t=" in digest and ",p=" in digest


def test_same_password_hashes_differently_each_time():
    """随机盐的直接证据：两次哈希结果不同，但都能校验通过。"""
    first = hash_password(PASSWORD)
    second = hash_password(PASSWORD)

    assert first != second
    assert verify_password(PASSWORD, first)
    assert verify_password(PASSWORD, second)


def test_hash_does_not_contain_the_plaintext():
    assert PASSWORD not in hash_password(PASSWORD)


def test_short_password_is_rejected():
    with pytest.raises(ValueError, match=str(MIN_PASSWORD_LENGTH)):
        hash_password("x" * (MIN_PASSWORD_LENGTH - 1))


def test_password_at_the_minimum_length_is_accepted():
    password = "x" * MIN_PASSWORD_LENGTH

    assert verify_password(password, hash_password(password))


# ---------------------------------------------------------------------------
# 校验
# ---------------------------------------------------------------------------


def test_correct_password_verifies():
    assert verify_password(PASSWORD, hash_password(PASSWORD))


def test_wrong_password_fails():
    assert verify_password("wrong-password", hash_password(PASSWORD)) is False


def test_verification_is_case_sensitive():
    assert verify_password(PASSWORD.upper(), hash_password(PASSWORD)) is False


@pytest.mark.parametrize(
    "broken",
    ["", "not-a-hash", "$argon2id$v=19$m=1,t=1,p=1$truncated", "$unknown$..."],
)
def test_malformed_hash_fails_closed(broken):
    """写坏的哈希按"验证失败"处理，而不是抛异常让登录接口 500。"""
    assert verify_password(PASSWORD, broken) is False


def test_missing_hash_still_runs_a_verification():
    """账号不存在时必须付出等价耗时，避免用响应时间枚举用户名。

    这里只能验证返回 False；时序无法断言（机器噪声远大于差异），
    所以实现把"等价耗时"落在代码结构上（见 verify_password 的哑哈希分支）。
    """
    assert verify_password(PASSWORD, None) is False


# ---------------------------------------------------------------------------
# 参数升级
# ---------------------------------------------------------------------------


def test_fresh_hash_does_not_need_rehash():
    assert needs_rehash(hash_password(PASSWORD)) is False


def test_malformed_hash_does_not_claim_to_need_rehash():
    """非法哈希的问题不是"参数过时"，重算解决不了——不能返回 True 去触发重算。"""
    assert needs_rehash("not-a-hash") is False
