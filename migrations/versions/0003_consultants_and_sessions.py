"""add consultants, sessions and consultations.created_by

阶段 12 步骤 ①（数据模型）。三件事：

1. ``consultants``：顾问从字符串变成实体——可以停用（``is_active``）、有角色
   （``CONSULTANT`` / ``ADMIN``）、可登录（``username`` + ``password_hash``）。
   离职时停用而不是删除，因为他名下还有会话与审计记录。
2. ``sessions``：登录状态。随机不透明 token，存在库里所以**可撤销**——
   JWT 签发后无法作废，而删一行 session 立刻生效。
3. ``consultations.created_by``：不可变的创建者。``consultant_id`` 从此当作
   "当前负责人"（将来可转移），``created_by`` 保留"谁建的档"，两者回答的是
   不同时态的问题。

时间列沿用既有约定，统一为 ISO 字符串（``TEXT``），不引入 TIMESTAMPTZ，避免
和 SQLite 侧出现两套时间语义。``is_active`` 同理用 INTEGER 而不是 BOOLEAN，
让两条 DDL 几乎可以照抄。
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """CREATE TABLE consultants (
            id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            display_name TEXT NOT NULL,
            role TEXT NOT NULL
                CHECK (role IN ('CONSULTANT','ADMIN')),
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            last_login_at TEXT
        )"""
    )
    op.execute(
        """CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            consultant_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            last_seen_at TEXT,
            user_agent TEXT,
            FOREIGN KEY (consultant_id) REFERENCES consultants(id)
        )"""
    )
    op.execute("CREATE INDEX idx_sessions_consultant ON sessions(consultant_id)")
    op.execute("CREATE INDEX idx_sessions_expires ON sessions(expires_at)")

    # 已有行按当前负责人回填——这是唯一可用的猜测，总比留空更有信息量。
    op.execute(
        "ALTER TABLE consultations ADD COLUMN created_by TEXT NOT NULL DEFAULT ''"
    )
    op.execute("UPDATE consultations SET created_by = consultant_id WHERE created_by = ''")


def downgrade() -> None:
    op.execute("ALTER TABLE consultations DROP COLUMN created_by")
    op.execute("DROP TABLE sessions")
    op.execute("DROP TABLE consultants")
