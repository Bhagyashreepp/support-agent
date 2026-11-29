"use client";

import { useEffect, useState } from "react";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function HealthIndicator() {
  const [healthy, setHealthy] = useState<boolean | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void fetch(`${apiUrl}/api/v1/health/ready`, { signal: controller.signal })
      .then((response) => setHealthy(response.ok))
      .catch(() => setHealthy(false));
    return () => controller.abort();
  }, []);
  return (
    <span className={`status ${healthy ? "healthy" : ""}`} aria-label="API readiness">
      <i />
      {healthy === null ? "Checking API…" : healthy ? "API ready · Mock mode" : "API unavailable"}
    </span>
  );
}
