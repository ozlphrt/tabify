# Tabify — Bass Guitar AI Tab Workbench

**Live Browser App (Interactive Demo + Live Bass Monitor):** https://ozlphrt.github.io/tabify/

> Opening the GitHub Pages link launches the interactive **Tab Synth** demo groove, **Beginner / Intermediate / Original** arrangements, fretboard viewer, and real-time **Live Bass Monitor** right in your browser. For full-song AI audio separation (MP3/WAV/YouTube), run the local Python backend on Windows/macOS/Linux.

## Features

- **3 Skill-Level Bass Arrangements**: Generates **Beginner** (quarter-note anchors, frets 0–5), **Intermediate** (8th-note groove), and **Original** (full 16th-note fidelity) tabs with dynamic-programming fretboard fingering (`Standard`, `Drop D`, `Half-Step Down`).
- **Local AI Bass Isolation**:
  - `Turbo`: `kuielab_a_bass.onnx` via DirectML/CUDA GPU (~20s)
  - `Fast`: Demucs `hdemucs_mmi`
  - `High`: Fine-tuned Demucs `htdemucs_ft` bass specialist
  - `Studio`: GPU + Transformer ensemble (or BS-RoFormer + Demucs on CUDA)
- **Interactive Playback & Practice Tools**: 60fps synchronized playhead, Web Audio `Tab Synth` (`Finger` / `Pick`), `0.75×` / `1.0×` speed, speaker-safe `Speaker EQ`, toggleable bass neck diagram, ASCII tab viewer/copy, and MusicXML / No-Bass backing WAV exports.
- **Live Bass Monitor**: Real-time 36–395 Hz YIN microphone/interface pitch tracking with one-click clip transcription.
- **Studio Hardware Themes**: Analog matte-black synth dark theme and Brushed Silverface studio light theme (`theme-light.css`).

## Run Locally (Full Song AI Separation + YouTube)

### Prerequisites
- Python 3.11+
- Node.js 20+ (also enables `yt-dlp` YouTube JS challenge solving)

### Setup & Launch

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Set-Location frontend
npm ci
Set-Location ..

.\start.ps1
```

Then open `http://127.0.0.1:5188`.
