"""drop approval_requests and mock_bookings

阶段 11 移除了人工审批与虚拟订单：虚拟订单没有对外副作用（不调用任何外部
API），而 HITL 审批需要一个真实的敏感动作才成立。详见 schedule.md 阶段 11。

`downgrade` 会重建两张表的结构——**但不会恢复数据**。真要回滚到有审批的
版本，数据得从备份恢复。这是有意的：迁移只负责结构可逆，不假装数据也能变
回来。
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 先删有外键引用的一方，再删被引用的（这里两者都不被引用，顺序无实质影响）
    op.execute("DROP TABLE approval_requests")
    op.execute("DROP TABLE mock_bookings")


def downgrade() -> None:
    op.execute(
        """CREATE TABLE approval_requests (
            id TEXT PRIMARY KEY,
            consultation_id TEXT NOT NULL,
            thread_id TEXT NOT NULL,
            interrupt_id TEXT,
            action_index INTEGER,
            tool_name TEXT NOT NULL,
            tool_arguments TEXT NOT NULL,
            risk_level TEXT NOT NULL,
            status TEXT NOT NULL
                CHECK (status IN ('PENDING','APPROVED','REJECTED','EXPIRED','CANCELLED')),
            requested_by TEXT NOT NULL,
            decision TEXT
                CHECK (decision IS NULL OR decision IN ('APPROVE','EDIT','REJECT')),
            decided_by TEXT,
            decision_reason TEXT,
            edited_arguments TEXT,
            created_at TEXT NOT NULL,
            decided_at TEXT,
            expires_at TEXT,
            FOREIGN KEY (consultation_id) REFERENCES consultations(id)
        )"""
    )
    op.execute(
        """CREATE UNIQUE INDEX approval_requests_interrupt_action
               ON approval_requests(interrupt_id, action_index)
               WHERE interrupt_id IS NOT NULL"""
    )
    op.execute(
        """CREATE TABLE mock_bookings (
            id TEXT PRIMARY KEY,
            consultation_id TEXT NOT NULL,
            itinerary_version_id TEXT NOT NULL,
            total_amount REAL NOT NULL,
            status TEXT NOT NULL
                CHECK (status IN ('CREATED','CANCELLED','FAILED')),
            idempotency_key TEXT NOT NULL UNIQUE,
            cancellation_idempotency_key TEXT UNIQUE,
            cancellation_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            cancelled_at TEXT,
            FOREIGN KEY (consultation_id) REFERENCES consultations(id),
            FOREIGN KEY (itinerary_version_id) REFERENCES itinerary_versions(id)
        )"""
    )
