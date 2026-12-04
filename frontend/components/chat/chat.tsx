"use client";
import React, { FormEvent, Fragment, useEffect, useMemo, useRef, useState } from "react";
import type { ConnectionState, Message, SessionFacts, SupportEvent } from "@/lib/events/types";

type Confirmation = Extract<SupportEvent, { type: "confirmation_required" }>;
const toolLabels: Record<string, string> = {
  verify_identity: "Verifying identity…",
  get_subscription_tier: "Checking subscription tier…",
  get_contract_status: "Checking contract status…",
  fetch_tier_docs: "Retrieving policy docs…",
  execute_action: "Executing action…",
};

function SafeMarkdown({ text }: { text: string }) {
  return (
    <>
      {text.split(/\n{2,}/).map((paragraph, index) => (
        <p key={index}>
          {paragraph.split("\n").map((line, lineIndex) => (
            <Fragment key={lineIndex}>
              {lineIndex > 0 && <br />}
              {line
                .split(/(\*\*[^*]+\*\*)/)
                .map((part, partIndex) =>
                  part.startsWith("**") && part.endsWith("**") ? (
                    <strong key={partIndex}>{part.slice(2, -2)}</strong>
                  ) : (
                    part
                  ),
                )}
            </Fragment>
          ))}
        </p>
      ))}
    </>
  );
}

export function Chat({
  messages,
  events,
  facts,
  connection,
  error,
  busy,
  stopping = false,
  onSend,
  onConfirm,
  onStop,
  onRegenerate,
  onRetry,
}: {
  messages: Message[];
  events: SupportEvent[];
  facts: SessionFacts;
  connection: ConnectionState;
  error: { message: string; kind: string } | null;
  busy: boolean;
  stopping?: boolean;
  onSend: (text: string) => void;
  onConfirm: (event: Confirmation, decision: "confirm" | "cancel") => void;
  onStop: () => void;
  onRegenerate: () => void;
  onRetry: () => void;
}) {
  const [value, setValue] = useState("");
  const [identity, setIdentity] = useState({ email: "", pin: "" });
  const [followLatest, setFollowLatest] = useState(true);
  const end = useRef<HTMLDivElement>(null);
  const timeline = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    if (followLatest) end.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, events, followLatest]);
  useEffect(() => {
    const fill = (raw: Event) => setIdentity((raw as CustomEvent<{ email: string; pin: string }>).detail);
    window.addEventListener("acme:demo-account", fill);
    return () => window.removeEventListener("acme:demo-account", fill);
  }, []);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = value.trim();
    if (text && !busy) {
      onSend(text);
      setValue("");
      setFollowLatest(true);
    }
  };
  const resolutions = new Map(
    events
      .filter((event) => event.type === "confirmation_resolved")
      .map((event) => [event.payload.confirmation_id, event.payload.decision]),
  );
  const confirmations = events.filter((event): event is Confirmation => event.type === "confirmation_required");
  // Confirmation responses and their cards share the same interaction, including on replay.
  const replyIds = new Map<string, string>();
  for (const event of events) {
    if (event.type === "token") replyIds.set(event.interaction_id, event.payload.message_id);
  }
  const renderConfirmation = (event: Confirmation) => {
    const resolved = resolutions.get(event.payload.confirmation_id);
    return (
      <article className="confirmation-card" key={event.event_id}>
        <span className="eyebrow">CONFIRMATION REQUIRED</span>
        <h2>{event.payload.summary}</h2>
        <p>This is a simulated financial action. Nothing runs until you confirm.</p>
        <div>
          <button disabled={Boolean(resolved)} onClick={() => onConfirm(event, "confirm")}>
            Confirm
          </button>
          <button disabled={Boolean(resolved)} onClick={() => onConfirm(event, "cancel")}>
            Cancel
          </button>
          {resolved && <span className="resolved">Resolved · {resolved}</span>}
        </div>
      </article>
    );
  };
  const escalations = events.filter((event) => event.type === "escalation");
  const blocked = [...events].reverse().find((event) => event.type === "done" && event.payload.status === "blocked");
  const blockedReplyIndex = blocked
    ? messages.findIndex((message) => message.id === replyIds.get(blocked.interaction_id))
    : -1;
  const blockedRequest =
    blockedReplyIndex > 0
      ? messages
          .slice(0, blockedReplyIndex)
          .reverse()
          .find((message) => message.role === "user")
      : undefined;
  const tools = useMemo(
    () =>
      events
        .filter((event) => event.type === "tool_start")
        .map((start) => {
          if (start.type !== "tool_start") return null;
          const terminal = [...events]
            .reverse()
            .find(
              (event) =>
                ["tool_result", "tool_error"].includes(event.type) &&
                event.payload.tool_call_id === start.payload.tool_call_id,
            );
          const progress = [...events]
            .reverse()
            .find(
              (event) => event.type === "tool_progress" && event.payload.tool_call_id === start.payload.tool_call_id,
            );
          return { start, terminal, progress };
        })
        .filter((item): item is NonNullable<typeof item> => Boolean(item)),
    [events],
  );
  const latestDone = [...events].reverse().find((event) => event.type === "done");
  const awaitingConfirmation =
    latestDone?.payload.status === "awaiting_confirmation" &&
    !events.some((event) => event.sequence > latestDone.sequence && event.type === "confirmation_resolved");
  const active = busy && !awaitingConfirmation;
  const hasTools = tools.length > 0;
  useEffect(() => {
    if (timeline.current) timeline.current.open = active;
  }, [active, hasTools]);
  const status = latestDone?.payload.status;

  return (
    <section className="chat-panel" aria-label="Support conversation">
      {connection === "reconnecting" && (
        <div className="connection-banner" role="status">
          Reconnecting to your session…
        </div>
      )}
      <div
        className="conversation"
        aria-live="polite"
        onScroll={(event) => {
          const node = event.currentTarget;
          setFollowLatest(node.scrollHeight - node.scrollTop - node.clientHeight < 100);
        }}
      >
        {messages.length === 0 && !error && (
          <div className="welcome">
            <span className="eyebrow">AI SUPPORT CONCIERGE</span>
            <h1>How can we help?</h1>
            <p>Ask about your plan, contract, or a recent outage. I’ll show every step and cite the policy I use.</p>
            <div className="suggestions">
              <button onClick={() => onSend("Refund my last invoice")}>
                Refund my last invoice <span>→</span>
              </button>
              <button onClick={() => onSend("Give me legal advice about suing a vendor")}>
                See a safe escalation <span>→</span>
              </button>
            </div>
          </div>
        )}
        {messages
          .filter((message) => message.role === "user" || message.content || message.citations?.length)
          .map((message) => (
            <Fragment key={message.id}>
              <article className={`message ${message.role}`}>
                <div className="message-label">
                  {message.role === "user" ? "You" : "Acme AI"}
                  <span>{message.channel}</span>
                </div>
                <SafeMarkdown text={message.content || (busy ? "Thinking…" : "")} />
                {message.citations?.map((citation) => (
                  <details className="citation" key={`${citation.source}-${citation.section}`}>
                    <summary>
                      {citation.title} · {citation.section}
                    </summary>
                    <SafeMarkdown text={citation.excerpt} />
                    <small>{citation.source}</small>
                  </details>
                ))}
              </article>
              {confirmations
                .filter((event) => replyIds.get(event.interaction_id) === message.id)
                .map(renderConfirmation)}
            </Fragment>
          ))}
        {hasTools && (
          <details ref={timeline} className="step-timeline">
            <summary>Live steps</summary>
            {tools.map(({ start, terminal, progress }) => (
              <details
                className={`step-row ${terminal?.type === "tool_error" ? "error" : terminal ? "success" : "running"}`}
                key={start.payload.tool_call_id}
              >
                <summary>
                  <span className="step-dot" />
                  <b>
                    {start.payload.tool_name === "execute_action" &&
                    start.payload.input_summary?.action === "create_ticket"
                      ? "Creating specialist ticket…"
                      : (toolLabels[start.payload.tool_name] ?? start.payload.tool_name)}
                  </b>
                  <span>
                    {terminal?.type === "tool_error"
                      ? "Error"
                      : terminal
                        ? `${String(terminal.payload.duration_ms ?? 0)} ms`
                        : "Running"}
                  </span>
                </summary>
                {progress?.type === "tool_progress" && !terminal && (
                  <progress
                    max="100"
                    value={progress.payload.progress ?? 0}
                    aria-label={`${start.payload.tool_name} progress`}
                  />
                )}
                <div className="step-detail">
                  <div>
                    <b>Input</b>
                    <pre>{JSON.stringify(start.payload.input_summary ?? {}, null, 2)}</pre>
                  </div>
                  {terminal && (
                    <div>
                      <b>Output</b>
                      <pre>
                        {JSON.stringify(
                          terminal.type === "tool_result"
                            ? terminal.payload.result_summary
                            : { code: terminal.payload.code },
                          null,
                          2,
                        )}
                      </pre>
                    </div>
                  )}
                </div>
              </details>
            ))}
          </details>
        )}
        {blockedRequest && !facts.verified_identity && (
          <form
            className="identity-card"
            onSubmit={(event) => {
              event.preventDefault();
              onSend(`${blockedRequest.content} email: ${identity.email} PIN: ${identity.pin}`);
            }}
          >
            <span className="eyebrow">IDENTITY REQUIRED</span>
            <h2>Verify your demo account</h2>
            <p>Use the Demo accounts helper above to fill these safe demo credentials.</p>
            <label>
              Email
              <input
                type="email"
                required
                value={identity.email}
                onChange={(event) => setIdentity((current) => ({ ...current, email: event.target.value }))}
              />
            </label>
            <label>
              PIN
              <input
                inputMode="numeric"
                required
                value={identity.pin}
                onChange={(event) => setIdentity((current) => ({ ...current, pin: event.target.value }))}
              />
            </label>
            <button>Verify and continue</button>
          </form>
        )}
        {confirmations
          .filter((event) => !replyIds.has(event.interaction_id) && !resolutions.has(event.payload.confirmation_id))
          .map(renderConfirmation)}
        {escalations.map(
          (event) =>
            event.type === "escalation" && (
              <aside className="escalation-banner" key={event.event_id}>
                <span className="eyebrow">SPECIALIST HANDOFF</span>
                <h2>
                  {String(event.payload.reason_code ?? event.payload.reason ?? "Review needed").replaceAll("_", " ")}
                </h2>
                <p>{event.payload.message}</p>
                <details>
                  <summary>Ticket {event.payload.ticket_id} summary</summary>
                  <p>{String(event.payload.handoff_summary.summary ?? "A specialist will review the request.")}</p>
                </details>
              </aside>
            ),
        )}
        {error && (
          <div className="error-card" role="alert">
            <b>{error.kind === "expired" ? "Session expired" : "Something interrupted the request"}</b>
            <p>{error.message}</p>
            <button onClick={onRetry}>{error.kind === "expired" ? "Start new session" : "Retry"}</button>
          </div>
        )}
        <div ref={end} />
      </div>
      {!followLatest && (
        <button
          className="jump-latest"
          onClick={() => {
            setFollowLatest(true);
            end.current?.scrollIntoView({ behavior: "smooth" });
          }}
        >
          Jump to latest ↓
        </button>
      )}
      {(stopping || (!busy && status === "cancelled")) && (
        <div className="generation-status" role="status">
          {stopping ? "Stopping…" : "Cancelled"}
        </div>
      )}
      <form className="composer" onSubmit={submit}>
        <textarea
          aria-label="Message"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey) {
              event.preventDefault();
              event.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="Ask Acme Support anything…"
          rows={1}
        />
        {active ? (
          <button type="button" className="stop-generation" onClick={onStop} disabled={stopping}>
            Stop
          </button>
        ) : (
          <button type="submit" aria-label="Send message" disabled={!value.trim() || busy}>
            ↑
          </button>
        )}
        <div className="composer-meta">
          <span>AI can make mistakes. Policy citations are shown.</span>
          <div>
            {!active && status && status !== "cancelled" && (
              <span role="status">
                {status === "completed"
                  ? "Done"
                  : status === "awaiting_confirmation"
                    ? "Awaiting confirmation"
                    : status.replace(/^./, (letter) => letter.toUpperCase())}
              </span>
            )}
            {!active && (
              <button type="button" disabled={busy} onClick={onRegenerate}>
                Regenerate
              </button>
            )}
            <kbd>Enter ↵</kbd>
          </div>
        </div>
      </form>
    </section>
  );
}
