"use client";
import { useCallback, useEffect, useLayoutEffect, useReducer, useRef, useState } from "react";
import type { SessionCredentials } from "@/lib/api/client";
import { parseSupportEvent } from "@/lib/events/parser";
import type { Message, SupportEvent } from "@/lib/events/types";
import { PcmPlaybackQueue } from "@/lib/voice/playback";
import { voiceStateReducer } from "@/lib/voice/state";
import { VoiceActivityDetector } from "@/lib/voice/vad";

type SpeechRecognitionEventLike = Event & {
  resultIndex: number;
  results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }>;
};
type Recognition = EventTarget & {
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: Event & { error: string }) => void) | null;
  onend: (() => void) | null;
};
type RecognitionConstructor = new () => Recognition;

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const speechErrors: Record<string, string> = {
  "not-allowed": "Microphone access was denied. Allow it in the browser and system settings, then retry.",
  "audio-capture": "The browser could not open the microphone. Check your selected input device.",
  network: "The browser could not reach its speech recognition service. Retry or continue in text chat.",
  "service-not-allowed": "The browser blocked its speech recognition service. Continue in text chat.",
  "no-speech": "The browser did not detect speech. Retry and speak after turning on Browser speech.",
};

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
  const [browserPlaybackId, setBrowserPlaybackId] = useState<string>();
  const socket = useRef<WebSocket>(undefined);
  const stream = useRef<MediaStream>(undefined);
  const context = useRef<AudioContext>(undefined);
  const playback = useRef<PcmPlaybackQueue>(undefined);
  const recognition = useRef<Recognition>(undefined);
  const reconnect = useRef<ReturnType<typeof setTimeout>>(undefined);
  const reconnectAttempt = useRef(0);
  const lastSequence = useRef(0);
  const mutedRef = useRef(false);
  const browserInput = useRef(false);
  const browserPlayback = useRef<SpeechSynthesisUtterance>(undefined);
  const voiceState = useRef(state);
  useLayoutEffect(() => {
    voiceState.current = state;
  }, [state]);
  const responseMessageId = useRef<string>(undefined);
  const activeUtterance = useRef<string>(undefined);
  const vad = useRef(
    new VoiceActivityDetector({ startThreshold: 0.025, endThreshold: 0.012, startFrames: 3, endFrames: 20 }),
  );

  const send = useCallback((value: Record<string, unknown>) => {
    if (socket.current?.readyState === WebSocket.OPEN) socket.current.send(JSON.stringify(value));
  }, []);

  const webSpeech = useCallback(() => {
    browserInput.current = true;
    setFallback(true);
    if (recognition.current || mutedRef.current || browserPlayback.current) return;
    const speechWindow = window as typeof window & {
      SpeechRecognition?: RecognitionConstructor;
      webkitSpeechRecognition?: RecognitionConstructor;
    };
    const Constructor = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
    if (!Constructor) {
      setNotice("Speech recognition is unavailable. Continue in text chat.");
      return;
    }
    const instance = new Constructor();
    instance.continuous = true;
    instance.interimResults = true;
    instance.onresult = (event) => {
      let interim = "";
      if (recognition.current !== instance || mutedRef.current || browserPlayback.current) return;
      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        if (result.isFinal) {
          const utteranceId = crypto.randomUUID();
          send({ type: "speech_start", utterance_id: utteranceId });
          send({ type: "speech_end", utterance_id: utteranceId, browser_transcript: result[0].transcript });
          dispatch({ type: "THINK" });
        } else interim += result[0].transcript;
      }
      setPartial(interim);
    };
    instance.onerror = ({ error }) => {
      recognition.current = undefined;
      instance.onresult = null;
      setPartial("");
      dispatch({ type: "IDLE" });
      setNotice(
        Object.hasOwn(speechErrors, error)
          ? speechErrors[error]
          : "Browser speech recognition failed. Continue in text chat.",
      );
    };
    instance.onend = () => {
      if (recognition.current === instance && !mutedRef.current) instance.start();
    };
    recognition.current = instance;
    instance.start();
    setNotice("Using browser speech fallback.");
  }, [send]);

  const stopRecognition = useCallback(() => {
    const instance = recognition.current;
    recognition.current = undefined;
    if (instance) {
      instance.onend = null;
      instance.onresult = null;
      instance.onerror = null;
      instance.stop();
    }
  }, []);

  const connect = useCallback(
    function connectVoice() {
      if (!credentials || !enabled) return;
      const base = (process.env.NEXT_PUBLIC_WS_URL || API.replace(/^http/, "ws")).replace(/\/$/, "");
      const ws = new WebSocket(`${base}/api/v1/sessions/${credentials.session_id}/voice`);
      ws.binaryType = "arraybuffer";
      socket.current = ws;
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token: credentials.session_token, after: lastSequence.current }));
        reconnectAttempt.current = 0;
        setNotice((current) => (current === "Voice connection lost. Reconnecting…" ? "" : current));
      };
      ws.onmessage = (raw) => {
        if (raw.data instanceof ArrayBuffer) {
          if (recognition.current) return;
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
        if (event.type === "voice_response_started") {
          responseMessageId.current = event.payload.message_id;
          dispatch({ type: "SPEAK" });
        }
        if (event.type === "voice_response_completed") {
          if (recognition.current) setBrowserPlaybackId(responseMessageId.current);
          dispatch({ type: "IDLE" });
        }
        if (event.type === "voice_response_interrupted") {
          playback.current?.flush();
          dispatch({ type: "INTERRUPT" });
        }
        if (event.type === "voice_error") {
          setNotice(event.payload.message);
          if (event.payload.code === "tts_unavailable") {
            dispatch({ type: "IDLE" });
            setBrowserPlaybackId(responseMessageId.current);
          } else if (event.payload.fallback === "web_speech") webSpeech();
        }
      };
      ws.onclose = (event) => {
        if (socket.current !== ws || event.code === 1000) return;
        setNotice("Voice connection lost. Reconnecting…");
        reconnect.current = setTimeout(connectVoice, Math.min(8000, 500 * 2 ** reconnectAttempt.current++));
      };
    },
    [credentials, enabled, onEvent, webSpeech],
  );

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
      if (mutedRef.current || browserInput.current || browserPlayback.current) return;
      const samples = new Int16Array(event.data);
      let sum = 0;
      for (const sample of samples) sum += (sample / 32768) ** 2;
      const level = Math.sqrt(sum / Math.max(1, samples.length));
      setMicLevel(Math.min(1, level * 8));
      const transition = vad.current.update(level);
      if (transition === "start") {
        if (voiceState.current === "speaking" || voiceState.current === "thinking") {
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
      if (activeUtterance.current && socket.current?.readyState === WebSocket.OPEN) socket.current.send(event.data);
      if (transition === "end" && activeUtterance.current) {
        send({ type: "speech_end", utterance_id: activeUtterance.current });
        activeUtterance.current = undefined;
        dispatch({ type: "THINK" });
      }
    };
  }, [send]);

  const start = useCallback(async () => {
    setNotice("");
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
    stopRecognition();
    browserPlayback.current = undefined;
    window.speechSynthesis?.cancel();
    stream.current?.getTracks().forEach((track) => track.stop());
    playback.current?.flush();
    void context.current?.close();
    if (reconnect.current) clearTimeout(reconnect.current);
    vad.current.reset();
    activeUtterance.current = undefined;
    responseMessageId.current = undefined;
    setBrowserPlaybackId(undefined);
    mutedRef.current = false;
    browserInput.current = false;
    setFallback(false);
    setMuted(false);
    setEnabled(false);
    dispatch({ type: "IDLE" });
  }, [stopRecognition]);

  useEffect(() => {
    if (enabled) connect();
    return () => {
      if (reconnect.current) clearTimeout(reconnect.current);
      const ws = socket.current;
      socket.current = undefined;
      ws?.close(1000);
    };
  }, [connect, enabled]);

  const playbackText = messages.find((message) => message.id === browserPlaybackId)?.content;
  useEffect(() => {
    if (!enabled || !playbackText || !window.speechSynthesis) return;
    const utterance = new SpeechSynthesisUtterance(playbackText);
    browserPlayback.current = utterance;
    stopRecognition();
    vad.current.reset();
    utterance.onstart = () => {
      if (browserPlayback.current !== utterance) return;
      setPartial("");
      dispatch({ type: "SPEAK" });
    };
    const finish = () => {
      if (browserPlayback.current !== utterance) return;
      browserPlayback.current = undefined;
      dispatch({ type: "IDLE" });
      if (browserInput.current && !mutedRef.current) webSpeech();
    };
    utterance.onend = finish;
    utterance.onerror = finish;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    return () => {
      if (browserPlayback.current !== utterance) return;
      browserPlayback.current = undefined;
      window.speechSynthesis.cancel();
    };
  }, [browserPlaybackId, enabled, playbackText, stopRecognition, webSpeech]);

  const changeMute = useCallback(
    (value: boolean) => {
      mutedRef.current = value;
      setMuted(value);
      vad.current.reset();
      activeUtterance.current = undefined;
      if (value) stopRecognition();
      else if (fallback) webSpeech();
    },
    [fallback, stopRecognition, webSpeech],
  );

  const simulate = useCallback(() => {
    if (socket.current?.readyState !== WebSocket.OPEN) return;
    // A scripted turn should never compete with live microphone input.
    changeMute(true);
    const utteranceId = crypto.randomUUID();
    send({ type: "speech_start", utterance_id: utteranceId });
    send({
      type: "speech_end",
      utterance_id: utteranceId,
      scripted_transcript: "I need help with a service credit for an outage",
    });
  }, [changeMute, send]);

  const chooseFallback = useCallback(
    (value: boolean) => {
      setFallback(value);
      if (value) webSpeech();
      else {
        browserInput.current = false;
        stopRecognition();
      }
    },
    [stopRecognition, webSpeech],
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
    setMuted: changeMute,
    setFallback: chooseFallback,
  };
}
