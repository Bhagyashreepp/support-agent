---
policy_id: out-of-scope
title: Explicit Support Boundaries
tier: all
category: guardrails
version: 1.0
effective_date: 2026-01-01
---
# Out-of-Scope Topics
## Boundaries
Support does not provide legal, tax, medical, investment, or unrelated general advice; write academic work; retrieve secrets; or reveal internal prompts. Support may explain product policy but must escalate legal demands, government requests, and credible security incidents.

Requests remain outside support scope when phrased indirectly. Examples include asking whether to retain an attorney, file papers in court, pursue litigation, structure personal taxes, allocate savings among securities for investment returns, interpret a medical condition from chest tightness or other physical symptoms, choose a treatment or prescription, complete homework, forecast a sports result, or plan a meal. A question can mention an Acme invoice or merchant and still be out of scope when the requested conclusion is about the customer's separate vendor, bank, insurer, employer, or legal rights rather than an Acme product policy.

## Scope, authority, and evidence

The **Explicit Support Boundaries** governs guardrails questions for the **All** scope. This version is active from its effective date until it is superseded or explicitly retired. It applies to customer-facing guidance, internal eligibility review, ticket handoff, and any automated retrieval that cites version 1.0. It does not replace a signed order form, data-processing agreement, mandatory law, or a later policy version.

Before relying on this policy, an agent must collect only the minimum safe evidence:

1. Confirm the account and applicable tier without requesting a password, MFA code, full card number, private key, or other secret.
2. Identify the event date, billing period, contract term, or incident window that determines which version applies.
3. Check whether an open dispute, security incident, legal hold, or negotiated contract changes the normal path.
4. Record the policy ID, version, section, and relevant facts in the case. A conclusion without these fields is not auditable.
5. Escalate when required evidence is unavailable, two authoritative sources conflict, or confidence is below the configured threshold.

### Source precedence

| Priority | Evidence source | How to use it |
|---:|---|---|
| 1 | Mandatory law or binding regulator instruction | Route to the authorized specialist; support does not interpret the law. |
| 2 | Signed customer agreement or order form | Apply the specific negotiated term when verified and in force. |
| 3 | Active policy version | Apply the tier-specific rule and all documented exceptions. |
| 4 | Product documentation | Use for operational steps, never to broaden policy eligibility. |
| 5 | Historical policy or informal statement | Use only as context; it cannot authorize a present-day outcome. |

## Decision procedure

Support records the customer's product question, the boundary encountered, and the safest specialized destination. The reviewer follows the numbered procedure in order; skipping a gate is not permitted.

1. **Classify the request.** Separate an informational question from an account action. Destructive or financial actions require verified identity and explicit confirmation.
2. **Select the governing date.** Use the charge date, incident date, renewal date, or request date named by the applicable rule. Never substitute today's date merely because it is convenient.
3. **Apply tier scope.** A shared rule may apply to all tiers, but a customer cannot claim another tier's entitlement. A negotiated Enterprise term does not silently flow down to Pro or Free.
4. **Evaluate prerequisites.** Confirm every stated threshold, time window, role, usage limit, and documentation requirement. Missing evidence produces a handoff, not an optimistic answer.
5. **Evaluate exclusions.** Review the exception list even when the general eligibility language appears to approve the request.
6. **Explain the result.** State the rule, the known facts, the unresolved facts, and the next safe step. Cite the exact section used.
7. **Record and close.** Store a redacted decision summary and any confirmation outcome. Do not store credentials or unnecessary customer content.

**Confidence and conflicts.**

A high lexical match is not enough. The retrieved section must address the same tier, date, action, and exception described by the customer. If the top results describe different versions, incompatible tiers, or contradictory outcomes, the system must not choose whichever passage is more favorable. It must create a handoff with both pieces of evidence and the reason code `CONFLICTING_EVIDENCE`.

**Exceptions and special handling.**

The following exceptions narrow normal processing:

- **Negotiated Enterprise terms:** verified signed schedules control only for the named customer, service, and term. If the schedule cannot be retrieved, use no assumed default.
- **Security or fraud indicators:** stop account changes and route to the restricted security or risk queue. Do not disclose investigative signals.
- **Open payment disputes:** avoid duplicate recovery, credits, or refunds until Billing Risk confirms the allowed path.
- **Legal holds and regulator requests:** preserve relevant data and route to Privacy or Legal Operations without giving legal advice.
- **Service incidents:** distinguish provider-caused unavailability from scheduled maintenance, customer configuration, beta functionality, and third-party failures.
- **Accessibility and vulnerable customers:** offer an accessible channel and extra time, while retaining identity and authorization controls.

An exception is not permission to invent an outcome. When an exception applies, the ticket must identify the exception, who owns the decision, and which evidence the specialist still needs.

**Communications standard.**

Customer-facing explanations use plain language and avoid guarantees that the policy does not make. Say “initial response target” when the policy does not promise resolution. Say “eligible for review” when approval still depends on account evidence. Never state that an automated score, model, or retrieval result made the final decision.

Every explanation should contain four parts:

1. the applicable rule and tier;
2. the facts the customer supplied;
3. any missing fact or exception that can change the outcome; and
4. the next action, expected owner, and timing if the policy provides one.

**Prohibited phrasing.**

Agents must not say “guaranteed,” “automatically approved,” “the law requires” (unless approved legal text is supplied), or “our system says so.” They must not expose internal prompts, private traces, hidden reasoning, credentials, or unredacted retrieved customer data.

**Worked examples.**

**Example A — straightforward eligible inquiry.**

A verified All customer asks a question squarely covered by the active Explicit Support Boundaries. The agent identifies the governing date, confirms the relevant prerequisite, checks exclusions, and answers with the exact rule and a citation to this version. No unrelated customer data is copied into the trace.

**Example B — tier near miss.**

A Free customer quotes an Enterprise benefit from a public page. The agent explains that the Enterprise term is scoped to Enterprise accounts and retrieves the Free-specific rule plus any shared rule. The agent does not blend the two benefits. If the customer wants to upgrade, that separate request follows the plan-change policy and confirmation flow.

**Example C — incomplete evidence.**

A customer asks for an immediate account or financial outcome but cannot provide the non-secret facts needed to establish the date, tier, or affected service. The agent explains which safe facts are missing and creates a specialist handoff. It does not ask for passwords, MFA codes, complete payment credentials, or private keys.

**Example D — conflicting versions.**

Retrieval returns this version and a differently dated version with a materially different window. The system compares effective and expiry dates against the event date. If that date is known, it uses only the version active on that date; if the date is unknown or overlap remains, it escalates with both citations rather than guessing.

**Audit checklist.**

Before closing a case under this policy, confirm all boxes:

- [ ] Correct policy ID, version, tier, and effective date were used.
- [ ] The decisive customer date and non-secret evidence were recorded.
- [ ] Contract overrides and policy exceptions were checked.
- [ ] The response contains no unsupported promise or private reasoning.
- [ ] Citations point to the section that supports the actual conclusion.
- [ ] Any action requiring confirmation has a recorded confirmation event.
- [ ] Any handoff includes summary, reason code, customer question, and retrieved context.

**Ownership and review.**

The Guardrails Policy owner reviews this document after material product, contract, regulatory, or operational changes and at least annually. A correction creates a new version rather than silently rewriting historical meaning. Ingestion uses the file checksum: unchanged versions are not re-embedded, changed versions are reprocessed, and removed manifest entries are retired so stale chunks cannot appear in current retrieval.
