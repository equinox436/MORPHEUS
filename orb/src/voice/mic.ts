// Push-to-talk capture for the orb: the mic opens on `listen()`, a simple
// RMS VAD ends the utterance after a2.5 s trailing silence (a natural pause
// mid-sentence, not a clipped word) or at the 30 s cap, and the PCM goes
// back at the AudioContext rate — the sidecar's /api/stt accepts 8k–48k.
// `onPartial` re-sends the audio so far for a live caption; `finish()` is
// the manual completion (click while listening), `stop()` releases the
// microphone without firing onEnd (used when the user clicks away or a
// reply arrives).

export interface MicHandle {
  stop: () => void;
  finish: () => void; // send what was heard so far
}

export interface MicOptions {
  onEnd: (pcm: Int16Array, rate: number) => void;
  onError: (err: unknown) => void;
  onPartial?: (pcm: Int16Array, rate: number) => void; // live transcription
  noSpeechMs?: number; // close this long after start if no speech (0 = never)
}

const SILENCE_MS = 2500; // trailing silence that ends an utterance
const MAX_MS = 30_000; // hard cap — long monologues are fine
const MIN_MS = 300; // ignore blips shorter than this
const PARTIAL_MS = 1500; // live caption cadence
const RMS_START = 0.012; // level that counts as speech starting
const RMS_END = 0.008; // level that counts as speech ended

export function listen(opts: MicOptions): MicHandle {
  let stream: MediaStream | null = null;
  let ctx: AudioContext | null = null;
  let proc: ScriptProcessorNode | null = null;
  let src: MediaStreamAudioSourceNode | null = null;
  let done = false;
  const chunks: Float32Array[] = [];
  let startAt = 0;
  let voicedAt = 0;
  let silentSince = 0;
  let lastPartialAt = 0;
  let heard = false;

  const cleanup = () => {
    if (proc) {
      proc.onaudioprocess = null;
      try {
        proc.disconnect();
      } catch {
        /* already gone */
      }
      proc = null;
    }
    if (src) {
      try {
        src.disconnect();
      } catch {
        /* already gone */
      }
      src = null;
    }
    if (ctx) {
      try {
        void ctx.close();
      } catch {
        /* already closed */
      }
      ctx = null;
    }
    stream?.getTracks().forEach((t) => t.stop()); // releases the mic
    stream = null;
  };

  const finish = () => {
    if (done) return;
    done = true;
    const rate = ctx?.sampleRate ?? 16000;
    const pcm = toPcm16(chunks);
    cleanup();
    opts.onEnd(pcm, rate);
  };

  const fail = (err: unknown) => {
    if (done) return;
    done = true;
    cleanup();
    opts.onError(err);
  };

  void (async () => {
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      if (done) {
        // stop() raced the permission prompt — release immediately.
        stream.getTracks().forEach((t) => t.stop());
        stream = null;
        return;
      }
      ctx = new AudioContext({ sampleRate: 16000 });
      src = ctx.createMediaStreamSource(stream);
      proc = ctx.createScriptProcessor(4096, 1, 1);
      proc.onaudioprocess = (e) => {
        if (done) return;
        const data = e.inputBuffer.getChannelData(0);
        chunks.push(new Float32Array(data)); // copy: the buffer is reused
        const now = performance.now();
        let sum = 0;
        for (let i = 0; i < data.length; i++) sum += data[i] * data[i];
        const rms = Math.sqrt(sum / data.length);
        if (!heard && opts.noSpeechMs && now - startAt >= opts.noSpeechMs) {
          finish(); // the confirm window closed without a spoken answer
        } else if (!heard) {
          if (rms >= RMS_START) {
            heard = true;
            voicedAt = now;
          }
        } else if (rms >= RMS_END) {
          silentSince = 0;
        } else if (!silentSince) {
          silentSince = now;
        }
        if (heard && silentSince && now - silentSince >= SILENCE_MS && now - voicedAt >= MIN_MS) {
          finish();
        } else if (now - startAt >= MAX_MS) {
          finish(); // silence or a rambling monologue — either way, stop
        }
        if (opts.onPartial && heard && now - lastPartialAt >= PARTIAL_MS) {
          lastPartialAt = now;
          opts.onPartial(toPcm16(chunks), ctx?.sampleRate ?? 16000); // live caption
        }
      };
      src.connect(proc);
      proc.connect(ctx.destination); // pulls the processor; output stays silent
      startAt = performance.now();
    } catch (err) {
      fail(err);
    }
  })();

  return {
    stop: () => {
      if (done) return;
      done = true;
      cleanup();
    },
    finish: () => finish(), // manual completion: flush what was heard
  };
}

function toPcm16(chunks: Float32Array[]): Int16Array {
  let n = 0;
  for (const c of chunks) n += c.length;
  const out = new Int16Array(n);
  let o = 0;
  for (const c of chunks) {
    for (let i = 0; i < c.length; i++) {
      const s = Math.max(-1, Math.min(1, c[i]));
      out[o++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
  }
  return out;
}
