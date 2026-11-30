"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  cancelInteraction,
  createSession,
  eventUrl,
  resolveConfirmation,
  sendMessage,
  type SessionCredentials,
} from "@/lib/api/client";
import type { Message, SupportEvent } from "@/lib/events/types";

const eventNames = [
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
];
export function useSupportSession() {
  const [credentials, setCredentials] = useState<SessionCredentials | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [events, setEvents] = useState<SupportEvent[]>([]);
  const [status, setStatus] = useState("Connecting securely…");
  const [busy, setBusy] = useState(false);
  const seen = useRef(new Set<string>());
  const [interactionId, setInteractionId] = useState<string | null>(null);
  const [lastPrompt, setLastPrompt] = useState("");
  useEffect(() => {
    void (async () => {
      const saved = sessionStorage.getItem("acme-session");
      const next = saved ? (JSON.parse(saved) as SessionCredentials) : await createSession();
      sessionStorage.setItem("acme-session", JSON.stringify(next));
      setCredentials(next);
    })().catch(() => setStatus("Could not connect"));
  }, []);
  useEffect(() => {
    if (!credentials) return;
    const source = new EventSource(eventUrl(credentials));
    source.onopen = () => setStatus("Online · Mock mode");
    source.onerror = () => setStatus("Reconnecting…");
    const consume = (raw: MessageEvent<string>) => {
      const event = JSON.parse(raw.data) as SupportEvent;
      if (seen.current.has(event.event_id)) return;
      seen.current.add(event.event_id);
      setEvents((old) => [...old.slice(-199), event]);
      if (event.type === "token") {
        const id = String(event.payload.message_id);
        const delta = String(event.payload.delta);
        setMessages((old) => {
          const index = old.findIndex((message) => message.id === id);
          if (index < 0) return [...old, { id, role: "assistant", channel: event.channel, content: delta }];
          const copy = [...old];
          copy[index] = { ...copy[index], content: copy[index].content + delta };
          return copy;
        });
      }
      if (event.type === "citation") {
        const id = String(event.payload.message_id);
        setMessages((old) =>
          old.map((message) =>
            message.id === id
              ? {
                  ...message,
                  citations: [
                    ...(message.citations ?? []),
                    {
                      title: String(event.payload.title),
                      excerpt: String(event.payload.excerpt),
                      source: String(event.payload.source),
                    },
                  ],
                }
              : message,
          ),
        );
      }
      if (event.type === "escalation")
        setMessages((old) => [
          ...old,
          { id: event.event_id, role: "assistant", channel: event.channel, content: String(event.payload.message) },
        ]);
      if (event.type === "done" && event.payload.status !== "awaiting_confirmation") setBusy(false);
    };
    eventNames.forEach((name) => source.addEventListener(name, consume as EventListener));
    return () => source.close();
  }, [credentials]);
  const submit = useCallback(
    async (content: string) => {
      if (!credentials || busy) return;
      setMessages((old) => [...old, { id: crypto.randomUUID(), role: "user", channel: "chat", content }]);
      setBusy(true);
      try {
        setLastPrompt(content);
        const result = await sendMessage(credentials, content);
        setInteractionId(result.interaction_id);
      } catch {
        setBusy(false);
        setStatus("Send failed · Try again");
      }
    },
    [credentials, busy],
  );
  const confirm = useCallback(
    async (event: Extract<SupportEvent, { type: "confirmation_required" }>, decision: "confirm" | "cancel") => {
      if (!credentials) return;
      await resolveConfirmation(credentials, event.interaction_id, event.payload.confirmation_id, decision);
    },
    [credentials],
  );
  const stop = useCallback(async () => {
    if (credentials && interactionId) await cancelInteraction(credentials, interactionId);
  }, [credentials, interactionId]);
  return { credentials, messages, events, status, busy, submit, confirm, stop, regenerate: () => submit(lastPrompt) };
}
