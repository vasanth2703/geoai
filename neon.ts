import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  // Declare your Neon services here
  preview: {
    realtime: {
      allowedOrigins: ["http://localhost:5173", "http://127.0.0.1:5173"],
    },
  },
  auth: true,
  aiGateway: true,
  functions: {
    hello: {
      name: "GeoAI Neon Backend",
      source: "./hello.ts",
      env: {
        REALTIME_SIGNING_SECRET: { value: process.env.NEON_REALTIME_SECRET, required: true },
      },
    },
  },
  buckets: {
    uploads: { access: "private" },
  },
  branch: (branch) => {
    if (branch.isDefault) {
      return {};
    }
    if (!branch.exists) {
      return { ttl: "7d" };
    }
    return {};
  },
});
