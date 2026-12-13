from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator

SLOT_GRID = [f"{hour:02d}:{minute:02d}" for hour in range(9, 17) for minute in (0, 30)]


class SlotTaken(Exception):
    """Raised when another booking already holds the requested slot."""


class Store:
    """Appointment store.

    SQLite is the local and test backend. PostgreSQL is the deployment backend
    (see docker-compose.yml); pass a ``postgresql://`` DSN and install psycopg.
    Both rely on the same partial unique index for double-booking protection.
    """

    def __init__(self, dsn: str = ":memory:"):
        self.dsn = dsn
        self.is_postgres = dsn.startswith(("postgres://", "postgresql://"))
        self._memory: sqlite3.Connection | None = None
        self._lock = threading.RLock()
        if not self.is_postgres and dsn == ":memory:":
            self._memory = sqlite3.connect(":memory:", check_same_thread=False)
            self._memory.row_factory = sqlite3.Row
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        if self.is_postgres:
            import psycopg  # type: ignore[import-not-found]

            conn = psycopg.connect(self.dsn)
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()
            return

        if self._memory is not None:
            with self._lock:
                yield self._memory
                self._memory.commit()
            return

        conn = sqlite3.connect(self.dsn, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.is_postgres else sql

    def _rows(self, cursor: Any) -> list[dict[str, Any]]:
        if self.is_postgres:
            columns = [column.name for column in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        return [dict(row) for row in cursor.fetchall()]

    def _init_schema(self) -> None:
        appointment_id = "BIGSERIAL PRIMARY KEY" if self.is_postgres else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute(
                self._sql(
                    f"""CREATE TABLE IF NOT EXISTS appointments (
                        id {appointment_id},
                        patient_name TEXT NOT NULL,
                        date TEXT NOT NULL,
                        time TEXT NOT NULL,
                        doctor TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'booked',
                        idempotency_key TEXT UNIQUE,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )"""
                )
            )
            cursor.execute(
                self._sql(
                    """CREATE UNIQUE INDEX IF NOT EXISTS ux_active_slot
                       ON appointments(doctor, date, time) WHERE status = 'booked'"""
                )
            )
            cursor.execute(
                self._sql(
                    f"""CREATE TABLE IF NOT EXISTS events (
                        id {appointment_id},
                        appointment_id INTEGER,
                        session_id TEXT,
                        event_type TEXT NOT NULL,
                        detail TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )"""
                )
            )

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _event(self, conn: Any, appointment_id: int | None, event_type: str, detail: str, session_id: str | None = None) -> None:
        conn.execute(
            self._sql(
                "INSERT INTO events (appointment_id, session_id, event_type, detail, created_at) VALUES (?, ?, ?, ?, ?)"
            ),
            (appointment_id, session_id, event_type, detail, self._now()),
        )

    def find_slots(self, date: str, doctor: str = "dr-sharma") -> list[dict[str, Any]]:
        with self._connect() as conn:
            cursor = conn.execute(
                self._sql("SELECT time FROM appointments WHERE doctor = ? AND date = ? AND status = 'booked'"),
                (doctor, date),
            )
            taken = {row["time"] if not self.is_postgres else row[0] for row in cursor.fetchall()}
        return [
            {"date": date, "time": slot, "doctor": doctor, "available": slot not in taken}
            for slot in SLOT_GRID
        ]

    def book(
        self,
        patient_name: str,
        date: str,
        time: str,
        doctor: str = "dr-sharma",
        idempotency_key: str | None = None,
        session_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key:
            existing = self.get_by_idempotency_key(idempotency_key)
            if existing is not None:
                return existing, False
        now = self._now()
        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    self._sql(
                        """INSERT INTO appointments
                           (patient_name, date, time, doctor, status, idempotency_key, created_at, updated_at)
                           VALUES (?, ?, ?, ?, 'booked', ?, ?, ?) RETURNING id"""
                    ),
                    (patient_name, date, time, doctor, idempotency_key, now, now),
                )
                row = cursor.fetchone()
                appointment_id = int(row[0])
                self._event(conn, appointment_id, "booked", f"{date} {time} {doctor}", session_id)
            except Exception as exc:  # sqlite3.IntegrityError or psycopg UniqueViolation
                if idempotency_key:
                    existing = self.get_by_idempotency_key(idempotency_key)
                    if existing is not None:
                        return existing, False
                if _is_unique_violation(exc):
                    raise SlotTaken(f"{date} {time} with {doctor} is already booked") from exc
                raise
        appointment = self.get(appointment_id)
        assert appointment is not None
        return appointment, True

    def reschedule(
        self,
        appointment_id: int,
        date: str,
        time: str,
        idempotency_key: str | None = None,
        session_id: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        if idempotency_key:
            existing = self.get_by_idempotency_key(idempotency_key)
            if existing is not None:
                return existing, False
        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    self._sql(
                        """UPDATE appointments
                           SET date = ?, time = ?, idempotency_key = ?, updated_at = ?
                           WHERE id = ? AND status = 'booked'"""
                    ),
                    (date, time, idempotency_key, self._now(), appointment_id),
                )
                if cursor.rowcount == 0:
                    raise KeyError(f"appointment {appointment_id} not found or not active")
                self._event(conn, appointment_id, "rescheduled", f"{date} {time}", session_id)
            except Exception as exc:
                if _is_unique_violation(exc):
                    raise SlotTaken(f"{date} {time} is already booked") from exc
                raise
        appointment = self.get(appointment_id)
        assert appointment is not None
        return appointment, True

    def cancel(self, appointment_id: int, session_id: str | None = None) -> tuple[dict[str, Any], bool]:
        changed = False
        with self._connect() as conn:
            cursor = conn.execute(
                self._sql("UPDATE appointments SET status = 'cancelled', updated_at = ? WHERE id = ? AND status = 'booked'"),
                (self._now(), appointment_id),
            )
            changed = bool(cursor.rowcount)
            if changed:
                self._event(conn, appointment_id, "cancelled", "cancelled", session_id)
        appointment = self.get(appointment_id)
        if appointment is None:
            raise KeyError(f"appointment {appointment_id} not found")
        return appointment, changed

    def get(self, appointment_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            cursor = conn.execute(self._sql("SELECT * FROM appointments WHERE id = ?"), (appointment_id,))
            rows = self._rows(cursor)
        return rows[0] if rows else None

    def get_by_idempotency_key(self, key: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            cursor = conn.execute(self._sql("SELECT * FROM appointments WHERE idempotency_key = ?"), (key,))
            rows = self._rows(cursor)
        return rows[0] if rows else None

    def find_appointments(
        self,
        patient_name: str | None = None,
        date: str | None = None,
        time: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        for column, value in (("patient_name", patient_name), ("date", date), ("time", time), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = ?")
                params.append(value)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            cursor = conn.execute(self._sql(f"SELECT * FROM appointments{where} ORDER BY id"), tuple(params))
            return self._rows(cursor)

    def list_events(self, appointment_id: int | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if appointment_id is None:
                cursor = conn.execute("SELECT * FROM events ORDER BY id")
            else:
                cursor = conn.execute(self._sql("SELECT * FROM events WHERE appointment_id = ? ORDER BY id"), (appointment_id,))
            return self._rows(cursor)

    def close(self) -> None:
        if self._memory is not None:
            self._memory.close()
            self._memory = None


def _is_unique_violation(exc: Exception) -> bool:
    if isinstance(exc, sqlite3.IntegrityError):
        return "UNIQUE" in str(exc).upper()
    return exc.__class__.__name__ in {"UniqueViolation", "IntegrityError"}
