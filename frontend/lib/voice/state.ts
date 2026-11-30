export type VoiceState = "idle" | "listening" | "thinking" | "speaking" | "interrupted";

export type VoiceAction =
  { type: "LISTEN" } | { type: "THINK" } | { type: "SPEAK" } | { type: "INTERRUPT" } | { type: "IDLE" };

export function voiceStateReducer(state: VoiceState, action: VoiceAction): VoiceState {
  switch (action.type) {
    case "LISTEN":
      return "listening";
    case "THINK":
      return "thinking";
    case "SPEAK":
      return "speaking";
    case "INTERRUPT":
      return "interrupted";
    case "IDLE":
      return "idle";
    default: {
      const exhaustive: never = action;
      return exhaustive;
    }
  }
}
