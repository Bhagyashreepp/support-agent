import { describe, expect, it, vi } from "vitest";
import { voiceStateReducer } from "../lib/voice/state";
import { VoiceActivityDetector } from "../lib/voice/vad";
import { PcmPlaybackQueue } from "../lib/voice/playback";

describe("voice state", () => {
  it("models interruption explicitly", () => {
    expect(voiceStateReducer("speaking", { type: "INTERRUPT" })).toBe("interrupted");
    expect(voiceStateReducer("interrupted", { type: "LISTEN" })).toBe("listening");
  });
});

describe("voice activity detector", () => {
  it("uses hysteresis for stable start and end", () => {
    const vad = new VoiceActivityDetector({ startThreshold: 0.1, endThreshold: 0.03, startFrames: 2, endFrames: 3 });
    expect(vad.update(0.11)).toBeNull();
    expect(vad.update(0.12)).toBe("start");
    expect(vad.update(0.02)).toBeNull();
    expect(vad.update(0.02)).toBeNull();
    expect(vad.update(0.02)).toBe("end");
  });
});

describe("PCM playback", () => {
  it("stops every queued source on flush", () => {
    const stop = vi.fn();
    const source = { buffer: null, connect: vi.fn(), start: vi.fn(), stop, onended: null };
    const context = {
      currentTime: 1,
      destination: {},
      createBuffer: () => ({ duration: 0.1, getChannelData: () => new Float32Array(2) }),
      createBufferSource: () => source,
    } as unknown as AudioContext;
    const queue = new PcmPlaybackQueue(context);
    queue.enqueue(new Int16Array([1, 2]).buffer);
    queue.flush();
    expect(stop).toHaveBeenCalledOnce();
  });
});
