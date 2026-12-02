"use client";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { SessionCredentials } from "@/lib/api/client";
import { parseSupportEvent } from "@/lib/events/parser";
import type { Message, SupportEvent } from "@/lib/events/types";
import { PcmPlaybackQueue } from "@/lib/voice/playback";
import { voiceStateReducer } from "@/lib/voice/state";
import { VoiceActivityDetector } from "@/lib/voice/vad";

type SpeechRecognitionEventLike = Event & {
  results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }>;
};
type Recognition = EventTarget & {
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
};
type RecognitionConstructor = new () => Recognition;

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export function useVoiceSession(
  credentials: SessionCredentials | null,
  messages: Message[],
  onEvent: (event: SupportEvent) => void,
) {
  const [state, dispatch] = useReducer(voiceStateReducer, "idle");
  const [enabled, setEnabled] = useState(false);
  const [muted, setMuted] = useState(false);
  const [fallback, setFallback] = useState(false);
  const [partial, setPartial] = useState("");
  const [notice, setNotice] = useState("");
  const [micLevel, setMicLevel] = useState(0);
  const [outputLevel, setOutputLevel] = useState(0);
  const socket = useRef<WebSocket>();
  const stream = useRef<MediaStream>();
  const context = useRef<AudioContext>();
  const playback = useRef<PcmPlaybackQueue>();
  const recognition = useRef<Recognition>();
  const reconnect = useRef<ReturnType<typeof setTimeout>>();
  const reconnectAttempt = useRef(0);
  const lastSequence = useRef(0);
  const latestAssistant = useRef("");
  const activeUtterance = useRef<string>();
  const vad = useRef(
    new VoiceActivityDetector({ startThreshold: 0.025, endThreshold: 0.012, startFrames: 3, endFrames: 20 }),
  );

  const send = useCallback((value: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(value));
  }, []);

  const webSpeech = useCallback(() => {
    const speechWindow = window as typeof window & {
      SpeechRecognition?: RecognitionConstructor;
      webkitSpeechRecognition?: RecognitionConstructor;
    };
    const Constructor = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
    if (!Constructor) {
      setNotice("Speech recognition is unavailable. Continue in text chat.");
      setEnabled(false);
      return;
    }
    setFallback(true);
    const instance = new Constructor();
    instance.continuous = true;
    instance.interimResults = true;
    instance.onresult = (event) => {
      let interim = "";
      for (let index = 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (result.isFinal) {
          const utteranceId = crypto.randomUUID();
          send({ type: "speech_start", utterance_id: utteranceId });
          send({ type: "speech_end", utterance_id: utteranceId, scripted_transcript: result[0].transcript });
          dispatch({ type: "THINK" });
        } else interim += result[0].transcript;
      }
      setPartial(interim);
    };
    instance.onerror = () => setNotice("Browser speech recognition failed. Continue in text chat.");
    instance.onend = () => {
      if (enabled && fallback) instance.start();
    };
    recognition.current = instance;
    instance.start();
    setNotice("Using browser speech fallback.");
  }, [enabled, fallback, send]);

  const connect = useCallback(() => {
    if (!credentials || !enabled) return;
    const base = (process.env.NEXT_PUBLIC_WS_URL || API.replace(/^http/, "ws")).replace(/\/$/, "");
    const ws = new WebSocket(`${base}/api/v1/sessions/${credentials.session_id}/voice`);
    ws.binaryType = "arraybuffer";
    socket.current = ws;
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "auth", token: credentials.session_token, after: lastSequence.current }));
      reconnectAttempt.current = 0;
      setNotice("");
    };
    ws.onmessage = (raw) => {
      if (raw.data instanceof ArrayBuffer) {
        playback.current?.enqueue(raw.data);
        setOutputLevel(0.7);
        window.setTimeout(() => setOutputLevel(0.15), 100);
        return;
      }
      const event = parseSupportEvent(String(raw.data));
      if (!event) return;
      lastSequence.current = Math.max(lastSequence.current, event.sequence);
      onEvent(event);
      if (event.type === "voice_transcript_partial") setPartial(event.payload.text);
      if (event.type === "voice_transcript_final") {
        setPartial("");
        dispatch({ type: "THINK" });
      }
      if (event.type === "voice_response_started") dispatch({ type: "SPEAK" });
      if (event.type === "voice_response_completed") dispatch({ type: "IDLE" });
      if (event.type === "voice_response_interrupted") {
        playback.current?.flush();
        dispatch({ type: "INTERRUPT" });
      }
      if (event.type === "voice_error") {
        setNotice(event.payload.message);
        if (event.payload.fallback === "web_speech") webSpeech();
      }
    };
    ws.onclose = (event) => {
      if (!enabled || event.code === 1000) return;
      setNotice("Voice connection lost. Reconnecting…");
      reconnect.current = setTimeout(connect, Math.min(8000, 500 * 2 ** reconnectAttempt.current++));
    };
  }, [credentials, enabled, onEvent, webSpeech]);

  const startCapture = useCallback(async () => {
    if (!window.isSecureContext && location.hostname !== "localhost") throw new Error("Voice requires HTTPS.");
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("This browser has no microphone API.");
    const media = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
    });
    stream.current = media;
    const audioContext = new AudioContext();
    context.current = audioContext;
    playback.current = new PcmPlaybackQueue(audioContext);
    await audioContext.audioWorklet.addModule("/pcm-capture-worklet.js");
    const source = audioContext.createMediaStreamSource(media);
    const analyser = audioContext.createAnalyser();
    analyser.fftSize = 256;
    source.connect(analyser);
    const worklet = new AudioWorkletNode(audioContext, "pcm-capture");
    source.connect(worklet);
    const sink = audioContext.createGain();
    sink.gain.value = 0;
    worklet.connect(sink).connect(audioContext.destination);
    worklet.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      const samples = new Int16Array(event.data);
      let sum = 0;
      for (const sample of samples) sum += (sample / 32768) ** 2;
      const level = Math.sqrt(sum / Math.max(1, samples.length));
      setMicLevel(Math.min(1, level * 8));
      const transition = vad.current.update(level);
      if (transition === "start") {
        if (state === "speaking" || state === "thinking") {
          send({ type: "interrupt", played_through_ms: playback.current?.playedThroughMs() ?? 0 });
          playback.current?.flush();
        }
        activeUtterance.current = crypto.randomUUID();
        send({
          type: "speech_start",
          utterance_id: activeUtterance.current,
          played_through_ms: playback.current?.playedThroughMs() ?? 0,
        });
        dispatch({ type: "LISTEN" });
      }
      if (activeUtterance.current && !muted) socket.current?.send(event.data);
      if (transition === "end" && activeUtterance.current) {
        send({ type: "speech_end", utterance_id: activeUtterance.current });
        activeUtterance.current = undefined;
        dispatch({ type: "THINK" });
      }
    };
  }, [muted, send, state]);

  const start = useCallback(async () => {
    setEnabled(true);
    try {
      await startCapture();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Microphone permission was denied.";
      setNotice(`${message} Trying browser speech recognition.`);
      webSpeech();
    }
  }, [startCapture, webSpeech]);

  const stop = useCallback(() => {
    socket.current?.send(JSON.stringify({ type: "end_voice" }));
    socket.current?.close(1000);
    recognition.current?.stop();
    stream.current?.getTracks().forEach((track) => track.stop());
    playback.current?.flush();
    void context.current?.close();
    if (reconnect.current) clearTimeout(reconnect.current);
    vad.current.reset();
    setEnabled(false);
    dispatch({ type: "IDLE" });
  }, []);

  useEffect(() => {
    if (enabled) connect();
    return () => socket.current?.close(1000);
  }, [connect, enabled, fallback]);

  useEffect(() => {
    if (!fallback || !enabled) return;
    const assistant = [...messages].reverse().find((item) => item.role === "assistant")?.content ?? "";
    if (!assistant || assistant === latestAssistant.current || !window.speechSynthesis) return;
    latestAssistant.current = assistant;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(assistant));
  }, [enabled, fallback, messages]);

  const simulate = useCallback(() => {
    const utteranceId = crypto.randomUUID();
    send({ type: "speech_start", utterance_id: utteranceId });
    send({
      type: "speech_end",
      utterance_id: utteranceId,
      scripted_transcript: "I need help with a service credit for an outage",
    });
  }, [send]);

  const chooseFallback = useCallback(
    (value: boolean) => {
      setFallback(value);
      if (value) webSpeech();
      else recognition.current?.stop();
    },
    [webSpeech],
  );

  return {
    state,
    enabled,
    muted,
    fallback,
    partial,
    notice,
    micLevel,
    outputLevel,
    start,
    stop,
    simulate,
    setMuted,
    setFallback: chooseFallback,
  };
}
