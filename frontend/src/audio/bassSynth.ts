import { Soundfont } from "smplr";
import { TabNote } from "../api/client";

export type BassTone = "finger" | "pick";

let _sharedCtx: AudioContext | null = null;

interface CachedInstrument {
  sf: Soundfont;
  ready: boolean;
}

const _soundfonts: Partial<Record<BassTone, CachedInstrument>> = {};

function getAudioContext(): AudioContext {
  if (!_sharedCtx || _sharedCtx.state === "closed") {
    const Ctx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    _sharedCtx = new Ctx();
  }
  if (_sharedCtx.state === "suspended") {
    void _sharedCtx.resume();
  }
  return _sharedCtx;
}

function getOrLoadSoundfont(tone: BassTone): CachedInstrument {
  const existing = _soundfonts[tone];
  if (existing) return existing;

  const ctx = getAudioContext();
  const instrument = tone === "pick" ? "electric_bass_pick" : "electric_bass_finger";
  const sf = new Soundfont(ctx, {
    instrument,
    kit: "FluidR3_GM",
    volume: 120,
  });
  const entry: CachedInstrument = { sf, ready: false };
  _soundfonts[tone] = entry;
  void sf.ready
    .then(() => {
      entry.ready = true;
    })
    .catch(() => {
      // Fall back to physical-modeled Karplus-Strong pluck if offline/CDN blocked
      entry.ready = false;
    });
  return entry;
}

export function preloadBassTone(tone: BassTone): void {
  getOrLoadSoundfont(tone);
}

function midiToFreq(midi: number): number {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

/**
 * Physical-modeled Karplus-Strong plucked bass fallback used only while Soundfont loads or offline.
 */
function pluckKarplusStrong(
  ctx: AudioContext,
  dest: AudioNode,
  midi: number,
  startTime: number,
  durationSec: number,
  velocity = 0.85,
  tone: BassTone = "finger",
): void {
  const freq = midiToFreq(midi);
  const safeDur = Math.max(0.12, Math.min(2.2, durationSec));
  const vel = Math.max(0.15, Math.min(1.0, velocity));

  // Generate short filtered-noise pluck burst buffer -> tuned delay feedback loop
  const sr = ctx.sampleRate;
  const periodSamples = Math.max(8, Math.round(sr / freq));
  const noiseLen = Math.max(periodSamples, Math.round(sr * 0.02));
  const buf = ctx.createBuffer(1, noiseLen, sr);
  const ch = buf.getChannelData(0);
  let last = 0;
  const smooth = tone === "pick" ? 0.35 : 0.65;
  for (let i = 0; i < noiseLen; i++) {
    const white = Math.random() * 2 - 1;
    last = smooth * last + (1 - smooth) * white;
    ch[i] = last * Math.exp(-i / (noiseLen * 0.6));
  }

  const noise = ctx.createBufferSource();
  noise.buffer = buf;

  const delay = ctx.createDelay(0.1);
  delay.delayTime.setValueAtTime(1 / freq, startTime);

  const dampFilter = ctx.createBiquadFilter();
  dampFilter.type = "lowpass";
  dampFilter.frequency.setValueAtTime(tone === "pick" ? 1900 : 1050, startTime);

  const fb = ctx.createGain();
  fb.gain.setValueAtTime(0.985, startTime);

  const amp = ctx.createGain();
  const peak = 0.72 * vel;
  amp.gain.setValueAtTime(peak, startTime);
  amp.gain.setValueAtTime(peak, startTime + Math.max(0.06, safeDur - 0.05));
  amp.gain.exponentialRampToValueAtTime(0.0001, startTime + safeDur + 0.06);

  noise.connect(delay);
  delay.connect(dampFilter);
  dampFilter.connect(fb);
  fb.connect(delay);
  dampFilter.connect(amp);
  amp.connect(dest);

  noise.start(startTime);
  noise.stop(startTime + 0.03);
}

export function pluckBassNote(
  ctx: AudioContext,
  dest: AudioNode,
  midi: number,
  startTime: number,
  durationSec: number,
  velocity = 0.85,
  tone: BassTone = "finger",
): void {
  const safeDur = Math.max(0.1, Math.min(2.4, durationSec));
  const vel = Math.max(0.15, Math.min(1.0, velocity));
  const cached = getOrLoadSoundfont(tone);

  if (cached.ready) {
    cached.sf.start({
      note: midi,
      time: startTime,
      duration: safeDur,
      velocity: Math.max(25, Math.min(127, Math.round(vel * 127))),
    });
    return;
  }

  pluckKarplusStrong(ctx, dest, midi, startTime, safeDur, vel, tone);
}

export function previewBassNote(
  midi: number,
  velocity = 0.85,
  tone: BassTone = "finger",
): void {
  const ctx = getAudioContext();
  const now = ctx.currentTime + 0.005;
  pluckBassNote(ctx, ctx.destination, midi, now, 0.5, velocity, tone);
}

export class TabSynthScheduler {
  private notes: TabNote[] = [];
  private playbackRate = 1.0;
  private tone: BassTone = "finger";
  private timerId: number | null = null;
  private scheduledIds = new Set<string>();
  private lastSec = -1;

  private mode: "idle" | "standalone" | "synced" = "idle";
  private anchorCtxTime = 0;
  private anchorMediaSec = 0;
  private totalDuration = 0;
  private getAudioTime: (() => number) | null = null;
  private onTimeUpdate: ((sec: number) => void) | null = null;
  private onEnded: (() => void) | null = null;

  public setNotes(notes: TabNote[]): void {
    this.notes = [...notes].sort((a, b) => a.start_sec - b.start_sec);
    this.scheduledIds.clear();
  }

  public setTone(tone: BassTone): void {
    this.tone = tone;
    preloadBassTone(tone);
  }

  public setPlaybackRate(rate: number): void {
    if (this.mode === "standalone") {
      const ctx = getAudioContext();
      const curr = this.currentStandaloneTime(ctx);
      this.anchorCtxTime = ctx.currentTime;
      this.anchorMediaSec = curr;
    }
    this.playbackRate = rate;
  }

  public seekStandalone(sec: number): void {
    const ctx = getAudioContext();
    this.stopActiveVoices();
    this.anchorCtxTime = ctx.currentTime;
    this.anchorMediaSec = Math.max(0, sec);
    this.scheduledIds.clear();
    this.lastSec = -1;
  }

  public startStandalone(params: {
    startSec: number;
    durationSec: number;
    playbackRate: number;
    tone?: BassTone;
    onTimeUpdate: (sec: number) => void;
    onEnded: () => void;
  }): void {
    this.stop();
    const ctx = getAudioContext();
    if (params.tone) this.tone = params.tone;
    preloadBassTone(this.tone);
    this.mode = "standalone";
    this.playbackRate = params.playbackRate;
    this.totalDuration = Math.max(0.1, params.durationSec);
    this.anchorCtxTime = ctx.currentTime;
    this.anchorMediaSec = Math.max(0, params.startSec);
    this.onTimeUpdate = params.onTimeUpdate;
    this.onEnded = params.onEnded;
    this.scheduledIds.clear();
    this.lastSec = -1;
    this.timerId = window.setInterval(() => this.tick(), 16);
    this.tick();
  }

  public startSynced(params: {
    getAudioTime: () => number;
    playbackRate: number;
    tone?: BassTone;
  }): void {
    this.stop();
    getAudioContext();
    if (params.tone) this.tone = params.tone;
    preloadBassTone(this.tone);
    this.mode = "synced";
    this.playbackRate = params.playbackRate;
    this.getAudioTime = params.getAudioTime;
    this.scheduledIds.clear();
    this.lastSec = -1;
    this.timerId = window.setInterval(() => this.tick(), 16);
    this.tick();
  }

  public stop(): void {
    if (this.timerId !== null) {
      window.clearInterval(this.timerId);
      this.timerId = null;
    }
    this.stopActiveVoices();
    this.mode = "idle";
    this.scheduledIds.clear();
    this.lastSec = -1;
  }

  private stopActiveVoices(): void {
    for (const entry of Object.values(_soundfonts)) {
      if (entry?.ready) {
        try {
          entry.sf.stop();
        } catch {
          // Ignore if nothing active
        }
      }
    }
  }

  private currentStandaloneTime(ctx: AudioContext): number {
    return this.anchorMediaSec + (ctx.currentTime - this.anchorCtxTime) * this.playbackRate;
  }

  private tick(): void {
    if (this.mode === "idle") return;
    const ctx = getAudioContext();
    let nowSec = 0;

    if (this.mode === "standalone") {
      nowSec = this.currentStandaloneTime(ctx);
      if (nowSec >= this.totalDuration) {
        this.onTimeUpdate?.(this.totalDuration);
        this.stop();
        this.onEnded?.();
        return;
      }
      this.onTimeUpdate?.(nowSec);
    } else if (this.mode === "synced" && this.getAudioTime) {
      nowSec = this.getAudioTime();
    }

    if (this.lastSec >= 0 && (nowSec < this.lastSec - 0.15 || nowSec > this.lastSec + 0.6)) {
      this.stopActiveVoices();
      this.scheduledIds.clear();
    }
    this.lastSec = nowSec;

    const lookaheadMedia = 0.16 * this.playbackRate;
    const winStart = nowSec - 0.03;
    const winEnd = nowSec + lookaheadMedia;

    for (const note of this.notes) {
      if (note.start_sec > winEnd) break;
      if (note.start_sec < winStart) continue;
      if (this.scheduledIds.has(note.id)) continue;

      this.scheduledIds.add(note.id);
      const delaySec = Math.max(0, (note.start_sec - nowSec) / this.playbackRate);
      const durSec = Math.max(0.1, (note.end_sec - note.start_sec) / this.playbackRate);
      pluckBassNote(
        ctx,
        ctx.destination,
        note.midi,
        ctx.currentTime + delaySec,
        durSec,
        note.velocity,
        this.tone,
      );
    }
  }
}
