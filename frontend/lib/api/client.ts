export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export interface SessionCredentials {
  session_id: string;
  session_token: string;
}
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public retryAfter?: number,
  ) {
    super(message);
  }
}
export interface SessionSnapshot {
  session_id: string;
  messages: Array<{ id: string; role: "user" | "assistant"; channel: "chat" | "voice" | "system"; content: string }>;
  facts: { verified_identity?: boolean; customer_id?: string; tier?: string };
  expires_at: string;
}
export interface TraceSummary {
  interaction_id: string;
  channel: string;
  created_at: string;
  status: string;
  final_answer: string;
  metrics: Record<string, unknown>;
  totals: { input_tokens: number; output_tokens: number; estimated_cost_usd: number };
  price_table: { label: string; version: string; date: string };
}
export interface TraceDetail extends TraceSummary {
  system_prompt: string;
  messages: Array<{ role: string; content: string }>;
  retrieved_chunks: Array<Record<string, unknown>>;
  tool_calls: Array<Record<string, unknown>>;
  guardrails: Record<string, unknown>;
  llm_calls: Array<{ model: string; input_tokens: number; output_tokens: number; estimated_cost_usd: number }>;
  breakers: BreakerSnapshot[];
}
export interface BreakerSnapshot {
  upstream: string;
  state: "closed" | "open" | "half_open";
  failures: number;
}
export interface TracePage {
  items: TraceSummary[];
  total: number;
  offset: number;
  limit: number;
  session_totals: { input_tokens: number; output_tokens: number; estimated_cost_usd: number };
  breakers: BreakerSnapshot[];
  chaos: { modes: string[]; tool: string | null };
}
export async function setChaos(
  credentials: SessionCredentials,
  mode: string,
  enabled = true,
  tool?: string,
): Promise<{ modes: string[]; tool: string | null; breakers: BreakerSnapshot[] }> {
  const response = await fetch(`${API}/api/v1/chaos`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${credentials.session_token}` },
    body: JSON.stringify({ session_id: credentials.session_id, mode, enabled, tool }),
  });
  return (await checked(response)).json() as Promise<{
    modes: string[];
    tool: string | null;
    breakers: BreakerSnapshot[];
  }>;
}
async function checked(response: Response): Promise<Response> {
  if (response.ok) return response;
  const retryAfter = Number(response.headers.get("Retry-After") ?? 0) || undefined;
  throw new ApiError(response.status, "The support service could not complete that request.", retryAfter);
}
export async function createSession(): Promise<SessionCredentials> {
  const response = await fetch(`${API}/api/v1/sessions`, { method: "POST" });
  return (await checked(response)).json() as Promise<SessionCredentials>;
}
export async function getSession(credentials: SessionCredentials): Promise<SessionSnapshot> {
  const response = await fetch(`${API}/api/v1/sessions/${credentials.session_id}`, {
    headers: { Authorization: `Bearer ${credentials.session_token}` },
  });
  return (await checked(response)).json() as Promise<SessionSnapshot>;
}
export async function sendMessage(
  credentials: SessionCredentials,
  content: string,
): Promise<{ interaction_id: string }> {
  const response = await fetch(`${API}/api/v1/sessions/${credentials.session_id}/messages`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${credentials.session_token}` },
    body: JSON.stringify({ content, channel: "chat" }),
  });
  return (await checked(response)).json() as Promise<{ interaction_id: string }>;
}
export function eventUrl(credentials: SessionCredentials, after = 0): string {
  return `${API}/api/v1/sessions/${credentials.session_id}/events?token=${encodeURIComponent(credentials.session_token)}&after=${after}`;
}
export async function resolveConfirmation(
  credentials: SessionCredentials,
  interactionId: string,
  confirmationId: string,
  decision: "confirm" | "cancel",
): Promise<void> {
  const response = await fetch(
    `${API}/api/v1/sessions/${credentials.session_id}/interactions/${interactionId}/confirmation`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json", Authorization: `Bearer ${credentials.session_token}` },
      body: JSON.stringify({ confirmation_id: confirmationId, decision }),
    },
  );
  await checked(response);
}
export async function cancelInteraction(credentials: SessionCredentials, interactionId: string): Promise<void> {
  await checked(
    await fetch(`${API}/api/v1/sessions/${credentials.session_id}/interactions/${interactionId}/cancel`, {
      method: "POST",
      headers: { Authorization: `Bearer ${credentials.session_token}` },
    }),
  );
}
export async function getTraces(credentials: SessionCredentials, offset = 0, limit = 50): Promise<TracePage> {
  const response = await fetch(
    `${API}/api/v1/sessions/${credentials.session_id}/traces?offset=${offset}&limit=${limit}`,
    { headers: { Authorization: `Bearer ${credentials.session_token}` } },
  );
  return (await checked(response)).json() as Promise<TracePage>;
}
export async function getTrace(credentials: SessionCredentials, interactionId: string): Promise<TraceDetail> {
  const response = await fetch(`${API}/api/v1/sessions/${credentials.session_id}/traces/${interactionId}`, {
    headers: { Authorization: `Bearer ${credentials.session_token}` },
  });
  return (await checked(response)).json() as Promise<TraceDetail>;
}
