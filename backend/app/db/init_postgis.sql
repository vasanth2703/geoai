-- PostGIS + pgvector schema for GeoAI Spatial Intelligence Assistant (Neon / PostgreSQL)
CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS analysis_jobs (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    progress_pct INTEGER NOT NULL DEFAULT 0,
    current_stage TEXT NOT NULL DEFAULT 'queued',
    title TEXT,
    question TEXT NOT NULL,
    selection_geom GEOMETRY(Geometry, 4326),
    result_json JSONB,
    error TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE analysis_jobs ADD COLUMN IF NOT EXISTS title TEXT;

CREATE INDEX IF NOT EXISTS idx_analysis_jobs_geom
    ON analysis_jobs USING GIST (selection_geom);

CREATE TABLE IF NOT EXISTS saved_locations (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT 'chennai',
    geom GEOMETRY(Geometry, 4326) NOT NULL,
    radius_m DOUBLE PRECISION NOT NULL DEFAULT 1000.0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS precomputed_layers (
    id SERIAL PRIMARY KEY,
    city TEXT NOT NULL,
    layer_name TEXT NOT NULL,
    h3_index TEXT,
    properties JSONB NOT NULL DEFAULT '{}'::jsonb,
    geom GEOMETRY(Geometry, 4326) NOT NULL,
    source TEXT NOT NULL,
    observation_period TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_precomputed_layers_geom
    ON precomputed_layers USING GIST (geom);

CREATE INDEX IF NOT EXISTS idx_precomputed_layers_city_layer
    ON precomputed_layers (city, layer_name);

CREATE TABLE IF NOT EXISTS spatial_rag_evidence (
    id TEXT PRIMARY KEY,
    city TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    geom GEOMETRY(Geometry, 4326),
    embedding VECTOR(384),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_spatial_rag_geom
    ON spatial_rag_evidence USING GIST (geom);

CREATE TABLE IF NOT EXISTS conversation_sessions (
    conversation_id TEXT PRIMARY KEY,
    latest_job_id TEXT,
    latest_selection_json JSONB,
    latest_result_json JSONB,
    messages_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS imagery_ingestion_audit (
    audit_id TEXT PRIMARY KEY,
    owner_organization TEXT NOT NULL,
    ownership_attestation TEXT NOT NULL,
    capture_source TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    sha256 TEXT,
    crs TEXT,
    compliant BOOLEAN NOT NULL,
    rejection_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
