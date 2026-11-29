"use client";
import { useMemo, useState } from "react";
import type { SupportEvent } from "@/lib/events/types";

export function ObservabilityDrawer({ events }: { events: SupportEvent[] }) {
  const [open, setOpen] = useState(false);
  const traces = events.filter((event) => event.type === "trace");
  const tools = events.filter((event) => event.type === "tool_result");
  const totals = useMemo(
    () =>
      traces.reduce(
        (acc, event) => ({
          latency: acc.latency + Number(event.payload.duration_ms ?? 0),
          cost: acc.cost + Number(event.payload.estimated_cost_usd ?? 0),
        }),
        { latency: 0, cost: 0 },
      ),
    [traces],
  );
  return (
    <aside className={`obs ${open ? "open" : ""}`}>
      <button className="obs-toggle" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span>⌁</span>
        {open ? "Close trace" : "Observe"}
      </button>
      {open && (
        <div className="obs-content">
          <div className="obs-heading">
            <span className="eyebrow">LIVE TRACE</span>
            <h2>Agent observability</h2>
            <p>Safe operational summaries only. No hidden reasoning.</p>
          </div>
          <div className="metrics">
            <div>
              <strong>{totals.latency}</strong>
              <span>Latency · ms</span>
            </div>
            <div>
              <strong>{tools.length}</strong>
              <span>Tools called</span>
            </div>
            <div>
              <strong>${totals.cost.toFixed(5)}</strong>
              <span>Est. cost</span>
            </div>
          </div>
          <div className="timeline">
            {events
              .filter((e) => ["step", "tool_result", "error", "escalation"].includes(e.type))
              .slice(-12)
              .map((event) => (
                <div className="timeline-item" key={event.event_id}>
                  <i />
                  <div>
                    <b>{String(event.payload.label ?? event.payload.tool_name ?? event.type)}</b>
                    <span>
                      {event.type} · #{event.sequence}
                    </span>
                  </div>
                </div>
              ))}
            {events.length === 0 && (
              <p className="empty">Run a request to inspect its retrieval, tools, timing, and estimated cost.</p>
            )}
          </div>
          <div className="estimate">Cost is an estimate based on the configured model price table.</div>
        </div>
      )}
    </aside>
  );
}
