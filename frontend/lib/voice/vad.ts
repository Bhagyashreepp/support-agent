export interface VadOptions {
  startThreshold: number;
  endThreshold: number;
  startFrames: number;
  endFrames: number;
}

export class VoiceActivityDetector {
  private speaking = false;
  private loudFrames = 0;
  private quietFrames = 0;

  constructor(private readonly options: VadOptions) {}

  update(level: number): "start" | "end" | null {
    if (!this.speaking) {
      this.loudFrames = level >= this.options.startThreshold ? this.loudFrames + 1 : 0;
      if (this.loudFrames >= this.options.startFrames) {
        this.speaking = true;
        this.loudFrames = 0;
        return "start";
      }
      return null;
    }
    this.quietFrames = level <= this.options.endThreshold ? this.quietFrames + 1 : 0;
    if (this.quietFrames >= this.options.endFrames) {
      this.speaking = false;
      this.quietFrames = 0;
      return "end";
    }
    return null;
  }

  reset(): void {
    this.speaking = false;
    this.loudFrames = 0;
    this.quietFrames = 0;
  }
}
