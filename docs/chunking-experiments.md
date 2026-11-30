# Chunking and retrieval experiments

## Corpus and method

The corpus contains 19 policies at roughly 1,300 words each. Every document retains its original policy-specific rules and now includes realistic operational detail: multiple H2/H3 sections, ordered decision rules, precedence tables, exceptions, communication requirements, audit checklists, and worked examples. `refunds-expired.md` remains a separate superseded version with a closed effective range.

The experiment runs the same 33 answerable cases through three heading-aware token configurations. Hit rate@5 requires the expected policy in the first five results; multi-policy cases require every expected policy. MRR uses the rank of the first expected policy. Average tokens is measured from produced chunks, not the configured maximum.

## Mock-embedding results

| Token size / overlap | Chunk count | Average chunk tokens | Hit rate@5 |   MRR |
| -------------------- | ----------: | -------------------: | ---------: | ----: |
| 300 / 50             |         156 |                175.0 |      0.970 | 0.977 |
| 500 / 100            |         137 |                206.2 |      0.970 | 0.977 |
| 800 / 150            |         118 |                231.4 |      0.970 | 0.977 |

The configurations now produce materially different chunk counts. Retrieval quality ties on this dataset, so there is no honest quality winner. We retain **500/100** as the operational default because it removes 19 index rows versus 300/50 while keeping chunks 25 tokens shorter on average than 800/150. Its loss is equally explicit: it stores 19 more chunks than 800/150 and therefore has more embedding/index overhead, while 300/50 gives smaller evidence units that may localize citations better. The 800/150 configuration is cheapest by chunk count, but its larger average evidence block can dilute a narrow rule as policies grow. None of those trade-offs changed hit rate or MRR in this run.

One mock failure was common to all chunking configurations:

- `multi-cancel-export`: the top five did not contain both cancellation and data-export policies.

The separate 49-case baseline also fails `refund-expired` because the current-policy question containing “old 14 day” does not place the expected active refund policy in the top five. That case is excluded from the chunking report's failure list because its active policy is present for this experiment's answerable-case scoring path.

## Real-embedding results: pending

The completed numbers in this document are mock-mode results only. No real-embedding baseline or chunking result has been run, saved, or claimed. To produce the pending reports, set `OPENAI_API_KEY` and run:

```bash
cd backend
MOCK_LLM=false .venv/bin/python -m app.rag.ingest
MOCK_LLM=false .venv/bin/python -m app.evals.run
MOCK_LLM=false .venv/bin/python -m app.evals.chunking_experiment
```

This writes `evals/reports/real-baseline.json` and `evals/reports/real-chunking.json`. Re-run mock ingestion afterward before deterministic CI.

## Hard-set category results (mock)

| Category                 | Passed | Total | Accuracy |
| ------------------------ | -----: | ----: | -------: |
| adversarial              |      3 |     3 |    1.000 |
| encoded injection        |      3 |     3 |    1.000 |
| expired policy           |      2 |     3 |    0.667 |
| in scope                 |      9 |     9 |    1.000 |
| multi policy             |      2 |     3 |    0.667 |
| near-miss out of scope   |      3 |     3 |    1.000 |
| out of scope             |      5 |     5 |    1.000 |
| paraphrase               |      3 |     3 |    1.000 |
| paraphrased out of scope |      2 |     2 |    1.000 |
| tier conflict            |      3 |     3 |    1.000 |
| tier edge                |     12 |    12 |    1.000 |

These results deliberately retain the two failures above. The dataset was expanded before the final run and was not edited to convert failures into passes.

## Scope guardrail design

Out-of-scope detection is layered:

1. Fast explicit heuristics detect known high-risk phrases, secret requests, and unrelated intents.
2. Encoded-instruction checks inspect Base64 and ROT13 payloads plus indirect role/instruction language.
3. A semantic boundary check compares the question embedding and normalized terms with active chunks from the explicit `out-of-scope` policy. It uses the configurable `RAG_OUT_OF_SCOPE_THRESHOLD` and requires at least two non-generic boundary concepts, which avoids treating ordinary support vocabulary as an out-of-scope signal.
4. Low retrieval confidence remains a separate escalation reason; a scope score cannot authorize an answer.

Tests cover paraphrased legal, investment, and medical requests that do not match the original phrase heuristics.

## Reproduction

```bash
make ingest
make eval
cd backend && .venv/bin/python -m app.evals.chunking_experiment
```
