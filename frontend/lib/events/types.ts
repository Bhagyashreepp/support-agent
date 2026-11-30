export type Channel = "chat" | "voice" | "system";
type Envelope<T extends string, P> = {
  schema_version: "1.0";
  event_id: string;
  session_id: string;
  interaction_id: string;
  sequence: number;
  type: T;
  timestamp: string;
  channel: Channel;
  payload: P & Record<string, unknown>;
};
export type SupportEvent =
  | Envelope<"session_started", { expires_at: string }>
  | Envelope<"message_created", { message_id: string; role: "user" | "assistant" }>
  | Envelope<
      "step",
      { step_id: string; label: string; status: "running" | "completed" | "error"; duration_ms?: number }
    >
  | Envelope<"token", { message_id: string; delta: string }>
  | Envelope<
      "tool_start" | "tool_progress" | "tool_result" | "tool_error",
      {
        tool_call_id: string;
        tool_name: string;
        status?: string;
        progress?: number;
        message?: string;
        input_summary?: Record<string, unknown>;
        result_summary?: Record<string, unknown>;
        duration_ms?: number;
        code?: string;
      }
    >
  | Envelope<
      "confirmation_required",
      {
        confirmation_id: string;
        action: "issue_refund" | "cancel_subscription" | "upgrade_plan" | "create_ticket" | "service_credit";
        summary: string;
        expires_at: string;
      }
    >
  | Envelope<"confirmation_resolved", { confirmation_id: string; decision: "confirmed" | "cancelled" | "expired" }>
  | Envelope<
      "citation",
      {
        message_id: string;
        policy_id: string;
        chunk_id: string;
        title: string;
        excerpt: string;
        source: string;
        score?: number;
      }
    >
  | Envelope<
      "escalation",
      {
        reason?: string;
        reason_code?: string;
        message: string;
        ticket_id: string;
        handoff_summary: Record<string, unknown>;
      }
    >
  | Envelope<"trace", { span: string; duration_ms?: number; attributes?: Record<string, unknown> }>
  | Envelope<"error", { code: string; message: string; retryable: boolean }>
  | Envelope<
      "done",
      {
        status: "completed" | "cancelled" | "failed" | "blocked" | "awaiting_confirmation";
        usage?: { input_tokens: number; output_tokens: number };
      }
    >
  | Envelope<"voice_session_started", { voice_session_id: string; format: string; sample_rate: number }>
  | Envelope<"voice_input_started" | "voice_input_stopped", { utterance_id: string }>
  | Envelope<
      "voice_transcript_partial" | "voice_transcript_final",
      { utterance_id: string; message_id: string; text: string; stt_latency_ms?: number }
    >
  | Envelope<
      "voice_response_started",
      { message_id: string; format: string; sample_rate: number; stt_latency_ms?: number }
    >
  | Envelope<
      "voice_audio_chunk",
      {
        message_id: string;
        chunk_sequence: number;
        duration_ms: number;
        byte_length: number;
        time_to_first_audio_ms?: number;
      }
    >
  | Envelope<
      "voice_response_interrupted",
      {
        message_id: string;
        reason: string;
        played_through_ms: number;
        truncated_content?: string;
        stt_latency_ms?: number;
        time_to_first_audio_ms?: number | null;
        interruption_count?: number;
      }
    >
  | Envelope<
      "voice_response_completed",
      {
        duration_ms: number;
        stt_latency_ms?: number;
        tts_latency_ms?: number;
        time_to_first_audio_ms?: number;
        interruption_count?: number;
      }
    >
  | Envelope<"voice_error", { code: string; message: string; fallback: "web_speech" | "text" }>
  | Envelope<"voice_heartbeat", { state: string; pong?: boolean }>;

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  channel: Channel;
  citations?: Array<{ title: string; section: string; excerpt: string; source: string }>;
}

export type ConnectionState = "connecting" | "online" | "reconnecting" | "offline" | "expired";

export interface SessionFacts {
  verified_identity?: boolean;
  customer_id?: string;
  tier?: string;
}
