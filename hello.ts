import { Hono } from "hono";
import { cors } from "hono/cors";
import { attachDatabasePool } from "@neon/functions";
import { createRealtime, rawSql } from "@neon/realtime/server";
import { createRemoteJWKSet, jwtVerify } from "jose";
import { Pool } from "pg";

const pool = new Pool({
  connectionString: process.env.DATABASE_URL,
  max: 5,
});
attachDatabasePool(pool);

function dbNameFromUrl(connStr: string | undefined): string {
  if (!connStr) return "neondb";
  try {
    const pathname = new URL(connStr).pathname.replace(/^\//, "");
    return pathname || "neondb";
  } catch {
    return "neondb";
  }
}

const realtimeSecret = process.env.NEON_REALTIME_SECRET ?? process.env.REALTIME_SIGNING_SECRET;
const realtime = realtimeSecret
  ? createRealtime({
      secret: realtimeSecret,
      db: dbNameFromUrl(process.env.DATABASE_URL),
    })
  : null;

const jwks = process.env.NEON_AUTH_JWKS_URL
  ? createRemoteJWKSet(new URL(process.env.NEON_AUTH_JWKS_URL))
  : null;
const authIssuer = process.env.NEON_AUTH_BASE_URL
  ? new URL(process.env.NEON_AUTH_BASE_URL).origin
  : undefined;

interface RecentJobRow {
  job_id: string;
  status: string;
  progress_pct: number;
  current_stage: string;
  question: string;
  created_at: string;
}

const recentJobsQuery = rawSql<RecentJobRow>(
  `SELECT job_id, status, progress_pct, current_stage, question, created_at::text AS created_at
   FROM analysis_jobs
   ORDER BY created_at DESC
   LIMIT 15`,
);

const app = new Hono();

app.use(
  "*",
  cors({
    origin: ["http://localhost:5173", "http://127.0.0.1:5173"],
    allowMethods: ["GET", "POST", "OPTIONS"],
    allowHeaders: ["Content-Type", "Authorization"],
  }),
);

app.get("/", (c) =>
  c.json({
    ok: true,
    service: "GeoAI Neon Function",
    branch: process.env.NEON_BRANCH ?? null,
    branch_id: process.env.NEON_BRANCH_ID ?? null,
  }),
);

app.get("/api/jobs", async (c) => {
  const { rows } = await pool.query<RecentJobRow>(
    `SELECT job_id, status, progress_pct, current_stage, question, created_at::text AS created_at
     FROM analysis_jobs
     ORDER BY created_at DESC
     LIMIT 15`,
  );
  return c.json({ items: rows });
});

app.post("/api/realtime/seal", async (c) => {
  if (!realtime) {
    return c.json({ error: "NEON_REALTIME_SECRET is not configured" }, 503);
  }
  const sealed = await realtime.seal({ query: recentJobsQuery });
  return c.json(sealed);
});

app.get("/api/me", async (c) => {
  const authHeader = c.req.header("authorization");
  if (!authHeader?.toLowerCase().startsWith("bearer ")) {
    return c.json({ authenticated: false, error: "Missing Bearer token" }, 401);
  }
  if (!jwks || !authIssuer) {
    return c.json({ error: "Neon Auth environment not configured" }, 503);
  }
  try {
    const { payload } = await jwtVerify(authHeader.slice(7), jwks, { issuer: authIssuer });
    return c.json({
      authenticated: true,
      sub: payload.sub ?? null,
      email: payload.email ?? null,
    });
  } catch {
    return c.json({ authenticated: false, error: "Invalid token" }, 401);
  }
});

export default app;
