import type { Message, SupportEvent } from "./types";

export interface ChatEventState {
  events: SupportEvent[];
  messages: Message[];
  seen: Set<string>;
  lastSequence: number;
  busy: boolean;
}

export function initialEventState(messages: Message[] = []): ChatEventState {
  return { events: [], messages, seen: new Set(), lastSequence: 0, busy: false };
}

export function reduceSupportEvent(state: ChatEventState, event: SupportEvent): ChatEventState {
  if (state.seen.has(event.event_id) || event.sequence <= state.lastSequence) return state;
  const next: ChatEventState = {
    ...state,
    events: [...state.events, event].slice(-500),
    messages: [...state.messages],
    seen: new Set(state.seen).add(event.event_id),
    lastSequence: event.sequence,
  };
  if (event.type === "token") {
    const index = next.messages.findIndex((message) => message.id === event.payload.message_id);
    if (index < 0)
      next.messages.push({
        id: event.payload.message_id,
        role: "assistant",
        channel: event.channel,
        content: event.payload.delta,
      });
    else
      next.messages[index] = { ...next.messages[index], content: next.messages[index].content + event.payload.delta };
  }
  if (event.type === "voice_transcript_final") {
    const index = next.messages.findIndex((message) => message.id === event.payload.message_id);
    if (index < 0)
      next.messages.push({
        id: event.payload.message_id,
        role: "user",
        channel: "voice",
        content: event.payload.text,
      });
  }
  if (event.type === "voice_response_interrupted" && event.payload.truncated_content !== undefined) {
    const index = next.messages.findIndex((message) => message.id === event.payload.message_id);
    if (index >= 0) next.messages[index] = { ...next.messages[index], content: `${event.payload.truncated_content} …` };
  }
  if (event.type === "citation") {
    const index = next.messages.findIndex((message) => message.id === event.payload.message_id);
    const citation = {
      title: event.payload.title,
      section: String(event.payload.section ?? "Policy"),
      excerpt: event.payload.excerpt,
      source: event.payload.source,
    };
    if (index < 0)
      next.messages.push({
        id: event.payload.message_id,
        role: "assistant",
        channel: event.channel,
        content: "",
        citations: [citation],
      });
    else if (
      !next.messages[index].citations?.some(
        (item) => item.source === citation.source && item.section === citation.section,
      )
    )
      next.messages[index] = {
        ...next.messages[index],
        citations: [...(next.messages[index].citations ?? []), citation],
      };
  }
  if (event.type === "done") next.busy = event.payload.status === "awaiting_confirmation";
  if (event.type === "confirmation_resolved") next.busy = true;
  if (event.type === "error") next.busy = false;
  return next;
}
