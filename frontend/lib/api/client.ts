const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export interface SessionCredentials {
  session_id: string;
  session_token: string;
}
export async function createSession(): Promise<SessionCredentials> {
  const response = await fetch(`${API}/api/v1/sessions`, { method: "POST" });
  if (!response.ok) throw new Error("Could not start a support session");
  return response.json() as Promise<SessionCredentials>;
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
  if (!response.ok) throw new Error("Message could not be sent");
  return response.json() as Promise<{ interaction_id: string }>;
}
export function eventUrl(credentials: SessionCredentials, after = 0): string {
  return `${API}/api/v1/sessions/${credentials.session_id}/events?token=${encodeURIComponent(credentials.session_token)}&after=${after}`;
}
