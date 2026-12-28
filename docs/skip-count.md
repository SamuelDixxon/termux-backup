# Skip rep counter

Counts jump-rope reps in a tripod clip from two independent signals,
lets you confirm or correct the count, optionally burns a live counter
into the video, and records confirmed reps in a per-clip ledger.
Episode numbering (`segments_data.json`) is untouched.

## Install (phone)

```bash
pkg install python ffmpeg python-numpy
```

Then `sync-in` as usual. The widget entry is `skip-count`; the engine
is `lib/skip-count.py` (Python + NumPy + ffmpeg, no ML model).

## Experiment widget

Tap **skip-experiment** to play with the engine without touching the
ledger or episode counters: pick a recent skip/Camera clip, then a mode
— Count only, Sweep stability, Count + JSON sidecar
(`<clip>.skip-experiment.json`), Burn preview (live counter into a
`*_skip-preview.mp4` copy, original untouched, never overwritten), or
Timing run (elapsed seconds, for comparing phone CPUs). The result
dialog shows video/audio/fused counts, cadence, confidence, and elapsed
time; full engine output is copied to the clipboard for paste-back.
Cancel at either picker writes nothing.

## Use

Widget: tap **skip-count**, pick a recent skip/Camera clip, review
video / audio / fused counts, Accept / Edit total / Cancel, choose a
burn style. Cancel writes nothing. Re-counting the same clip is
refused by clip SHA-256 unless `--recount` is used from the CLI.

CLI:

```bash
python3 ~/termux-backup/lib/skip-count.py clip.mp4 --json clip.skip.json
python3 ~/termux-backup/lib/skip-count.py clip.mp4 --burn out.mp4 \
  --burn-style both --cumulative hidden \
  --confirmed-total 191 --ledger ~/.termux-backup-state/skip_reps.json --record
```

- `--burn-style live|final|both` — incrementing counter, final total
  only, or both (default).
- `--cumulative off|public|hidden` — cumulative ledger total not shown,
  shown throughout, or burned only on the first ~0.05 s (fixed frame:
  grab frame 1 to recover it; invisible in normal playback).
- `--record` requires `--confirmed-total`: no silent counter edits.
- `--from-json sidecar.json` finalizes without recounting (hash-checked).
- `--plot out.png` is optional and needs matplotlib; counting/burn do not.

Ledger: `~/.termux-backup-state/skip_reps.json`, one entry per clip
hash; cumulative total is computed from entries, never stored, so
deleting a line is a clean undo.

## How it counts

- **Video:** ffmpeg downscales to grayscale frames; the vertical
  centroid of dark pixels (shorts/shoes) in a body region rises once
  per hop — airborne peaks are reps. A frame-diff motion envelope
  finds active sets and flags trip/restart windows, whose ambiguous
  peaks are excluded.
- **Audio:** an FFT (Fast Fourier Transform — signal over time turned
  into amount-per-frequency) is run on short audio windows; summing
  power in frequency bands gives an envelope per band. Gym rumble owns
  low frequencies, but the rope whoosh lives at 8–16 kHz and pulses
  once per hop. The best band is picked blind by autocorrelation
  (sliding the signal against itself; best-match lag = hop period),
  then counted independently. An FFT of the envelope itself peaks at
  cadence (e.g. 3.33 Hz = 200/min) as a periodicity check — peak
  detection does the counting, FFT verifies rhythm and band.
- **Fusion:** audio peaks match video reps at about +0.05 s (whoosh as
  the rope passes underfoot). Interior single-signal reps count;
  setup/stop/trip-edge leftovers are listed as ambiguous, not counted.
  Double-unders count by hops: audio at ~2× video is a pass, never an
  override. Disagreement lowers confidence and routes to review.

## Validation (Dec 27, 2026)

- 10.6 s excerpt: video 30, audio 30 blind, agree, 200/min.
- Full 67 s clip with a trip at ~40 s: fused 191 total
  (122 before the trip at 200/min, 69 after at 167/min),
  max streak 122, best rolling 60 s = 177.
- Not yet run on the phone; first on-device run is the real test.
  Known risks: framing drift, light clothing on light background
  (dark-centroid assumption), soft rope/carpet killing the whoosh
  (audio then degrades to advisory instead of false-flagging).
