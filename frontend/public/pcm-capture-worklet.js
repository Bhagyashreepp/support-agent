class PcmCaptureProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    const ratio = sampleRate / 16000;
    const output = new Int16Array(Math.floor(channel.length / ratio));
    for (let index = 0; index < output.length; index += 1) {
      const sample = Math.max(-1, Math.min(1, channel[Math.floor(index * ratio)]));
      output[index] = sample < 0 ? sample * 32768 : sample * 32767;
    }
    this.port.postMessage(output.buffer, [output.buffer]);
    return true;
  }
}
registerProcessor("pcm-capture", PcmCaptureProcessor);
