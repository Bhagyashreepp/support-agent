export class PcmPlaybackQueue {
  private nextStart = 0;
  private sources = new Set<AudioBufferSourceNode>();
  private startedAt = 0;

  constructor(
    private readonly context: AudioContext,
    private readonly destination: AudioNode = context.destination,
  ) {}

  enqueue(pcm: ArrayBuffer, sampleRate = 16000): void {
    const samples = new Int16Array(pcm);
    const buffer = this.context.createBuffer(1, samples.length, sampleRate);
    const channel = buffer.getChannelData(0);
    for (let index = 0; index < samples.length; index += 1) channel[index] = samples[index] / 32768;
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.destination);
    const start = Math.max(this.context.currentTime, this.nextStart);
    if (!this.startedAt) this.startedAt = start;
    source.start(start);
    this.nextStart = start + buffer.duration;
    this.sources.add(source);
    source.onended = () => this.sources.delete(source);
  }

  playedThroughMs(): number {
    return this.startedAt ? Math.max(0, Math.round((this.context.currentTime - this.startedAt) * 1000)) : 0;
  }

  flush(): void {
    this.sources.forEach((source) => {
      try {
        source.stop();
      } catch {
        // Already stopped sources are harmless.
      }
    });
    this.sources.clear();
    this.nextStart = this.context.currentTime;
    this.startedAt = 0;
  }
}
