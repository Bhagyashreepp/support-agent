"use client";
import { FormEvent, useEffect, useRef, useState } from "react";
import type { Message, SupportEvent } from "@/lib/events/types";

export function Chat({
  messages,
  events,
  busy,
  onSend,
  onConfirm,
  onStop,
  onRegenerate,
}: {
  messages: Message[];
  events: SupportEvent[];
  busy: boolean;
  onSend: (text: string) => void;
  onConfirm: (event: Extract<SupportEvent, { type: "confirmation_required" }>, decision: "confirm" | "cancel") => void;
  onStop: () => void;
  onRegenerate: () => void;
}) {
  const [value, setValue] = useState("");
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => end.current?.scrollIntoView({ behavior: "smooth" }), [messages, events]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = value.trim();
    if (text) {
      onSend(text);
      setValue("");
    }
  };
  const active = events.filter((event) => ["step", "tool_start", "tool_result"].includes(event.type)).slice(-5);
  const confirmations = events.filter(
    (event): event is Extract<SupportEvent, { type: "confirmation_required" }> =>
      event.type === "confirmation_required",
  );
  return (
    <section className="chat-panel" aria-label="Support conversation">
      <div className="conversation" aria-live="polite">
        {messages.length === 0 && (
          <div className="welcome">
            <span className="eyebrow">AI SUPPORT CONCIERGE</span>
            <h1>How can we help?</h1>
            <p>Ask about your plan, contract, or a recent outage. I’ll show every step and cite the policy I use.</p>
            <div className="suggestions">
              <button onClick={() => onSend("Can I get a service credit for a three-hour outage?")}>
                Service credit eligibility <span>→</span>
              </button>
              <button onClick={() => onSend("What support does the Enterprise tier include?")}>
                Compare support tiers <span>→</span>
              </button>
            </div>
          </div>
        )}
        {messages.map((message) => (
          <article className={`message ${message.role}`} key={message.id}>
            <div className="message-label">
              {message.role === "user" ? "You" : "Acme AI"}
              <span>{message.channel}</span>
            </div>
            <p>{message.content}</p>
            {message.citations?.map((citation, index) => (
              <details className="citation" key={index}>
                <summary>Policy source · {citation.title}</summary>
                <p>{citation.excerpt}</p>
                <small>{citation.source}</small>
              </details>
            ))}
          </article>
        ))}
        {busy && (
          <div className="progress-card">
            <div className="pulse" />
            <div>
              {active.map((event) => (
                <div className="progress-row" key={event.event_id}>
                  <span>{event.type.startsWith("tool") ? "◇" : "✓"}</span>
                  {String(event.payload.label ?? event.payload.tool_name ?? "Working")}
                </div>
              ))}
            </div>
          </div>
        )}
        {confirmations.slice(-1).map((event) => (
          <article className="progress-card" key={event.event_id}>
            <div>
              <b>Confirmation required</b>
              <p>{event.payload.summary}</p>
            </div>
            <button onClick={() => onConfirm(event, "confirm")}>Confirm</button>
            <button onClick={() => onConfirm(event, "cancel")}>Cancel</button>
          </article>
        ))}
        <div ref={end} />
      </div>
      <form className="composer" onSubmit={submit}>
        <textarea
          aria-label="Message"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          placeholder="Ask Acme Support anything…"
          rows={1}
        />
        <button aria-label="Send message" disabled={!value.trim() || busy}>
          ↑
        </button>
        <div className="composer-meta">
          <span>AI can make mistakes. Policy citations are shown.</span>
          {busy ? (
            <button type="button" onClick={onStop}>
              Stop
            </button>
          ) : (
            <button type="button" onClick={onRegenerate}>
              Regenerate
            </button>
          )}
          <kbd>Enter ↵</kbd>
        </div>
      </form>
    </section>
  );
}
