"use client";
import { useEffect, useRef, useState } from "react";
import type { SessionCredentials } from "@/lib/api/client";

const WS = process.env.NEXT_PUBLIC_WS_URL ?? "ws://localhost:8000";
export function VoiceControl({ credentials }: { credentials: SessionCredentials | null }) {
  const [recording, setRecording] = useState(false);
  const [level, setLevel] = useState(0);
  const [transcript, setTranscript] = useState("");
  const socket = useRef<WebSocket | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const utterance = useRef(crypto.randomUUID());
  useEffect(
    () => () => {
      socket.current?.close();
      recorder.current?.stop();
    },
    [],
  );
  const toggle = async () => {
    if (recording) {
      recorder.current?.stop();
      socket.current?.send(JSON.stringify({ type: "stop_utterance", utterance_id: utterance.current }));
      setRecording(false);
      return;
    }
    if (!credentials) return;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ws = new WebSocket(
        `${WS}/api/v1/sessions/${credentials.session_id}/voice?token=${encodeURIComponent(credentials.session_token)}`,
      );
      ws.binaryType = "arraybuffer";
      socket.current = ws;
      ws.onmessage = (event) => {
        if (typeof event.data === "string") {
          const data = JSON.parse(event.data) as { type: string; payload: Record<string, unknown> };
          if (data.type.includes("transcript")) setTranscript(String(data.payload.text ?? ""));
        } else {
          setLevel(Math.random() * 0.8 + 0.2);
          setTimeout(() => setLevel(0), 80);
        }
      };
      ws.onopen = () => {
        const media = new MediaRecorder(stream);
        recorder.current = media;
        media.ondataavailable = (e) => {
          if (e.data.size && ws.readyState === WebSocket.OPEN) e.data.arrayBuffer().then((buffer) => ws.send(buffer));
          setLevel(Math.random());
        };
        media.start(120);
        setRecording(true);
      };
    } catch {
      setTranscript("Microphone unavailable — chat is still ready.");
    }
  };
  return (
    <div className="voice-wrap">
      <button
        className={`voice-button ${recording ? "recording" : ""}`}
        onClick={() => void toggle()}
        aria-pressed={recording}
        title="Toggle live voice"
      >
        <span className="mic">{recording ? "■" : "●"}</span>
        {recording ? "Stop" : "Voice"}
        <span className="wave" aria-hidden>
          {[0.3, 0.6, 0.9, 0.5].map((n, i) => (
            <i key={i} style={{ height: `${8 + n * level * 18}px` }} />
          ))}
        </span>
      </button>
      {transcript && <div className="voice-transcript">{transcript}</div>}
    </div>
  );
}
