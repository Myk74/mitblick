// The running meeting in this window: captures screen and microphone, sends the sound to be written down and
// the recording to be stored. Lives on while the person looks at other pages.
import { api, toast } from "./ui.js";

const VIDEO = ["video/mp4;codecs=avc3.640028,mp4a.40.2", "video/mp4;codecs=avc3.640028,opus", "video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm"];
const AUDIO = ["audio/webm;codecs=opus", "audio/mp4"];
const CHANNEL = { you: 0, them: 1, room: 2 };
const MAX_WAITING = 1000; // pieces of a quarter second: about two minutes of both voices

export const canRecord = () => Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder && window.AudioWorkletNode);
export const canShare = () => Boolean(navigator.mediaDevices?.getDisplayMedia);

export let current = null;
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

export async function startMeeting({ title, mode, keep, useAi, ...more }) {
  if (current) throw new Error("Es läuft schon ein Meeting.");
  const m = new Recording(mode, keep);
  try {
    await m.open();
    m.meeting = await api("POST", "/meetings", { title, mode, use_ai: useAi, ...more });
    current = m;
    await m.begin();
    return m;
  } catch (err) {
    m.release();
    current = null;
    if (m.meeting) await api("DELETE", `/meetings/${m.meeting.id}`).catch(() => {});
    if (err.name === "NotAllowedError") throw new Error(m.screen ? "Der Zugriff auf das Mikrofon wurde nicht erlaubt." : mode === "online" ? "Es wurde nichts zum Teilen ausgewählt, oder der Zugriff auf das Mikrofon fehlt." : "Der Zugriff auf das Mikrofon wurde nicht erlaubt.");
    if (err.name === "NotFoundError") throw new Error("Es wurde kein Mikrofon gefunden.");
    throw err;
  }
}

class Recording extends EventTarget {
  meeting = null;
  screen = null;
  mic = null;
  muted = false;
  ending = false;
  connected = false;
  #mode;
  #keep;
  #undo = [];
  #waiting = [];
  #t0 = 0;
  #ws = null;
  #recorder = null;
  #writes = Promise.resolve();
  #seq = 0;
  #broken = false;

  constructor(mode, keep) {
    super();
    this.#mode = mode;
    this.#keep = keep;
  }
  now = () => Math.round(performance.now() - this.#t0);
  get hasSound() {
    return Boolean(this.screen?.getAudioTracks().length);
  }
  #tell(type, detail) {
    this.dispatchEvent(new CustomEvent(type, { detail }));
  }

  /** Asks for screen and microphone; must follow a click. */
  async open() {
    if (this.#mode === "online") {
      this.screen = await navigator.mediaDevices.getDisplayMedia({
        video: { width: { max: 1920 }, height: { max: 1080 }, frameRate: { ideal: 15, max: 15 } },
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        systemAudio: "include",
        windowAudio: "system",
        selfBrowserSurface: "exclude",
        surfaceSwitching: "include",
      });
      this.#undo.push(() => this.screen.getTracks().forEach((t) => t.stop()));
    }
    this.mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: this.#mode === "online", noiseSuppression: true, autoGainControl: true } });
    this.#undo.push(() => this.mic.getTracks().forEach((t) => t.stop()));
  }

  async begin() {
    const ctx = new AudioContext({ sampleRate: 16000 });
    this.#undo.push(() => ctx.close().catch(() => {}));
    await ctx.audioWorklet.addModule("worklet.js");
    await ctx.resume();
    this.#t0 = performance.now();
    this.#listen(ctx, this.mic, this.#mode === "online" ? "you" : "room");
    if (this.hasSound) this.#listen(ctx, new MediaStream(this.screen.getAudioTracks()), "them");
    if (this.#keep !== "none") this.#record();
    this.#connect();
    this.screen?.getVideoTracks()[0].addEventListener("ended", () => {
      if (!this.ending) this.#tell("shareended");
    });
    const warn = (e) => e.preventDefault();
    addEventListener("beforeunload", warn);
    this.#undo.push(() => removeEventListener("beforeunload", warn));
  }

  #listen(ctx, stream, who) {
    const node = new AudioWorkletNode(ctx, "pieces", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
    ctx.createMediaStreamSource(stream).connect(node);
    node.port.onmessage = ({ data }) => {
      const out = new Uint8Array(8 + data.byteLength);
      out[0] = CHANNEL[who];
      new DataView(out.buffer).setUint32(4, Math.max(0, this.now() - 256), true);
      out.set(new Uint8Array(data), 8);
      if (this.connected) this.#ws.send(out);
      else if (this.#waiting.push(out) > MAX_WAITING) this.#waiting.shift();
    };
  }

  #connect() {
    const ws = (this.#ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/meetings/${this.meeting.id}/live`));
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      this.connected = true;
      this.#waiting.splice(0).forEach((p) => ws.send(p));
      this.#tell("connection");
    };
    ws.onmessage = (e) => {
      const message = JSON.parse(e.data);
      this.#tell(message.type, message);
    };
    ws.onclose = async () => {
      this.connected = false;
      this.#tell("connection");
      if (this.ending) return;
      await wait(2000);
      if (!this.ending) this.#connect();
    };
  }
  send(text) {
    if (this.connected) this.#ws.send(text);
  }

  #record() {
    const video = this.#keep === "video" && this.screen;
    const mimeType = (video ? VIDEO : AUDIO).find((t) => MediaRecorder.isTypeSupported(t));
    if (!mimeType) return toast("Dieser Browser kann die Aufnahme nicht speichern. Das Transkript läuft trotzdem.", true);
    const ctx = new AudioContext();
    this.#undo.push(() => ctx.close().catch(() => {}));
    const mixed = ctx.createMediaStreamDestination();
    ctx.createMediaStreamSource(this.mic).connect(mixed);
    if (this.hasSound) ctx.createMediaStreamSource(new MediaStream(this.screen.getAudioTracks())).connect(mixed);
    const tracks = [...(video ? this.screen.getVideoTracks() : []), ...mixed.stream.getAudioTracks()];
    const recorder = (this.#recorder = new MediaRecorder(new MediaStream(tracks), { mimeType, videoBitsPerSecond: 1_500_000, audioBitsPerSecond: 96_000, videoKeyFrameIntervalDuration: 4000 }));
    const first = `&ext=${mimeType.includes("mp4") ? "mp4" : "webm"}&kind=${video ? "video" : "audio"}&offset_ms=${this.now()}`;
    recorder.ondataavailable = ({ data }) => {
      if (data.size) this.#writes = this.#writes.then(() => this.#store(data, first));
    };
    recorder.start(3000);
  }

  /** Stores a piece, and tries again while the server is away: the pieces must arrive complete and in order. */
  async #store(blob, first) {
    for (let tries = 0; !this.#broken; tries++) {
      try {
        await api("POST", `/meetings/${this.meeting.id}/media?seq=${this.#seq}${this.#seq ? "" : first}`, blob);
        this.#seq++;
        return;
      } catch (err) {
        if (err.status && err.status !== 502 && err.status !== 503) {
          this.#broken = true;
          if (this.#recorder.state !== "inactive") this.#recorder.stop();
          toast(`Die Aufnahme wurde angehalten: ${err.message} Das Transkript läuft weiter.`, true);
          return;
        }
        await wait(Math.min(10000, 1000 * (tries + 1)));
      }
    }
  }

  mute(muted) {
    this.muted = muted;
    this.mic.getAudioTracks().forEach((t) => (t.enabled = !muted));
  }

  /** The shared screen at this moment as JPEG in base64, or null. */
  async picture() {
    const track = this.screen?.getVideoTracks()[0];
    if (track?.readyState !== "live") return null;
    const video = document.createElement("video");
    video.muted = true;
    video.srcObject = new MediaStream([track]);
    await video.play();
    const scale = Math.min(1, 1568 / Math.max(video.videoWidth, video.videoHeight));
    const canvas = Object.assign(document.createElement("canvas"), { width: video.videoWidth * scale, height: video.videoHeight * scale });
    canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
    video.srcObject = null;
    return canvas.toDataURL("image/jpeg", 0.8).split(",")[1];
  }

  release() {
    this.#undo.splice(0).reverse().forEach((f) => f());
  }

  /** Ends the meeting: the recording is stored to its last piece, the last words are written down. */
  async end() {
    if (this.ending) return;
    this.ending = true;
    const duration_ms = this.now();
    if (this.#recorder && this.#recorder.state !== "inactive") {
      const stopped = new Promise((r) => this.#recorder.addEventListener("stop", r, { once: true }));
      this.#recorder.stop();
      await stopped;
    }
    this.release();
    await Promise.race([this.#writes, wait(60000)]);
    this.#broken = true;
    if (this.connected) {
      const closed = new Promise((r) => this.#ws.addEventListener("close", r, { once: true }));
      this.#ws.send("end");
      await Promise.race([closed, wait(20000)]);
    }
    try {
      await api("POST", `/meetings/${this.meeting.id}/finish`, { duration_ms });
    } finally {
      this.#ws?.close();
      current = null;
    }
  }
}
