import type { SupportEvent } from "./types";

const supported = new Set([
  "session_started",
  "message_created",
  "step",
  "token",
  "tool_start",
  "tool_progress",
  "tool_result",
  "tool_error",
  "confirmation_required",
  "confirmation_resolved",
  "citation",
  "escalation",
  "trace",
  "error",
  "done",
  "voice_session_started",
  "voice_input_started",
  "voice_input_stopped",
  "voice_transcript_partial",
  "voice_transcript_final",
  "voice_response_started",
  "voice_audio_chunk",
  "voice_response_interrupted",
  "voice_response_completed",
  "voice_error",
  "voice_heartbeat",
]);

export function parseSupportEvent(raw: string): SupportEvent | null {
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!value || typeof value !== "object") return null;
  const event = value as Record<string, unknown>;
  if (
    event.schema_version !== "1.0" ||
    typeof event.event_id !== "string" ||
    typeof event.session_id !== "string" ||
    typeof event.interaction_id !== "string" ||
    typeof event.sequence !== "number" ||
    typeof event.type !== "string" ||
    !supported.has(event.type) ||
    !event.payload ||
    typeof event.payload !== "object"
  )
    return null;
  return event as SupportEvent;
}
