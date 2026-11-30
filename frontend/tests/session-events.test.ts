import { describe, expect, it } from "vitest";
import { parseSupportEvent } from "../lib/events/parser";
import { initialEventState, reduceSupportEvent } from "../lib/events/reducer";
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

describe("SSE parsing and event reduction", () => {
  it("ignores malformed and unsupported schema versions safely", () => {
    expect(parseSupportEvent("not json")).toBeNull();
    expect(
      parseSupportEvent(JSON.stringify({ ...event("done", 1, { status: "completed" }), schema_version: "2.0" })),
    ).toBeNull();
  });
  it("streams tokens, attaches early citations, and deduplicates replayed sequences", () => {
    const citation = event("citation", 1, {
      message_id: "m1",
      title: "Refund Policy",
      section: "Eligibility",
      excerpt: "A sufficiently long policy excerpt.",
      source: "refunds.md",
    });
    const token = event("token", 2, { message_id: "m1", delta: "Refund allowed." });
    let state = reduceSupportEvent(initialEventState(), citation);
    state = reduceSupportEvent(state, token);
    state = reduceSupportEvent(state, token);
    expect(state.messages[0].content).toBe("Refund allowed.");
    expect(state.messages[0].citations?.[0].section).toBe("Eligibility");
    expect(state.events).toHaveLength(2);
    expect(state.lastSequence).toBe(2);
  });
  it("retains awaiting-confirmation state across a replay", () => {
    const done = event("done", 3, { status: "awaiting_confirmation" });
    const state = reduceSupportEvent(initialEventState(), done);
    expect(state.busy).toBe(true);
    expect(reduceSupportEvent(state, done)).toBe(state);
  });
  it("supports sequence cursors used by reconnect backoff", () => {
    let state = initialEventState();
    state = reduceSupportEvent(
      state,
      event("step", 8, { step_id: "retrieve", label: "Retrieving", status: "running" }),
    );
    expect(state.lastSequence).toBe(8);
    expect(reduceSupportEvent(state, event("step", 7, { step_id: "old", label: "Old", status: "completed" }))).toBe(
      state,
    );
  });
});
