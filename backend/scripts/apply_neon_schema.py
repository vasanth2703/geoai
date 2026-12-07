"""Apply PostGIS + pgvector schema to Neon Lakebase Postgres using the direct (unpooled) URL."""

from __future__ import annotations

from pathlib import Path

import psycopg
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parents[2]
SQL_PATH = ROOT_DIR / "backend" / "app" / "db" / "init_postgis.sql"


def main() -> None:
    env = {
        **dotenv_values(ROOT_DIR / ".env"),
        **dotenv_values(ROOT_DIR / ".env.local"),
    }
    direct_url = (env.get("DATABASE_URL_UNPOOLED") or env.get("DATABASE_URL") or "").strip()
    if not direct_url:
        raise SystemExit("DATABASE_URL_UNPOOLED / DATABASE_URL not found in .env.local or .env.")

    ddl = SQL_PATH.read_text(encoding="utf-8")
    statements = [s.strip() for s in ddl.split(";") if s.strip()]

    with psycopg.connect(direct_url, connect_timeout=10) as conn:
        with conn.cursor() as cur:
            for stmt in statements:
                cur.execute(stmt)
        conn.commit()

        exts = conn.execute(
            "SELECT extname, extversion FROM pg_extension WHERE extname IN ('postgis', 'vector') ORDER BY extname"
        ).fetchall()
        tables = conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name"
        ).fetchall()

    print("Installed extensions:", exts)
    print("Public tables:", [t[0] for t in tables])


if __name__ == "__main__":
    main()
