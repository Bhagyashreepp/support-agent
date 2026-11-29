# Shared event contract

`schema.json` is the canonical JSON envelope for SSE and WebSocket events. Payloads are modeled as exhaustive discriminated unions in both applications. Binary voice audio frames are intentionally outside JSON; their preceding metadata event supplies correlation and format.

