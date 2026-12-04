import { renderToStaticMarkup } from "react-dom/server";
import React from "react";
import { describe, expect, it } from "vitest";
import { Chat } from "../components/chat/chat";
import type { SupportEvent } from "../lib/events/types";

function event(type: string, sequence: number, payload: Record<string, unknown>): SupportEvent {
  return {
    schema_version: "1.0",
    event_id: `00000000-0000-4000-8000-${String(sequence).padStart(12, "0")}`,
    session_id: "10000000-0000-4000-8000-000000000001",
    interaction_id: "20000000-0000-4000-8000-000000000001",
    sequence,
    type,
    timestamp: "2026-01-01T00:00:00Z",
    channel: "chat",
    payload,
  } as SupportEvent;
}
const noop = () => undefined;

describe("Chat states", () => {
  it("renders streaming markdown as inert text, steps, confirmation, escalation, reconnect and friendly error", () => {
    const events = [
      event("tool_start", 1, {
        tool_call_id: "t1",
        tool_name: "verify_identity",
        input_summary: { identity: "pr***@example.test" },
      }),
      event("tool_progress", 2, { tool_call_id: "t1", tool_name: "verify_identity", progress: 50 }),
      event("confirmation_required", 3, {
        confirmation_id: "c1",
        action: "issue_refund",
        summary: "Confirm refund",
        expires_at: "2026-01-01T01:00:00Z",
      }),
      event("escalation", 4, {
        reason_code: "LOW_CONFIDENCE",
        message: "A specialist will review this request.",
        ticket_id: "ticket-1",
        handoff_summary: { summary: "Needs review" },
      }),
      event("tool_start", 5, {
        tool_call_id: "ticket-call",
        tool_name: "execute_action",
        input_summary: { action: "create_ticket" },
      }),
    ];
    const html = renderToStaticMarkup(
      <Chat
        messages={[{ id: "m1", role: "assistant", channel: "chat", content: "Hello <script>alert(1)</script>" }]}
        events={events}
        facts={{}}
        connection="reconnecting"
        error={{ kind: "network", message: "Connection lost safely." }}
        busy
        onSend={noop}
        onConfirm={noop}
        onStop={noop}
        onRegenerate={noop}
        onRetry={noop}
      />,
    );
    expect(html).toContain("Reconnecting to your session");
    expect(html).toContain("Verifying identity");
    expect(html).toContain("Confirm refund");
    expect(html).toContain("SPECIALIST HANDOFF");
    expect(html).toContain("Creating specialist ticket");
    expect(html).toContain("Connection lost safely");
    expect(html).toContain("&lt;script&gt;");
    expect(html).not.toContain("<script>");
  });
});
