"use client";
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  ApiError,
  cancelInteraction,
  createSession,
  eventUrl,
  getSession,
  resolveConfirmation,
  sendMessage,
  type SessionCredentials,
} from "@/lib/api/client";
import { parseSupportEvent } from "@/lib/events/parser";
import { initialEventState, reduceSupportEvent, type ChatEventState } from "@/lib/events/reducer";
import type { ConnectionState, SessionFacts, SupportEvent } from "@/lib/events/types";

const eventNames = [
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
];
const STORAGE_KEY = "acme-support-session";
type FriendlyError = { message: string; kind: "network" | "rate_limit" | "timeout" | "expired" };

function friendlyError(error: unknown): FriendlyError {
  if (error instanceof ApiError && [401, 403, 410].includes(error.status))
    return { message: "This support session expired. Start a new session to continue.", kind: "expired" };
  if (error instanceof ApiError && error.status === 429)
    return { message: "Support is busy right now. Please wait a moment and retry.", kind: "rate_limit" };
  if (error instanceof DOMException && error.name === "AbortError")
    return { message: "The request timed out safely. Please retry.", kind: "timeout" };
  return { message: "We lost the connection. Your session is safe; retry when you’re online.", kind: "network" };
}

export function useSupportSession() {
  const [credentials, setCredentials] = useState<SessionCredentials | null>(null);
  const [state, setState] = useState<ChatEventState>(() => initialEventState());
  const [facts, setFacts] = useState<SessionFacts>({});
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [error, setError] = useState<FriendlyError | null>(null);
  const request = useRef<ReturnType<typeof sendMessage> | null>(null);
  const [lastPrompt, setLastPrompt] = useState("");
  const [stopping, setStopping] = useState(false);
  const reconnectAttempt = useRef(0);
  const generation = useRef(0);
  const starting = useRef(false);
  const initialized = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const sourceRef = useRef<EventSource | null>(null);
  const stateRef = useRef(state);
  useLayoutEffect(() => {
    stateRef.current = state;
  }, [state]);
  const consumeEvent = useCallback((event: SupportEvent) => {
    setState((current) => reduceSupportEvent(current, event));
  }, []);

  const beginSession = useCallback(async (fresh = false) => {
    setConnection("connecting");
    setError(null);
    let saved: SessionCredentials | null = null;
    if (!fresh) {
      try {
        saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null") as SessionCredentials | null;
      } catch {
        saved = null;
      }
    }
    const requested = new URL(window.location.href).searchParams.get("session");
    if (requested && saved?.session_id !== requested) saved = null;
    const next = saved ?? (await createSession());
    const snapshot = await getSession(next);
    if (fresh) {
      generation.current++;
      sourceRef.current?.close();
      request.current = null;
      setLastPrompt("");
    }
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    const url = new URL(window.location.href);
    url.searchParams.set("session", next.session_id);
    window.history.replaceState({}, "", url);
    setFacts(snapshot.facts);
    setStopping(false);
    // Reserve the saved positions of replies while replay restores their text and citations.
    setState(
      initialEventState(
        snapshot.messages.map((message) =>
          message.role === "assistant" ? { ...message, content: "", citations: undefined } : message,
        ),
      ),
    );
    setCredentials(next);
  }, []);

  useEffect(() => {
    if (initialized.current) return;
    initialized.current = true;
    void beginSession().catch((cause) => {
      const next = friendlyError(cause);
      setError(next);
      setConnection(next.kind === "expired" ? "expired" : "offline");
    });
  }, [beginSession]);

  useEffect(() => {
    if (!credentials) return;
    let closed = false;
    const connect = () => {
      if (closed) return;
      const source = new EventSource(eventUrl(credentials, stateRef.current.lastSequence));
      sourceRef.current = source;
      source.onopen = () => {
        reconnectAttempt.current = 0;
        setConnection("online");
      };
      const consume = (raw: MessageEvent<string>) => {
        const event = parseSupportEvent(raw.data);
        if (!event) return;
        consumeEvent(event);
        if (
          event.type === "tool_result" &&
          event.payload.tool_name === "verify_identity" &&
          event.payload.result_summary?.verified
        )
          setFacts((current) => ({
            ...current,
            verified_identity: true,
            customer_id: String(event.payload.result_summary?.customer_id ?? ""),
          }));
        if (event.type === "error")
          setError({ message: event.payload.message, kind: event.payload.code === "TIMEOUT" ? "timeout" : "network" });
      };
      eventNames.forEach((name) => source.addEventListener(name, consume as EventListener));
      source.onerror = () => {
        source.close();
        if (closed) return;
        setConnection("reconnecting");
        timer.current = setTimeout(connect, Math.min(8000, 500 * 2 ** reconnectAttempt.current++));
      };
    };
    connect();
    return () => {
      closed = true;
      sourceRef.current?.close();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [consumeEvent, credentials]);

  const submit = useCallback(
    async (content: string) => {
      if (!credentials || stateRef.current.busy || starting.current || !content.trim()) return;
      const submittedGeneration = generation.current;
      setError(null);
      setLastPrompt(content);
      setStopping(false);
      setState((current) => ({
        ...current,
        busy: true,
        messages: [...current.messages, { id: crypto.randomUUID(), role: "user", channel: "chat", content }],
      }));
      try {
        request.current = sendMessage(credentials, content);
        await request.current;
      } catch (cause) {
        if (generation.current !== submittedGeneration) return;
        const next = friendlyError(cause);
        setError(next);
        setState((current) => ({ ...current, busy: false }));
        if (next.kind === "expired") setConnection("expired");
      }
    },
    [credentials],
  );

  const confirm = useCallback(
    async (event: Extract<SupportEvent, { type: "confirmation_required" }>, decision: "confirm" | "cancel") => {
      if (!credentials) return;
      setError(null);
      try {
        await resolveConfirmation(credentials, event.interaction_id, event.payload.confirmation_id, decision);
      } catch (cause) {
        setError(friendlyError(cause));
      }
    },
    [credentials],
  );
  const stop = useCallback(async () => {
    if (!credentials || !request.current || stopping) return;
    const stoppedGeneration = generation.current;
    const pendingRequest = request.current;
    setStopping(true);
    try {
      const { interaction_id } = await pendingRequest;
      if (generation.current === stoppedGeneration && request.current === pendingRequest && stateRef.current.busy)
        await cancelInteraction(credentials, interaction_id);
    } catch (cause) {
      if (generation.current === stoppedGeneration && request.current === pendingRequest) {
        setStopping(false);
        setError(friendlyError(cause));
      }
    }
  }, [credentials, stopping]);
  const newChat = useCallback(async () => {
    if (starting.current) return;
    starting.current = true;
    try {
      await beginSession(true);
    } catch (cause) {
      setError(friendlyError(cause));
      setConnection(credentials ? "online" : "offline");
    } finally {
      starting.current = false;
    }
  }, [beginSession, credentials]);
  const retry = useCallback(() => {
    if (error?.kind === "expired") void newChat();
    else if (lastPrompt) void submit(lastPrompt);
    else void beginSession();
  }, [beginSession, error, lastPrompt, newChat, submit]);
  return {
    credentials,
    messages: state.messages,
    events: state.events,
    facts,
    connection,
    error,
    busy: state.busy,
    stopping: state.busy && stopping,
    submit,
    confirm,
    stop,
    retry,
    newChat,
    regenerate: () => submit(lastPrompt),
    consumeEvent,
  };
}
