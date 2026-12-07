"""Database persistence layer supporting Neon Lakebase Postgres/PostGIS and local SQLite fallback."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.config import BASE_DIR, settings


def _normalize_pg_url(url: str) -> str:
    """Convert postgresql:// to postgresql+psycopg:// for SQLAlchemy psycopg3 driver."""
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    return url


class SpatialStore:
    """Unified parameterized store using pooled DATABASE_URL for queries and unpooled for DDL."""

    def __init__(self) -> None:
        self._pg_engine: Engine | None = None
        self._pg_error: str | None = None
        self._sqlite_path = Path(BASE_DIR) / "data" / "geoai_local.sqlite"
        self._sqlite_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_sqlite()
        if settings.postgis_configured:
            self._init_postgres()

    def _init_sqlite(self) -> None:
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analysis_jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    progress_pct INTEGER NOT NULL,
                    current_stage TEXT NOT NULL,
                    stages_json TEXT NOT NULL,
                    question TEXT NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saved_locations (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    geometry_json TEXT NOT NULL,
                    radius_m REAL NOT NULL,
                    selection_mode TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS analysis_cache (
                    cache_key TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS conversation_sessions (
                    conversation_id TEXT PRIMARY KEY,
                    latest_job_id TEXT,
                    latest_selection_json TEXT,
                    latest_result_json TEXT,
                    messages_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _init_postgres(self) -> None:
        """Per neon-postgres skill: run DDL/migrations on direct (unpooled) URL, queries on pooled URL."""
        try:
            direct_url = settings.database_url_unpooled.strip() or settings.database_url.strip()
            migration_engine = create_engine(_normalize_pg_url(direct_url), pool_pre_ping=True, connect_args={"connect_timeout": 15})
            sql_file = Path(__file__).with_name("init_postgis.sql")
            ddl = sql_file.read_text(encoding="utf-8")
            with migration_engine.begin() as conn:
                for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
                    conn.execute(text(stmt))
            migration_engine.dispose()

            self._pg_engine = create_engine(
                _normalize_pg_url(settings.database_url.strip()),
                pool_pre_ping=True,
                pool_size=5,
                max_overflow=5,
                connect_args={"connect_timeout": 15},
            )
            self._pg_error = None
        except Exception as exc:
            self._pg_engine = None
            self._pg_error = str(exc)

    def ensure_postgres(self) -> tuple[bool, str]:
        """Attempt live Neon Postgres connection check (used by diagnostics/tests)."""
        if self._pg_engine is not None:
            try:
                with self._pg_engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                return True, "Connected to Neon Lakebase Postgres (pooled)."
            except Exception as exc:
                self._pg_error = str(exc)
        elif settings.postgis_configured:
            self._init_postgres()
            if self._pg_engine is not None:
                return True, "Connected to Neon Lakebase Postgres."
        return False, self._pg_error or "DATABASE_URL not configured."

    @property
    def backend_name(self) -> str:
        return "neon-lakebase-postgres+postgis" if self._pg_engine is not None else "sqlite+spatial-cache"

    @staticmethod
    def make_cache_key(payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get_cached(self, cache_key: str) -> dict[str, Any] | None:
        with sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                "SELECT payload_json FROM analysis_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
            if row:
                return json.loads(row[0])
        return None

    def set_cached(self, cache_key: str, payload: dict[str, Any]) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                INSERT INTO analysis_cache (cache_key, payload_json, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET payload_json = excluded.payload_json, created_at = excluded.created_at
                """,
                (cache_key, json.dumps(payload, default=str), now),
            )
            conn.commit()

    def upsert_job(
        self,
        job_id: str,
        status: str,
        progress_pct: int,
        current_stage: str,
        stages: list[dict[str, Any]],
        question: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
        geometry_geojson: dict[str, Any] | None = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        stages_json = json.dumps(stages)
        result_json = json.dumps(result, default=str) if result is not None else None
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                INSERT INTO analysis_jobs (job_id, status, progress_pct, current_stage, stages_json, question, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status = excluded.status,
                    progress_pct = excluded.progress_pct,
                    current_stage = excluded.current_stage,
                    stages_json = excluded.stages_json,
                    result_json = COALESCE(excluded.result_json, analysis_jobs.result_json),
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (job_id, status, progress_pct, current_stage, stages_json, question, result_json, error, now, now),
            )
            conn.commit()

        if self._pg_engine is not None:
            try:
                geom_str = json.dumps(geometry_geojson) if geometry_geojson else None
                with self._pg_engine.begin() as conn:
                    conn.execute(
                        text(
                            """
                            INSERT INTO analysis_jobs (job_id, status, progress_pct, current_stage, question, selection_geom, result_json, error)
                            VALUES (:job_id, :status, :progress_pct, :current_stage, :question,
                                    CASE WHEN CAST(:geom AS text) IS NULL THEN NULL ELSE ST_SetSRID(ST_GeomFromGeoJSON(CAST(:geom AS text)), 4326) END,
                                    CAST(:result_json AS jsonb), :error)
                            ON CONFLICT (job_id) DO UPDATE SET
                                status = EXCLUDED.status,
                                progress_pct = EXCLUDED.progress_pct,
                                current_stage = EXCLUDED.current_stage,
                                result_json = COALESCE(EXCLUDED.result_json, analysis_jobs.result_json),
                                error = EXCLUDED.error,
                                updated_at = NOW()
                            """
                        ),
                        {
                            "job_id": job_id,
                            "status": status,
                            "progress_pct": progress_pct,
                            "current_stage": current_stage,
                            "question": question,
                            "geom": geom_str,
                            "result_json": result_json,
                            "error": error,
                        },
                    )
            except Exception:
                pass

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                """
                SELECT job_id, status, progress_pct, current_stage, stages_json, question, result_json, error, created_at, updated_at
                FROM analysis_jobs WHERE job_id = ?
                """,
                (job_id,),
            ).fetchone()
            if row:
                return {
                    "job_id": row[0],
                    "status": row[1],
                    "progress_pct": row[2],
                    "current_stage": row[3],
                    "stages": json.loads(row[4]),
                    "question": row[5],
                    "result": json.loads(row[6]) if row[6] else None,
                    "error": row[7],
                    "created_at": row[8],
                    "updated_at": row[9],
                }
        if self._pg_engine is not None:
            try:
                with self._pg_engine.connect() as conn:
                    pg_row = conn.execute(
                        text(
                            """
                            SELECT job_id, status, progress_pct, current_stage, question, result_json, error,
                                   created_at::text, updated_at::text
                            FROM analysis_jobs WHERE job_id = :jid
                            """
                        ),
                        {"jid": job_id},
                    ).fetchone()
                    if pg_row:
                        return {
                            "job_id": pg_row[0],
                            "status": pg_row[1],
                            "progress_pct": pg_row[2],
                            "current_stage": pg_row[3],
                            "stages": [],
                            "question": pg_row[4],
                            "result": pg_row[5],
                            "error": pg_row[6],
                            "created_at": pg_row[7],
                            "updated_at": pg_row[8],
                        }
            except Exception:
                pass
        return None

    def list_recent_jobs(self, limit: int = 15) -> list[dict[str, Any]]:
        if self._pg_engine is not None:
            try:
                with self._pg_engine.connect() as conn:
                    pg_rows = conn.execute(
                        text(
                            """
                            SELECT job_id, status, progress_pct, current_stage, question, created_at::text
                            FROM analysis_jobs
                            ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC
                            LIMIT :lim
                            """
                        ),
                        {"lim": limit},
                    ).fetchall()
                return [
                    {
                        "job_id": r[0],
                        "status": r[1],
                        "progress_pct": r[2],
                        "current_stage": r[3],
                        "question": r[4],
                        "created_at": r[5],
                    }
                    for r in pg_rows
                ]
            except Exception:
                pass
        with sqlite3.connect(self._sqlite_path) as conn:
            rows = conn.execute(
                """
                SELECT job_id, status, progress_pct, current_stage, question, created_at
                FROM analysis_jobs ORDER BY COALESCE(updated_at, created_at) DESC, created_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            {
                "job_id": r[0],
                "status": r[1],
                "progress_pct": r[2],
                "current_stage": r[3],
                "question": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]

    def delete_job(self, job_id: str) -> bool:
        """Delete an analysis job and any matching conversation session from both SQLite and Neon Postgres."""
        deleted = False
        with sqlite3.connect(self._sqlite_path) as conn:
            cur = conn.execute("DELETE FROM analysis_jobs WHERE job_id = ?", (job_id,))
            conn.execute("DELETE FROM conversation_sessions WHERE latest_job_id = ?", (job_id,))
            conn.commit()
            deleted = cur.rowcount > 0
        if self._pg_engine is not None:
            try:
                with self._pg_engine.begin() as conn:
                    pg_cur = conn.execute(text("DELETE FROM analysis_jobs WHERE job_id = :jid"), {"jid": job_id})
                    conn.execute(text("DELETE FROM conversation_sessions WHERE latest_job_id = :jid"), {"jid": job_id})
                    deleted = deleted or (pg_cur.rowcount > 0)
            except Exception as exc:
                self._pg_error = str(exc)
        return deleted

    def save_location(self, loc_id: str, label: str, geometry: dict[str, Any], radius_m: float, selection_mode: str) -> dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                INSERT INTO saved_locations (id, label, geometry_json, radius_m, selection_mode, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET label = excluded.label, geometry_json = excluded.geometry_json
                """,
                (loc_id, label, json.dumps(geometry), radius_m, selection_mode, now),
            )
            conn.commit()
        if self._pg_engine is not None:
            try:
                with self._pg_engine.begin() as conn:
                    conn.execute(
                        text(
                            """
                            INSERT INTO saved_locations (id, label, geom, radius_m)
                            VALUES (:id, :label, ST_SetSRID(ST_GeomFromGeoJSON(:geom), 4326), :radius_m)
                            ON CONFLICT (id) DO UPDATE SET label = EXCLUDED.label, geom = EXCLUDED.geom
                            """
                        ),
                        {"id": loc_id, "label": label, "geom": json.dumps(geometry), "radius_m": radius_m},
                    )
            except Exception:
                pass
        return {
            "id": loc_id,
            "label": label,
            "geometry": geometry,
            "radius_m": radius_m,
            "selection_mode": selection_mode,
            "created_at": now,
        }

    def list_saved_locations(self) -> list[dict[str, Any]]:
        with sqlite3.connect(self._sqlite_path) as conn:
            rows = conn.execute(
                "SELECT id, label, geometry_json, radius_m, selection_mode, created_at FROM saved_locations ORDER BY created_at DESC"
            ).fetchall()
        return [
            {
                "id": r[0],
                "label": r[1],
                "geometry": json.loads(r[2]),
                "radius_m": r[3],
                "selection_mode": r[4],
                "created_at": r[5],
            }
            for r in rows
        ]

    def get_conversation_session(self, conversation_id: str) -> dict[str, Any] | None:
        """Retrieve stored Spatial RAG session memory for a conversation_id."""
        with sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                """
                SELECT conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at
                FROM conversation_sessions WHERE conversation_id = ?
                """,
                (conversation_id,),
            ).fetchone()
        if row:
            return {
                "conversation_id": row[0],
                "latest_job_id": row[1],
                "latest_selection": json.loads(row[2]) if row[2] else None,
                "latest_result": json.loads(row[3]) if row[3] else None,
                "messages": json.loads(row[4]) if row[4] else [],
                "updated_at": row[5],
            }
        if self._pg_engine is not None:
            try:
                with self._pg_engine.connect() as conn:
                    pg_row = conn.execute(
                        text(
                            """
                            SELECT conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at
                            FROM conversation_sessions WHERE conversation_id = :cid
                            """
                        ),
                        {"cid": conversation_id},
                    ).fetchone()
                    if pg_row:
                        return {
                            "conversation_id": pg_row[0],
                            "latest_job_id": pg_row[1],
                            "latest_selection": pg_row[2],
                            "latest_result": pg_row[3],
                            "messages": pg_row[4] or [],
                            "updated_at": str(pg_row[5]),
                        }
            except Exception:
                pass
        return None

    def get_conversation_by_job_id(self, job_id: str) -> dict[str, Any] | None:
        """Look up the most recent conversation session linked to a job_id."""
        with sqlite3.connect(self._sqlite_path) as conn:
            row = conn.execute(
                """
                SELECT conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at
                FROM conversation_sessions
                WHERE latest_job_id = ?
                ORDER BY updated_at DESC LIMIT 1
                """,
                (job_id,),
            ).fetchone()
        if row:
            return {
                "conversation_id": row[0],
                "latest_job_id": row[1],
                "latest_selection": json.loads(row[2]) if row[2] else None,
                "latest_result": json.loads(row[3]) if row[3] else None,
                "messages": json.loads(row[4]) if row[4] else [],
                "updated_at": row[5],
            }
        if self._pg_engine is not None:
            try:
                with self._pg_engine.connect() as conn:
                    pg_row = conn.execute(
                        text(
                            """
                            SELECT conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at
                            FROM conversation_sessions
                            WHERE latest_job_id = :jid
                            ORDER BY updated_at DESC LIMIT 1
                            """
                        ),
                        {"jid": job_id},
                    ).fetchone()
                    if pg_row:
                        return {
                            "conversation_id": pg_row[0],
                            "latest_job_id": pg_row[1],
                            "latest_selection": pg_row[2],
                            "latest_result": pg_row[3],
                            "messages": pg_row[4] or [],
                            "updated_at": str(pg_row[5]),
                        }
            except Exception:
                pass
        return None

    def save_conversation_turn(
        self,
        conversation_id: str,
        user_question: str,
        assistant_answer: str,
        selection: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
    ) -> None:
        """Persist multi-turn Spatial RAG context and latest analysis evidence under conversation_id."""
        now = datetime.now(timezone.utc).isoformat()
        existing = self.get_conversation_session(conversation_id) or {}
        messages: list[dict[str, str]] = list(existing.get("messages") or [])
        messages.append({"role": "user", "text": user_question})
        messages.append({"role": "assistant", "text": assistant_answer})
        messages = messages[-20:]

        sel_obj = selection if selection is not None else existing.get("latest_selection")
        res_obj = result if result is not None else existing.get("latest_result")
        job_id = (res_obj or {}).get("analysis_id") or existing.get("latest_job_id")

        sel_json = json.dumps(sel_obj, default=str) if sel_obj is not None else None
        res_json = json.dumps(res_obj, default=str) if res_obj is not None else None
        msg_json = json.dumps(messages, default=str)

        with sqlite3.connect(self._sqlite_path) as conn:
            conn.execute(
                """
                INSERT INTO conversation_sessions
                (conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    latest_job_id = excluded.latest_job_id,
                    latest_selection_json = excluded.latest_selection_json,
                    latest_result_json = excluded.latest_result_json,
                    messages_json = excluded.messages_json,
                    updated_at = excluded.updated_at
                """,
                (conversation_id, job_id, sel_json, res_json, msg_json, now),
            )
            conn.commit()

        if self._pg_engine is not None:
            try:
                with self._pg_engine.begin() as conn:
                    conn.execute(
                        text(
                            """
                            INSERT INTO conversation_sessions
                            (conversation_id, latest_job_id, latest_selection_json, latest_result_json, messages_json, updated_at)
                            VALUES (:cid, :jid, CAST(:sel AS jsonb), CAST(:res AS jsonb), CAST(:msgs AS jsonb), NOW())
                            ON CONFLICT (conversation_id) DO UPDATE SET
                                latest_job_id = EXCLUDED.latest_job_id,
                                latest_selection_json = EXCLUDED.latest_selection_json,
                                latest_result_json = EXCLUDED.latest_result_json,
                                messages_json = EXCLUDED.messages_json,
                                updated_at = NOW()
                            """
                        ),
                        {"cid": conversation_id, "jid": job_id, "sel": sel_json, "res": res_json, "msgs": msg_json},
                    )
                    if job_id and res_json:
                        conn.execute(
                            text(
                                """
                                UPDATE analysis_jobs
                                SET result_json = CAST(:res AS jsonb), updated_at = NOW()
                                WHERE job_id = :jid
                                """
                            ),
                            {"res": res_json, "jid": job_id},
                        )
            except Exception:
                pass

        if job_id and res_json:
            with sqlite3.connect(self._sqlite_path) as conn:
                conn.execute(
                    "UPDATE analysis_jobs SET result_json = ?, updated_at = ? WHERE job_id = ?",
                    (res_json, now, job_id),
                )
                conn.commit()


store = SpatialStore()
