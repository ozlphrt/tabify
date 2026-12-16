import { SkillLevel, TUNING_OPTIONS, TuningId } from "../api/client";

const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

export interface LivePitchReading {
  rms: number;
  freqHz: number | null;
  midi: number | null;
  noteName: string | null;
  clarity: number;
  stringIndex: number | null;
  stringName: string | null;
  fret: number | null;
}

export function midiToNoteName(midi: number): string {
  const octave = Math.floor(midi / 12) - 1;
  return `${NOTE_NAMES[((midi % 12) + 12) % 12]}${octave}`;
}

export function mapMidiToBassPosition(
  rawMidi: number,
  tuning: TuningId,
  skillLevel: SkillLevel,
): { stringIndex: number; stringName: string; fret: number; midi: number } {
  const tuningDef = TUNING_OPTIONS.find((t) => t.id === tuning) ?? TUNING_OPTIONS[0];
  const strings = tuningDef.strings;
  const maxFret = skillLevel === "beginner" ? 12 : skillLevel === "intermediate" ? 15 : 20;

  let midi = rawMidi;
  const lowestOpen = strings[0].openMidi;
  const highestPlayable = strings[strings.length - 1].openMidi + maxFret;
  while (midi < lowestOpen) midi += 12;
  while (midi > highestPlayable) midi -= 12;

  let best: { stringIndex: number; stringName: string; fret: number; score: number } | null = null;
  for (let i = 0; i < strings.length; i++) {
    const fret = midi - strings[i].openMidi;
    if (fret >= 0 && fret <= maxFret) {
      let score = fret * 0.1;
      if (fret === 0) {
        score -= skillLevel === "beginner" ? 1.2 : 0.3;
      } else if (skillLevel === "beginner" && fret > 5) {
        score += (fret - 5) * 4.0;
      } else if (skillLevel === "intermediate" && fret > 9) {
        score += (fret - 9) * 1.5;
      }
      if (!best || score < best.score) {
        best = { stringIndex: i, stringName: strings[i].name, fret, score };
      }
    }
  }

  if (!best) {
    return { stringIndex: 0, stringName: strings[0].name, fret: 0, midi: lowestOpen };
  }
  return {
    stringIndex: best.stringIndex,
    stringName: best.stringName,
    fret: best.fret,
    midi,
  };
}

/**
 * YIN fundamental frequency detector constrained to bass guitar range (36 Hz - 395 Hz).
 */
export function detectBassPitchYin(
  buffer: Float32Array,
  sampleRate: number,
  rmsThreshold = 0.012,
  yinThreshold = 0.16,
): { freqHz: number | null; clarity: number; rms: number } {
  const n = buffer.length;
  let sumSq = 0;
  for (let i = 0; i < n; i++) {
    sumSq += buffer[i] * buffer[i];
  }
  const rms = Math.sqrt(sumSq / n);
  if (rms < rmsThreshold) {
    return { freqHz: null, clarity: 0, rms };
  }

  const half = Math.floor(n / 2);
  const minTau = Math.max(2, Math.floor(sampleRate / 395));
  const maxTau = Math.min(half - 2, Math.ceil(sampleRate / 36));
  if (maxTau <= minTau) {
    return { freqHz: null, clarity: 0, rms };
  }

  const diff = new Float32Array(maxTau + 1);
  for (let tau = minTau; tau <= maxTau; tau++) {
    let acc = 0;
    for (let j = 0; j < half; j++) {
      const delta = buffer[j] - buffer[j + tau];
      acc += delta * delta;
    }
    diff[tau] = acc;
  }

  // Cumulative mean normalized difference function
  const cmndf = new Float32Array(maxTau + 1);
  cmndf[0] = 1;
  let runningSum = 0;
  for (let tau = 1; tau <= maxTau; tau++) {
    runningSum += diff[tau];
    cmndf[tau] = runningSum > 0 ? (diff[tau] * tau) / runningSum : 1;
  }

  let bestTau = -1;
  for (let tau = minTau; tau < maxTau; tau++) {
    if (cmndf[tau] < yinThreshold) {
      while (tau + 1 <= maxTau && cmndf[tau + 1] < cmndf[tau]) {
        tau++;
      }
      bestTau = tau;
      break;
    }
  }

  if (bestTau === -1) {
    // Fallback to global minimum if reasonably periodic
    let minVal = 1.0;
    let minIdx = -1;
    for (let tau = minTau; tau <= maxTau; tau++) {
      if (cmndf[tau] < minVal) {
        minVal = cmndf[tau];
        minIdx = tau;
      }
    }
    if (minIdx === -1 || minVal > 0.25) {
      return { freqHz: null, clarity: Math.max(0, 1 - minVal), rms };
    }
    bestTau = minIdx;
  }

  // Parabolic interpolation around bestTau
  let refinedTau = bestTau;
  if (bestTau > minTau && bestTau < maxTau) {
    const s0 = cmndf[bestTau - 1];
    const s1 = cmndf[bestTau];
    const s2 = cmndf[bestTau + 1];
    const denom = 2 * (2 * s1 - s2 - s0);
    if (Math.abs(denom) > 1e-6) {
      refinedTau = bestTau + (s2 - s0) / denom;
    }
  }

  const freqHz = sampleRate / refinedTau;
  const clarity = Math.max(0, Math.min(1, 1 - cmndf[bestTau]));
  return { freqHz, clarity, rms };
}

export interface LivePitchMonitor {
  stop: () => void;
}

export function startLiveBassMonitor(params: {
  stream: MediaStream;
  getTuning: () => TuningId;
  getSkillLevel: () => SkillLevel;
  onReading: (reading: LivePitchReading) => void;
}): LivePitchMonitor {
  const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
  const ctx = new AudioCtx();
  const source = ctx.createMediaStreamSource(params.stream);

  const lowpass = ctx.createBiquadFilter();
  lowpass.type = "lowpass";
  lowpass.frequency.value = 420;
  lowpass.Q.value = 0.707;

  const analyser = ctx.createAnalyser();
  analyser.fftSize = 4096;

  source.connect(lowpass);
  lowpass.connect(analyser);

  const buffer = new Float32Array(analyser.fftSize);
  const recentMidis: number[] = [];
  let timerId: number | null = null;
  let stopped = false;

  const tick = () => {
    if (stopped) return;
    analyser.getFloatTimeDomainData(buffer);
    const { freqHz, clarity, rms } = detectBassPitchYin(buffer, ctx.sampleRate);

    if (freqHz !== null && clarity >= 0.72) {
      const rawMidi = Math.round(69 + 12 * Math.log2(freqHz / 440));
      recentMidis.push(rawMidi);
      if (recentMidis.length > 3) recentMidis.shift();
      const sorted = [...recentMidis].sort((a, b) => a - b);
      const smoothedMidi = sorted[Math.floor(sorted.length / 2)];
      const mapped = mapMidiToBassPosition(
        smoothedMidi,
        params.getTuning(),
        params.getSkillLevel(),
      );
      params.onReading({
        rms,
        freqHz,
        midi: mapped.midi,
        noteName: midiToNoteName(mapped.midi),
        clarity,
        stringIndex: mapped.stringIndex,
        stringName: mapped.stringName,
        fret: mapped.fret,
      });
    } else {
      if (rms < 0.008) {
        recentMidis.length = 0;
      }
      params.onReading({
        rms,
        freqHz: null,
        midi: null,
        noteName: null,
        clarity,
        stringIndex: null,
        stringName: null,
        fret: null,
      });
    }
    timerId = window.setTimeout(tick, 65);
  };

  void ctx.resume().then(() => {
    if (!stopped) tick();
  });

  return {
    stop: () => {
      stopped = true;
      if (timerId !== null) window.clearTimeout(timerId);
      source.disconnect();
      lowpass.disconnect();
      analyser.disconnect();
      void ctx.close();
    },
  };
}
