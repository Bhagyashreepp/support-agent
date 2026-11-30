"use client";
import type { VoiceState } from "@/lib/voice/state";

interface Props {
  state: VoiceState;
  enabled: boolean;
  muted: boolean;
  fallback: boolean;
  partial: string;
  notice: string;
  micLevel: number;
  outputLevel: number;
  onStart(): void;
  onStop(): void;
  onSimulate(): void;
  onMute(value: boolean): void;
  onFallback(value: boolean): void;
}

function Waveform({ level, label }: { level: number; label: string }) {
  return (
    <span className="mini-wave" aria-label={label}>
      {[0.55, 0.9, 0.7, 1, 0.6].map((scale, index) => (
        <i key={index} style={{ height: `${Math.max(3, level * scale * 22)}px` }} />
      ))}
    </span>
  );
}

export function VoiceControl(props: Props) {
  if (!props.enabled)
    return (
      <button className="voice-button" onClick={props.onStart} title="Start voice mode">
        <span className="mic">●</span>Voice
      </button>
    );
  return (
    <section className="voice-panel" aria-live="polite">
      <span className={`voice-state ${props.state}`}>{props.state}</span>
      <Waveform level={props.micLevel} label="Microphone waveform" />
      <Waveform level={props.outputLevel} label="Agent waveform" />
      {props.partial && <span className="voice-partial">{props.partial}</span>}
      {props.notice && <span className="voice-notice">{props.notice}</span>}
      <button onClick={() => props.onMute(!props.muted)}>{props.muted ? "Unmute" : "Mute"}</button>
      <button onClick={props.onSimulate}>Simulate</button>
      <label>
        <input type="checkbox" checked={props.fallback} onChange={(event) => props.onFallback(event.target.checked)} />
        Browser speech
      </label>
      <button onClick={props.onStop}>End voice</button>
    </section>
  );
}
