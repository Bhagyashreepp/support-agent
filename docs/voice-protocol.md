# Voice WebSocket protocol

Phase 5 uses the browser WebSocket pipeline at
`WS /api/v1/sessions/{session_id}/voice`. The client sends
`{"type":"auth","token":"signed session token","after":0}` as its first frame; credentials never appear in the URL
or request logs. It deliberately does not use a provider realtime API, WebRTC, or a second conversation session. The
signed token authorizes the same session used by `POST /api/v1/sessions/{id}/messages` and SSE.

## Transport and limits

- JSON text frames are controls or canonical `SupportEvent` envelopes. Binary frames are mono PCM signed 16-bit
  little-endian audio at 16 kHz.
- Client input frames are limited by `VOICE_MAX_FRAME_BYTES` (64 KB by default); an utterance is limited by
  `VOICE_MAX_UTTERANCE_BYTES` and `VOICE_MAX_UTTERANCE_SECONDS` (two minutes by default). Inactive connections close
  after `VOICE_IDLE_TIMEOUT_SECONDS`, and `VOICE_RATE_LIMIT_PER_MINUTE` bounds control and audio frames per connection.
  Oversize or excessive input receives a safe `voice_error`.
- Raw audio is never written to messages, events, traces, or storage. `voice_audio_chunk` persists only byte length,
  duration, message ID, and chunk sequence. Binary output cannot be replayed; reconnect continues with future audio.
- Every stored JSON event has the canonical session sequence. Reconnect supplies `after`; events with larger sequences
  replay before `voice_session_started`. Clients deduplicate by event ID and sequence.
- The server emits `voice_heartbeat` every 15 seconds. A client may send `{"type":"ping"}` for an immediate pong event.

## Client controls

```json
{"type":"speech_start","utterance_id":"uuid","played_through_ms":120}
{"type":"speech_end","utterance_id":"uuid"}
{"type":"interrupt","played_through_ms":120}
{"type":"end_voice"}
```

`speech_start` is also the barge-in signal. When a response is thinking or speaking, the server cancels the in-flight
agent/tool/TTS task, advances the generation fence so late frames are ignored, emits `voice_response_interrupted`, and
then begins the new utterance. `played_through_ms` is measured by the browser playback clock. The persisted assistant
message is truncated from generated audio timing and marked interrupted. Destructive tools still require the normal
`confirmation_required` card. A card click is always explicit; a spoken confirmation is accepted only after the agent's
confirmation prompt has completed. Barge-in or echo while that prompt is playing cannot confirm an action.

The development simulator may add `scripted_transcript` to `speech_end`. It is honored by deterministic mock STT only;
real providers transcribe the audio.
Browser speech recognition sends its final text as `browser_transcript` on `speech_end`. The server validates it and passes it to the normal voice turn handler independently of the server STT circuit. In mock mode, live audio without a transcript prompts the client to use browser speech.

## Server event order

The normal sequence is:

1. `voice_session_started` (`idle`)
2. `voice_input_started` (`listening`)
3. zero or more `voice_transcript_partial`
4. `voice_input_stopped`, then `voice_transcript_final` (`thinking`)
5. the same `step`, tool, citation, confirmation/escalation, token, and `done` events used by chat
6. `voice_response_started` (`speaking`)
7. repeating `voice_audio_chunk` JSON metadata immediately followed by its binary PCM frame
8. `voice_response_completed` (`idle`)

STT/TTS failures emit `voice_error` with `fallback=web_speech`; browser recognition/synthesis is second choice and text
chat is third. The mock `stt_failure` and `tts_failure` injection values exercise these paths. STT and TTS each have an
independent closed/open/half-open circuit-breaker hook.

## Provider selection

`VOICE_PROVIDER=auto` uses deterministic mock STT/TTS whenever `MOCK_LLM=true`, requiring no keys. With
`MOCK_LLM=false` and `OPENAI_API_KEY` configured it uses `OPENAI_STT_MODEL=gpt-4o-mini-transcribe` and
`OPENAI_TTS_MODEL=gpt-4o-mini-tts`, returning 16 kHz-compatible PCM to the browser. `VOICE_PROVIDER=openai` selects the
real providers explicitly. OpenAI transcription finalizes at utterance end; deterministic mock STT emits live partials.

## Stable errors

Errors include `invalid_control`, `unsupported_control`, `frame_too_large`, `utterance_too_large`,
`utterance_too_long`, `idle_timeout`, `rate_limited`, `empty_utterance`, `stt_unavailable`, and `tts_unavailable`. They
contain safe messages and a `web_speech` or `text` hint, never a provider stack trace.
