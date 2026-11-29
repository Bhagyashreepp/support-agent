# Chunking experiments

The Phase 2 retrieval dataset was evaluated in deterministic mock-embedding mode with tier and active-date filters enabled. Hit rate is measured at five retrieved chunks.

| Token size / overlap | Chunks | Hit rate@5 |
|---|---:|---:|
| 300 / 50 | 42 | 1.000 |
| 500 / 100 | 42 | 1.000 |
| 800 / 150 | 42 | 1.000 |

The policy sections are intentionally short, so all three configurations currently preserve the same 42 heading-aligned sections and tie on retrieval. We selected **500 / 100** as the default: it leaves room for realistic section growth, retains local context around boundaries, and costs less than the smaller-window alternative once documents expand. The ingestion record stores both values, so changing either triggers re-chunking and re-embedding.

Reproduce with `cd backend && .venv/bin/python -m app.evals.chunking_experiment`.
