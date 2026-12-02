import { defineConfig } from "@playwright/test";

const externalBaseURL = process.env.PLAYWRIGHT_BASE_URL;

export default defineConfig({
  testDir: "./tests/e2e",
  timeout: 45_000,
  use: { baseURL: externalBaseURL ?? "http://127.0.0.1:3010", trace: "retain-on-failure" },
  webServer: externalBaseURL
    ? undefined
    : [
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
