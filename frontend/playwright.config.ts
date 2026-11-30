import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 45_000,
  use: { baseURL: "http://127.0.0.1:3010", trace: "retain-on-failure" },
  webServer: [
    {
      command:
        "cd ../backend && CORS_ORIGINS_RAW=http://127.0.0.1:3010 DEMO_CHAOS_ENABLED=true UPSTREAM_BACKOFF_SECONDS=0 TOOL_LATENCY_MS_MIN=0 TOOL_LATENCY_MS_MAX=0 MOCK_LLM=true .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8010",
      url: "http://127.0.0.1:8010/api/v1/health/live",
      reuseExistingServer: true,
    },
    {
      command: "NEXT_PUBLIC_API_URL=http://127.0.0.1:8010 npm run dev -- --hostname 127.0.0.1 --port 3010",
      url: "http://127.0.0.1:3010",
      reuseExistingServer: true,
    },
  ],
});
