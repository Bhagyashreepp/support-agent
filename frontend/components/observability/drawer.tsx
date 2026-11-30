"use client";
import React from "react";
import { useEffect, useState } from "react";
import { getTrace, getTraces, type SessionCredentials, type TraceDetail, type TracePage } from "../../lib/api/client";
import type { SupportEvent } from "../../lib/events/types";

const tabs = ["Trace", "Latency", "Tokens & Cost", "Voice"] as const;
type Tab = (typeof tabs)[number];

export function ObservabilityDrawer({
  events,
  credentials,
}: {
  events: SupportEvent[];
  credentials: SessionCredentials | null;
}) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<Tab>("Trace");
  const [page, setPage] = useState<TracePage | null>(null);
  const [detail, setDetail] = useState<TraceDetail | null>(null);
  const refreshKey = events.filter((event) => event.type === "trace" || event.type === "done").length;
  useEffect(() => {
    const keyboard = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.shiftKey && event.key.toLowerCase() === "o") {
        event.preventDefault();
        setOpen((value) => !value);
      }
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", keyboard);
    return () => window.removeEventListener("keydown", keyboard);
  }, []);
  useEffect(() => {
    if (!open || !credentials) return;
    void getTraces(credentials).then(async (next) => {
      setPage(next);
      const selected = detail?.interaction_id ?? next.items[0]?.interaction_id;
      if (selected) setDetail(await getTrace(credentials, selected));
    });
  }, [open, credentials, refreshKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const select = async (id: string) => {
    if (credentials) setDetail(await getTrace(credentials, id));
  };
  const metrics = detail?.metrics ?? {};
  const tools = detail?.tool_calls ?? [];
  const resilienceSpans = events.filter(
    (event) => event.type === "trace" && event.payload.span === "upstream_resilience",
  );
  return (
    <aside className={`obs ${open ? "open" : ""}`} aria-label="Observability drawer">
      <button
        className="obs-toggle"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        aria-keyshortcuts="Control+Shift+O Meta+Shift+O"
      >
        <span>⌁</span>
        {open ? "Close observability" : "Observe"}
      </button>
      {open && (
        <div className="obs-content">
          <div className="obs-heading">
            <span className="eyebrow">SAFE TRACE</span>
            <h2>Agent observability</h2>
            <p>Redacted operational evidence. No hidden reasoning.</p>
          </div>
          <label className="turn-select">
            Turn
            <select
              aria-label="Select turn"
              value={detail?.interaction_id ?? ""}
              onChange={(event) => void select(event.target.value)}
            >
              {page?.items.map((item) => (
                <option key={item.interaction_id} value={item.interaction_id}>
                  {item.channel} · {item.status} · {item.interaction_id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
          <div className="obs-tabs" role="tablist">
            {tabs.map((name) => (
              <button key={name} role="tab" aria-selected={tab === name} onClick={() => setTab(name)}>
                {name}
              </button>
            ))}
          </div>
          {!detail && <p className="empty">Run a chat or voice request to inspect its trace.</p>}
          <section className="resilience-status" aria-label="Upstream resilience">
            <h3>Circuit breakers</h3>
            {(page?.breakers ?? []).map((breaker) => (
              <span className={`breaker ${breaker.state}`} key={breaker.upstream}>
                {breaker.upstream}: {breaker.state}
              </span>
            ))}
            {resilienceSpans.slice(-6).map((event) => (
              <pre className="chaos-span" key={event.event_id}>
                CHAOS / {String((event.payload.attributes as Record<string, unknown> | undefined)?.upstream)} /{" "}
                {String((event.payload.attributes as Record<string, unknown> | undefined)?.outcome)}
              </pre>
            ))}
          </section>
          {detail && tab === "Trace" && (
            <div className="trace-sections">
              <section>
                <h3>System prompt</h3>
                <pre>{detail.system_prompt}</pre>
              </section>
              <section>
                <h3>Messages sent</h3>
                {detail.messages.map((message, index) => (
                  <pre key={index}>
                    <b>{message.role}</b> {message.content}
                  </pre>
                ))}
              </section>
              <section>
                <h3>Retrieved chunks with scores</h3>
                {detail.retrieved_chunks.map((chunk, index) => (
                  <pre key={index}>
                    {String(chunk.title ?? chunk.policy_id ?? "Chunk")} · score{" "}
                    {String(chunk.score ?? chunk.relevance ?? "—")}\n{String(chunk.excerpt ?? "")}
                  </pre>
                ))}
              </section>
              <section>
                <h3>Tools and results</h3>
                {tools.map((tool, index) => (
                  <pre key={index}>
                    {String(tool.name)} · {String(tool.duration_ms)} ms\n{JSON.stringify(tool.result, null, 2)}
                  </pre>
                ))}
              </section>
              <section>
                <h3>Guardrails</h3>
                <pre>{JSON.stringify(detail.guardrails, null, 2)}</pre>
              </section>
              <section>
                <h3>Final answer</h3>
                <pre>{detail.final_answer}</pre>
              </section>
            </div>
          )}
          {detail && tab === "Latency" && (
            <div className="latency-bars">
              {Object.entries(metrics)
                .filter(([, value]) => typeof value === "number")
                .map(([name, value]) => (
                  <div key={name}>
                    <span>{name.replaceAll("_", " ")}</span>
                    <i style={{ width: `${Math.min(100, Number(value) / 10)}%` }} />
                    <b>{String(value)} ms</b>
                  </div>
                ))}
              {tools.map((tool, index) => (
                <div key={index}>
                  <span>{String(tool.name)}</span>
                  <i style={{ width: `${Math.min(100, Number(tool.duration_ms) / 10)}%` }} />
                  <b>{String(tool.duration_ms)} ms</b>
                </div>
              ))}
            </div>
          )}
          {detail && tab === "Tokens & Cost" && (
            <div className="trace-sections">
              <section>
                <h3>Per LLM call</h3>
                {detail.llm_calls.map((call, index) => (
                  <pre key={index}>
                    {call.model}: {call.input_tokens} in / {call.output_tokens} out · $
                    {Number(call.estimated_cost_usd).toFixed(8)}
                  </pre>
                ))}
              </section>
              <section>
                <h3>Selected turn</h3>
                <p>
                  {detail.totals.input_tokens} in / {detail.totals.output_tokens} out · $
                  {Number(detail.totals.estimated_cost_usd).toFixed(8)}
                </p>
              </section>
              <section>
                <h3>Session totals</h3>
                <p>
                  {page?.session_totals.input_tokens ?? 0} in / {page?.session_totals.output_tokens ?? 0} out · $
                  {Number(page?.session_totals.estimated_cost_usd ?? 0).toFixed(8)}
                </p>
                <small>
                  estimate · table {detail.price_table.version} · {detail.price_table.date}
                </small>
              </section>
            </div>
          )}
          {detail && tab === "Voice" && (
            <div className="trace-sections">
              <section>
                <h3>Voice metrics</h3>
                <p>STT: {String(metrics.stt_latency_ms ?? "—")} ms</p>
                <p>First audio: {String(metrics.time_to_first_audio_ms ?? "—")} ms</p>
                <p>TTS: {String(metrics.tts_latency_ms ?? "—")} ms</p>
                <p>Interruptions: {String(metrics.interruption_count ?? 0)}</p>
              </section>
            </div>
          )}
        </div>
      )}
    </aside>
  );
}
