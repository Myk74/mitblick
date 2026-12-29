// Collects a channel's sound into quarter-second pieces of 16-bit samples.
class Pieces extends AudioWorkletProcessor {
  constructor() {
    super();
    this.piece = new Int16Array(4096);
    this.filled = 0;
  }
  process(inputs) {
    const sound = inputs[0][0];
    const length = sound ? sound.length : 128; // a silent source sends nothing: the time still passes
    for (let i = 0; i < length; i++) {
      const s = sound ? Math.max(-1, Math.min(1, sound[i])) : 0;
      this.piece[this.filled++] = s * 32767;
      if (this.filled === this.piece.length) {
        this.port.postMessage(this.piece.buffer, [this.piece.buffer]);
        this.piece = new Int16Array(4096);
        this.filled = 0;
      }
    }
    return true;
  }
}
registerProcessor("pieces", Pieces);
