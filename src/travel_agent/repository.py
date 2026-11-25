import json
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from .domain import (
    AuditEvent,
    Consultation,
    CustomerPreference,
    Message,
    utc_now,
)


def _percentiles(values: list[int]) -> dict[str, int]:
    """Nearest-rank percentiles for a latency sample.

    Nearest-rank (rather than interpolation) is deliberate: the numbers are
    integer milliseconds and a reported p99 must be a latency the system
    actually produced, not a value between two observations.
    """
    if not values:
        return {"count": 0, "p50": 0, "p95": 0, "p99": 0, "max": 0}
    ordered = sorted(values)

    def at(fraction: float) -> int:
        index = max(0, min(len(ordered) - 1, int(round(fraction * len(ordered))) - 1))
        return ordered[index]

    return {
        "count": len(ordered),
        "p50": at(0.50),
        "p95": at(0.95),
        "p99": at(0.99),
        "max": ordered[-1],
    }


class SQLiteRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS consultations (
                    id TEXT PRIMARY KEY,
                    thread_id TEXT NOT NULL UNIQUE,
                    consultant_id TEXT NOT NULL,
                    customer_id TEXT NOT NULL DEFAULT '',
                    customer_name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    trip_requirements TEXT NOT NULL,
                    planning_constraints TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY,
                    consultation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (consultation_id) REFERENCES consultations(id)
                );
                CREATE TABLE IF NOT EXISTS audit_events (
                    id TEXT PRIMARY KEY,
                    consultation_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    details TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (consultation_id) REFERENCES consultations(id)
                );
                CREATE TABLE IF NOT EXISTS turn_spans (
                    id TEXT PRIMARY KEY,
                    consultation_id TEXT NOT NULL,
                    turn_id TEXT NOT NULL,
                    sequence INTEGER NOT NULL,
                    kind TEXT NOT NULL,
                    name TEXT NOT NULL,
                    duration_ms INTEGER NOT NULL,
                    details TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (consultation_id) REFERENCES consultations(id)
                );
                CREATE INDEX IF NOT EXISTS idx_turn_spans_turn
                    ON turn_spans(turn_id, sequence);
                CREATE TABLE IF NOT EXISTS itinerary_drafts (
                    id TEXT PRIMARY KEY,
                    consultation_id TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    selected_version_id TEXT,
                    selected_at TEXT,
                    FOREIGN KEY (consultation_id) REFERENCES consultations(id)
                );
                CREATE TABLE IF NOT EXISTS itinerary_versions (
                    id TEXT PRIMARY KEY,
                    draft_id TEXT NOT NULL,
                    version_number INTEGER NOT NULL,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (draft_id, version_number),
                    FOREIGN KEY (draft_id) REFERENCES itinerary_drafts(id)
                );
                CREATE TABLE IF NOT EXISTS provider_requests (
                    id TEXT PRIMARY KEY,
                    consultation_id TEXT NOT NULL,
                    version_id TEXT NOT NULL,
                    tool_name TEXT NOT NULL,
                    call_number INTEGER NOT NULL,
                    response_payload TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (consultation_id) REFERENCES consultations(id),
                    FOREIGN KEY (version_id) REFERENCES itinerary_versions(id)
                );
                CREATE TABLE IF NOT EXISTS customer_preferences (
                    customer_id TEXT NOT NULL,
                    preference_key TEXT NOT NULL,
                    preference_value TEXT NOT NULL,
                    source TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (customer_id, preference_key)
                );
                """
            )
            # 阶段 11 移除了审批与虚拟订单。旧库里可能还留着这两张表，
            # 这里一并清掉，避免"代码已删但 schema 还在"的困惑。
            connection.execute("DROP TABLE IF EXISTS approval_requests")
            connection.execute("DROP TABLE IF EXISTS mock_bookings")
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(consultations)")
            }
            if "planning_constraints" not in columns:
                connection.execute(
                    "ALTER TABLE consultations ADD COLUMN planning_constraints TEXT NOT NULL DEFAULT '{}'"
                )
            if "customer_id" not in columns:
                connection.execute(
                    "ALTER TABLE consultations ADD COLUMN customer_id TEXT NOT NULL DEFAULT ''"
                )
            draft_columns = {
                row[1]
                for row in connection.execute("PRAGMA table_info(itinerary_drafts)")
            }
            if "selected_version_id" not in draft_columns:
                connection.execute(
                    "ALTER TABLE itinerary_drafts ADD COLUMN selected_version_id TEXT"
                )
            if "selected_at" not in draft_columns:
                connection.execute(
                    "ALTER TABLE itinerary_drafts ADD COLUMN selected_at TEXT"
                )

    def create_consultation(self, consultation: Consultation) -> None:
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO consultations
                    (id, thread_id, consultant_id, customer_id, customer_name,
                     status, trip_requirements, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    consultation.id,
                    consultation.thread_id,
                    consultation.consultant_id,
                    consultation.customer_id,
                    consultation.customer_name,
                    consultation.status,
                    json.dumps(consultation.trip_requirements, ensure_ascii=False),
                    consultation.created_at,
                    consultation.updated_at,
                ),
            )
            for message in consultation.messages:
                self._insert_message(connection, consultation.id, message)

    def get_consultation(self, consultation_id: str) -> Consultation:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM consultations WHERE id = ?", (consultation_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Consultation not found: {consultation_id}")
            messages = connection.execute(
                "SELECT role, content FROM messages WHERE consultation_id = ? ORDER BY created_at, id",
                (consultation_id,),
            ).fetchall()
        return Consultation(
            id=row["id"],
            thread_id=row["thread_id"],
            consultant_id=row["consultant_id"],
            customer_name=row["customer_name"],
            status=row["status"],
            customer_id=row["customer_id"] or f"legacy:{row['customer_name']}",
            messages=[Message(item["role"], item["content"]) for item in messages],
            trip_requirements=json.loads(row["trip_requirements"]),
            planning_constraints=json.loads(row["planning_constraints"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def append_message(self, consultation_id: str, message: Message) -> None:
        now = utc_now()
        with self._connect() as connection:
            self._ensure_exists(connection, consultation_id)
            self._insert_message(connection, consultation_id, message, now)
            connection.execute(
                "UPDATE consultations SET updated_at = ? WHERE id = ?",
                (now, consultation_id),
            )

    def update_requirements(
        self, consultation_id: str, requirements: dict[str, Any]
    ) -> None:
        with self._connect() as connection:
            self._ensure_exists(connection, consultation_id)
            connection.execute(
                "UPDATE consultations SET trip_requirements = ?, updated_at = ? WHERE id = ?",
                (
                    json.dumps(requirements, ensure_ascii=False),
                    utc_now(),
                    consultation_id,
                ),
            )

    def update_consultation_status(self, consultation_id: str, status: str) -> None:
        status = status.strip()
        if not status:
            raise ValueError("status must not be empty")
        with self._connect() as connection:
            self._ensure_exists(connection, consultation_id)
            connection.execute(
                "UPDATE consultations SET status = ?, updated_at = ? WHERE id = ?",
                (status, utc_now(), consultation_id),
            )

    def add_turn_span(
        self,
        *,
        consultation_id: str,
        turn_id: str,
        kind: str,
        name: str,
        duration_ms: int,
        details: dict[str, Any] | None = None,
        sequence: int | None = None,
    ) -> None:
        """Record one timed step inside a turn.

        Spans are what answer "where did this turn spend its time" after the
        fact - the log line that said the same thing is gone once the process
        exits.

        ``sequence`` is supplied by the caller, not derived with
        ``MAX(sequence)+1``: parallel tool calls insert concurrently and every
        one of them would read the same max, producing duplicate sequence
        numbers (observed). The callback that sees the events assigns a
        single-threaded counter instead.
        """
        with self._connect() as connection:
            self._ensure_exists(connection, consultation_id)
            if sequence is None:
                sequence = connection.execute(
                    "SELECT COALESCE(MAX(sequence), 0) + 1 FROM turn_spans"
                    " WHERE turn_id = ?",
                    (turn_id,),
                ).fetchone()[0]
            connection.execute(
                """INSERT INTO turn_spans
                   (id, consultation_id, turn_id, sequence, kind, name,
                    duration_ms, details, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(uuid4()),
                    consultation_id,
                    turn_id,
                    int(sequence),
                    kind,
                    name,
                    int(duration_ms),
                    json.dumps(details or {}, ensure_ascii=False),
                    utc_now(),
                ),
            )

    def list_turn_spans(
        self, consultation_id: str, turn_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Spans of one consultation, optionally limited to a single turn."""
        query = "SELECT * FROM turn_spans WHERE consultation_id = ?"
        params: list[Any] = [consultation_id]
        if turn_id:
            query += " AND turn_id = ?"
            params.append(turn_id)
        # 按 sequence 而不是 created_at 排序：并行工具调用的插入时刻是交错的，
        # 用 created_at 会把同一批并发 span 打散（实测出现过 1,4,2,3 的顺序）。
        query += " ORDER BY turn_id, sequence"
        with self._connect() as connection:
            rows = connection.execute(query, tuple(params)).fetchall()
        return [
            {
                "turn_id": row["turn_id"],
                "sequence": int(row["sequence"]),
                "kind": row["kind"],
                "name": row["name"],
                "duration_ms": int(row["duration_ms"]),
                "details": json.loads(row["details"] or "{}"),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def add_audit_event(self, event: AuditEvent) -> None:
        with self._connect() as connection:
            self._ensure_exists(connection, event.consultation_id)
            self._insert_audit_event(connection, event)

    @staticmethod
    def _insert_audit_event(connection: sqlite3.Connection, event: AuditEvent) -> None:
        """Write an audit row on an existing connection.

        Used by write operations that must record the audit row atomically with
        the business write: if the transaction rolls back, the audit row must not
        survive either.
        """
        from .correlation import correlation_details

        # 事件自带字段优先：显式传入的 turn_id 不被关联上下文覆盖。
        details = {**correlation_details(), **event.details}
        connection.execute(
            "INSERT INTO audit_events (id, consultation_id, event_type, details, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                event.consultation_id,
                event.event_type,
                json.dumps(details, ensure_ascii=False),
                event.created_at,
            ),
        )

    def set_customer_preference(
        self,
        customer_id: str,
        preference_key: str,
        value: Any,
        *,
        source: str = "explicit",
    ) -> CustomerPreference:
        customer_id = customer_id.strip()
        preference_key = preference_key.strip()
        source = source.strip()
        if not customer_id:
            raise ValueError("customer_id must not be empty")
        if not preference_key:
            raise ValueError("preference_key must not be empty")
        if not source:
            raise ValueError("source must not be empty")
        encoded_value = json.dumps(value, ensure_ascii=False)
        now = utc_now()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO customer_preferences (
                    customer_id, preference_key, preference_value,
                    source, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(customer_id, preference_key) DO UPDATE SET
                    preference_value = excluded.preference_value,
                    source = excluded.source,
                    updated_at = excluded.updated_at
                """,
                (
                    customer_id,
                    preference_key,
                    encoded_value,
                    source,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                """
                SELECT * FROM customer_preferences
                WHERE customer_id = ? AND preference_key = ?
                """,
                (customer_id, preference_key),
            ).fetchone()
        return self._customer_preference_from_row(row)

    def get_customer_preference(
        self, customer_id: str, preference_key: str
    ) -> CustomerPreference | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT * FROM customer_preferences
                WHERE customer_id = ? AND preference_key = ?
                """,
                (customer_id, preference_key),
            ).fetchone()
        return self._customer_preference_from_row(row) if row is not None else None

    def list_customer_preferences(self, customer_id: str) -> list[CustomerPreference]:
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM customer_preferences
                WHERE customer_id = ? ORDER BY preference_key
                """,
                (customer_id,),
            ).fetchall()
        return [self._customer_preference_from_row(row) for row in rows]

    def delete_customer_preference(self, customer_id: str, preference_key: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                """
                DELETE FROM customer_preferences
                WHERE customer_id = ? AND preference_key = ?
                """,
                (customer_id, preference_key),
            )
        return cursor.rowcount > 0

    def count_tool_executions(self, consultation_id: str) -> int:
        """Tool calls attempted for this consultation, successful or not.

        Failures count too: otherwise a model that keeps hitting errors could
        retry forever without ever consuming budget.
        """
        with self._connect() as connection:
            row = connection.execute(
                """SELECT COUNT(*) FROM audit_events
                   WHERE consultation_id = ?
                     AND event_type IN ('TOOL_EXECUTED', 'TOOL_FAILED')""",
                (consultation_id,),
            ).fetchone()
        return int(row[0])

    def metrics_snapshot(self, *, since: str | None = None) -> dict[str, Any]:
        """Aggregate turn-level health numbers from the audit trail.

        阶段 8.4 第 2 步：日志能回答"这一轮发生了什么"，指标要回答"整体现在
        怎么样"。数据源就是审计表——它已经跟着业务事务一起写，不需要另开
        计数器表，也就不会出现"计数器和事实不一致"这种故障。

        ``since`` 是 ISO 时间戳下界（按 created_at 字符串比较，与写入格式
        一致）；省略则统计全部历史。
        """
        where = "WHERE created_at >= ?" if since else ""
        params: tuple[Any, ...] = (since,) if since else ()
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT event_type, details, created_at FROM audit_events
                    {where}""",
                params,
            ).fetchall()

        completed = 0
        stopped: dict[str, int] = {}
        durations: list[int] = []
        input_tokens = output_tokens = 0
        tool_calls = 0
        tool_events = 0

        for row in rows:
            details = json.loads(row["details"]) or {}
            event_type = row["event_type"]
            if event_type == "AGENT_CHAT_COMPLETED":
                completed += 1
                usage = details.get("usage") or {}
                if usage.get("reported"):
                    input_tokens += int(usage.get("input_tokens") or 0)
                    output_tokens += int(usage.get("output_tokens") or 0)
                tool_calls += len(details.get("tool_calls") or [])
            elif event_type.startswith("TURN_STOPPED_BY_"):
                reason = event_type.removeprefix("TURN_STOPPED_BY_").lower()
                stopped[reason] = stopped.get(reason, 0) + 1
            if event_type in ("TOOL_EXECUTED", "TOOL_FAILED"):
                tool_events += 1
            duration = details.get("duration_ms")
            if isinstance(duration, int) and duration >= 0:
                durations.append(duration)

        total_turns = completed + sum(stopped.values())
        return {
            "turns": {
                "total": total_turns,
                "completed": completed,
                "stopped": stopped,
                "failed": sum(stopped.values()),
                "error_rate": (
                    round(sum(stopped.values()) / total_turns, 4)
                    if total_turns
                    else 0.0
                ),
            },
            "latency_ms": _percentiles(durations),
            "tokens": {
                "input": input_tokens,
                "output": output_tokens,
                "total": input_tokens + output_tokens,
                "per_turn": (
                    round((input_tokens + output_tokens) / completed)
                    if completed
                    else 0
                ),
            },
            "tools": {
                "calls_total": tool_events,
                "per_turn": round(tool_calls / completed, 2) if completed else 0.0,
            },
            "since": since,
        }

    def consult_usage_totals(self, consultation_id: str) -> dict[str, Any]:
        """Aggregate token usage recorded by finished turns of one consultation.

        Usage is derived from the audit trail rather than a separate counter
        table: the audit row is written in the same transaction as the turn, so
        the two can never disagree, and no extra migration is needed.

        ``turns`` counts only turns that actually reported usage, so a caller
        can tell "no data" (``turns == 0``) from "cheap conversation".
        """
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT details FROM audit_events
                   WHERE consultation_id = ? AND event_type = 'AGENT_CHAT_COMPLETED'""",
                (consultation_id,),
            ).fetchall()
        input_tokens = output_tokens = turns = 0
        for row in rows:
            usage = (json.loads(row["details"]) or {}).get("usage") or {}
            if not usage.get("reported"):
                continue
            turns += 1
            input_tokens += int(usage.get("input_tokens") or 0)
            output_tokens += int(usage.get("output_tokens") or 0)
        return {
            "consultation_id": consultation_id,
            "turns": turns,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
        }

    def list_audit_events(self, consultation_id: str) -> list[AuditEvent]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM audit_events WHERE consultation_id = ? ORDER BY created_at, id",
                (consultation_id,),
            ).fetchall()
        return [
            AuditEvent(
                consultation_id=row["consultation_id"],
                event_type=row["event_type"],
                details=json.loads(row["details"]),
                created_at=row["created_at"],
            )
            for row in rows
        ]

    @staticmethod
    def _customer_preference_from_row(row: sqlite3.Row) -> CustomerPreference:
        return CustomerPreference(
            customer_id=row["customer_id"],
            preference_key=row["preference_key"],
            value=json.loads(row["preference_value"]),
            source=row["source"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def save_itinerary_version(
        self,
        consultation_id: str,
        payload: dict[str, Any],
        tool_history: list[str],
        observations: dict[str, dict[str, Any]],
    ) -> tuple[str, int]:
        now = utc_now()
        with self._connect() as connection:
            self._ensure_exists(connection, consultation_id)
            draft = connection.execute(
                "SELECT id FROM itinerary_drafts WHERE consultation_id = ?",
                (consultation_id,),
            ).fetchone()
            if draft is None:
                draft_id = str(uuid4())
                connection.execute(
                    "INSERT INTO itinerary_drafts (id, consultation_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
                    (draft_id, consultation_id, now, now),
                )
            else:
                draft_id = draft["id"]
                connection.execute(
                    "UPDATE itinerary_drafts SET updated_at = ? WHERE id = ?",
                    (now, draft_id),
                )
            row = connection.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS latest FROM itinerary_versions WHERE draft_id = ?",
                (draft_id,),
            ).fetchone()
            version_number = int(row["latest"]) + 1
            version_id = str(uuid4())
            connection.execute(
                "INSERT INTO itinerary_versions (id, draft_id, version_number, payload, created_at) VALUES (?, ?, ?, ?, ?)",
                (
                    version_id,
                    draft_id,
                    version_number,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                ),
            )
            for call_number, tool_name in enumerate(tool_history, start=1):
                connection.execute(
                    "INSERT INTO provider_requests (id, consultation_id, version_id, tool_name, call_number, response_payload, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        str(uuid4()),
                        consultation_id,
                        version_id,
                        tool_name,
                        call_number,
                        json.dumps(observations.get(tool_name, {}), ensure_ascii=False),
                        now,
                    ),
                )
        return version_id, version_number

    def list_itinerary_versions(self, consultation_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT v.id, v.version_number, v.payload, v.created_at
                   FROM itinerary_versions v JOIN itinerary_drafts d ON d.id = v.draft_id
                   WHERE d.consultation_id = ? ORDER BY v.version_number""",
                (consultation_id,),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "version_number": row["version_number"],
                "payload": json.loads(row["payload"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def get_itinerary_version(
        self, consultation_id: str, version_id: str
    ) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute(
                """SELECT v.id, v.version_number, v.payload, v.created_at
                   FROM itinerary_versions v JOIN itinerary_drafts d ON d.id = v.draft_id
                   WHERE d.consultation_id = ? AND v.id = ?""",
                (consultation_id, version_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"Itinerary version not found: {version_id}")
        return {
            "id": row["id"],
            "version_number": row["version_number"],
            "payload": json.loads(row["payload"]),
            "created_at": row["created_at"],
        }

    def select_itinerary_version(self, consultation_id: str, version_id: str) -> None:
        now = utc_now()
        with self._connect() as connection:
            draft = connection.execute(
                "SELECT id FROM itinerary_drafts WHERE consultation_id = ?",
                (consultation_id,),
            ).fetchone()
            if draft is None:
                raise KeyError(f"Itinerary draft not found: {consultation_id}")
            version = connection.execute(
                "SELECT 1 FROM itinerary_versions WHERE id = ? AND draft_id = ?",
                (version_id, draft["id"]),
            ).fetchone()
            if version is None:
                raise KeyError(f"Itinerary version not found: {version_id}")
            connection.execute(
                "UPDATE itinerary_drafts SET selected_version_id = ?, selected_at = ?, updated_at = ? WHERE id = ?",
                (version_id, now, now, draft["id"]),
            )

    def get_selected_itinerary(self, consultation_id: str) -> dict[str, Any] | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT selected_version_id, selected_at FROM itinerary_drafts WHERE consultation_id = ?",
                (consultation_id,),
            ).fetchone()
        if row is None or row["selected_version_id"] is None:
            return None
        selected = self.get_itinerary_version(
            consultation_id, row["selected_version_id"]
        )
        selected["selected_at"] = row["selected_at"]
        selected["version_id"] = selected.pop("id")
        return selected

    @staticmethod
    def _insert_message(
        connection: sqlite3.Connection,
        consultation_id: str,
        message: Message,
        created_at: str | None = None,
    ) -> None:
        connection.execute(
            "INSERT INTO messages (id, consultation_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (
                str(uuid4()),
                consultation_id,
                message.role,
                message.content,
                created_at or utc_now(),
            ),
        )

    @staticmethod
    def _ensure_exists(connection: sqlite3.Connection, consultation_id: str) -> None:
        row = connection.execute(
            "SELECT 1 FROM consultations WHERE id = ?", (consultation_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"Consultation not found: {consultation_id}")
