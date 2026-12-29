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
(`<clip>.skip-experiment.json`), Burn preview (live counter, F3 HUD, or F3 debug into a
`*_skip-preview.mp4` copy, original untouched, never overwritten;
preview encode is fast half-res and the output is media-scanned so
Gallery sees it immediately), or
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

- `--burn-style live|final|both|f3|debug` — incrementing counter,
  final total only, both (default), `f3`: a Minecraft-F3-style debug
  HUD (monospace, semi-transparent backing) showing label, reps, time,
  frame, rolling cadence, streak, video/audio counts, and fusion
  verdict/confidence; or `debug`: f3 plus counting diagnostics — the
  auto-ROI box drawn on frame (green flash per counted rep, cyan
  inset flash per audio peak), chosen signal with motion/centroid
  plateau counts, matched/unmatched counts and phase offset, best
  audio band and autocorrelation, and a motion-envelope strip along
  the bottom. `--label TEXT` sets the HUD title line (default: clip
  filename stem). Widget burn dialogs offer Live counter / F3 HUD
  counter / F3 debug / Final total only / No burn.
- Counter/HUD position: `--hud-y FRAC` (default 0.10) sets the top of
  the counter/HUD as a fraction of frame height, clear of the episode
  label burned at the very top.
- `--fast-burn` is the preview encode: half resolution, veryfast
  preset, Android hardware encoder (`h264_mediacodec`) tried first
  when ffmpeg lists it, automatic libx264 fallback. Real burn stays
  full-res default preset. Burn outputs are `termux-media-scan`ned
  when available (guarded, non-fatal) so Gallery shows them at once.
  True real-time-while-filming is not possible in this post-hoc
  design (plateau/fusion need the whole clip); fast preview is the
  near-real-time path. On-device Skip 119: count ~19.5 s, full-res
  preview encode ~78 s of the 97.9 s total.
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

- **Video:** ffmpeg downscales to grayscale frames. The subject
  x-range is auto-detected from the frame-diff motion column profile
  (`--roi auto`, default; `--roi x0,y0,x1,y1` overrides) — a fixed ROI
  read video=0 on Skip 119, whose body sat right of the old x=0.80
  edge. The vertical centroid of dark pixels (shorts/shoes) in that
  region rises once per hop; it is detrended (~1 s rolling mean) so
  exposure/position drift cannot bury the hop oscillation. If the
  centroid count is unstable across prominence thresholds (dark shoes
  on dark floor, feet small), lower-body motion-energy peaks are used
  instead — the stable-plateau signal wins and `video_signal` in the
  JSON says which. A frame-diff motion envelope finds active sets and
  flags trip/restart windows, whose ambiguous peaks are excluded.
- **Audio:** an FFT (Fast Fourier Transform — signal over time turned
  into amount-per-frequency) is run on short audio windows; summing
  power in frequency bands gives an envelope per band. Gym rumble owns
  low frequencies, but the rope whoosh lives at 8–16 kHz and pulses
  once per hop. The best band is picked blind by autocorrelation
  (sliding the signal against itself; best-match lag = hop period),
  then counted independently. An FFT of the envelope itself peaks at
  cadence (e.g. 3.33 Hz = 200/min) as a periodicity check — peak
  detection does the counting, FFT verifies rhythm and band.
- **Fusion:** audio peaks match video reps at a measured phase offset
  (searched in ±0.25 s; centroid peaks sit ~+0.05 s before the whoosh,
  motion-transition peaks at another phase). When counts agree, hops
  win with no interior additions; interior single-signal reps count
  only to repair a real count disagreement. If video finds nothing
  but audio is strongly periodic at a plausible cadence, the audio
  count is proposed at low-review instead of a silent fused 0.
  setup/stop/trip-edge leftovers are listed as ambiguous, not counted.
  Double-unders count by hops: audio at ~2× video is a pass, never an
  override. Disagreement lowers confidence and routes to review.

## Architecture

Three files, one engine:

| File | Role |
|---|---|
| `lib/skip-count.py` | The engine: count, fuse, burn, ledger, dialog parsing. Python + NumPy + ffmpeg subprocesses, no ML model. |
| `.shortcuts/skip-count` | Production widget: pick clip, count, confirm/edit/cancel, burn choice, ledger record. |
| `.shortcuts/skip-experiment` | Experiment widget: same engine, count/sweep/JSON/burn-preview/timing, never writes the ledger. |

Data flow inside `analyze()`:

1. **Frames:** ffmpeg decodes the clip to 164×292 grayscale at 60 fps
   (`load_frames`). That is plenty for a 1-D hop signal and keeps the
   phone fast; the burn re-encodes the original full-res file, never
   the downscale.
2. **ROI:** `auto_roi()` (below) picks one box for the clip.
3. **Video signals:** `signals()` extracts two 1-D series from the box
   — dark-pixel vertical centroid and lower-body motion energy.
   `active_intervals()` finds the sustained-motion runs (the sets),
   `reset_windows()` flags trip/restart bursts, and
   `choose_video_reps()` picks the signal whose count is stable
   across prominence thresholds 0.10/0.20/0.35 (the plateau test).
4. **Audio:** `audio_channel()` builds per-band envelopes from FFT
   windows (1024-sample window, 240-sample hop, 200 Hz envelope),
   picks the best band blind by autocorrelation in the 0.22–0.8 s lag
   range, and peak-counts it inside the active intervals. Bands:
   broadband, lf_thump, lowmid, mid, hf_slap (3–8 kHz), vhf_whoosh
   (8–16 kHz), plus spectral flux. Video reps are used only afterward
   for phase verification, so the audio count stays independent.
5. **Fusion:** the audio-to-video phase offset is searched in
   ±0.25 s for the offset maximizing matches within 0.15 s. Matched
   reps count once. Interior single-signal reps are added only when
   the two counts actually disagree (they repair a real gap, e.g.
   full Skip 118 video 188 / audio 196 → fused 191; adding them when
   counts already agree double-counts jitter). Reps inside
   trip/restart windows are excluded as ambiguous. If video finds
   nothing but audio is strongly periodic (autocorr ≥ 0.5, cadence
   60–260/min), the audio count is proposed at low-review instead of
   a silent fused 0. Confidence comes from the fusion verdict plus
   audio autocorrelation/plateau stability.
6. **Confirm:** the widget shows video/audio/fused and waits.
   `--record` requires `--confirmed-total`, so no counter ever
   changes silently; cancel at any dialog writes nothing. The ledger
   (`~/.termux-backup-state/skip_reps.json`) is keyed by clip
   SHA-256, dedupes re-counts (exit 3, burn refused too, so a
   duplicate never half-applies), and the cumulative total is summed
   on read, never stored.
7. **Burn:** `burn_filter()` builds one ffmpeg drawtext/drawbox
   filtergraph (live/final/both/f3/debug, `--hud-y` position,
   cumulative off/public/hidden); `burn_video()` encodes it (fast
   preview = half-res, veryfast, `h264_mediacodec` first with
   libx264 fallback; real burn = full-res) and media-scans the
   output. Burn text never contains apostrophes — they break
   filtergraph parsing downstream (learned the hard way, see
   changelog).

Everything the engine decided is in the sidecar JSON: ROI, chosen
signal with plateau counts, active/reset intervals, rep timestamps,
audio bands with autocorr/FFT peaks, matched/unmatched lists, phase
offset, segments, streak, best rolling 60 s. `--from-json` reuses a
sidecar (hash-checked against the clip) so burn/ledger finalize
without recounting. `--sweep` adds a prominence/min-interval
sensitivity grid; `--plot` renders the signals (matplotlib, optional).

## Is the box dynamic? Does it follow the person?

No — today the rectangle is **one static box per clip**, chosen
before counting starts. `auto_roi()` averages the frame-difference
motion over the whole clip into a column profile (rows 25–85% of
frame height), smooths it, finds the contiguous run of columns above
35% of the peak around the strongest column, pads by 8% of frame
width each side, and returns `(x0, 0.25, x1, 0.80)`. The y-range is
fixed; only x adapts, and only once. The debug burn draws exactly
that box, so what you see is what was watched.

That is the right default for tripod clips: the jumper stays in one
spot, and a whole-clip profile averages out rope swings, passers-by,
and exposure changes. It fails if you drift sideways across the
frame mid-set, walk to a new spot between sets, or someone else
moves more than you do — the box then covers where motion was on
average, not where you are now.

Dynamic options, weighed but **not implemented**:

| Option | How | Buys | Costs / failure modes |
|---|---|---|---|
| Windowed auto-ROI | Recompute the column profile every N seconds (e.g. 5 s windows, 50% overlap), smooth the box edges over time, extract signals per window | Follows slow drift and set-to-set repositioning; reuses existing code almost as-is | Box jitter becomes signal noise at window seams; a quiet window (rest between sets) has no profile peak and must hold the last box; needs per-window plateau/fusion bookkeeping |
| Centroid-following ROI | Track the dark-pixel (or motion) centroid x per frame, center a fixed-width box on a smoothed version of it | Continuous following, cheap (centroid already computed) | The rope and swinging arms pull the centroid; if tracking locks onto background clutter it walks off and never recovers; feedback loop between box and signal |
| Background subtraction | Median frame as background, per-frame foreground mask, largest moving blob = subject, box = blob bounds | Real subject localization, handles clothing/background color better than the dark-pixel rule | Memory/compute on phone at 60 fps (fine at 164×292, still a rewrite); auto-exposure and shadows corrupt the median; gym mirrors/other people create competing blobs |
| Pose estimation (MoveNet) | Keypoint model per frame (ankles/wrists), count ankle periodicity directly | Knows where the person is, framing-robust, the long-term answer; already in the Coral/Pi winter-break plan | Model runtime on phone in Termux is the hard part (no ML stack today); on Pi + Coral Edge TPU it is proven hardware, but that makes counting a Pi batch job, not a widget tap; keypoint jitter at small-in-frame distances |

Recommendation if drift ever bites in practice: windowed auto-ROI
first (smallest change, same signals), MoveNet on the Pi as the
batch verifier later. Until a real clip fails from drift, static
per-clip is simpler and its failure is loud (video count collapses,
audio fallback proposes low-review, confirm dialog decides).

## Reading the debug HUD

- **Yellow box** — the ROI actually watched. Feet outside it = the
  count is blind there; reframe or pass `--roi`.
- **Green flash** — a counted rep. **Cyan inset flash** — an audio
  peak. Firing together, hop after hop, is agreement you can see.
- **Plateau lines** — count at prominence 0.10/0.20/0.35. Flat =
  trustworthy; sliding = that signal is threshold-sensitive and
  lost the plateau test.
- **Match / unmV / unmA / ph** — matched reps, unmatched video,
  unmatched audio, and the measured phase offset in seconds.
- **Audio band + r** — the blind-picked band and its autocorrelation
  (r ≥ 0.5 strong, 0.35–0.5 medium, below that advisory only).
- **Bottom strip** — motion envelope over the clip; sets, trips, and
  rest gaps are visible as plateaus, spikes, and valleys.

## Tests

`tests/test-skip-count.py` (engine: auto-ROI right-side subject,
drift-surviving centroid, motion fallback, fusion cases, ledger
dedupe/recount, dialog parsing, burn filter incl. F3/debug/hud-y,
media-scan present/absent, fast-burn render) and
`tests/test-skip-experiment.py` (widget dispatch, cancel writes
nothing, clipboard payload). Run both before shipping engine changes;
Skip 118 excerpt 30/30/30 and Skip 119 178/178/178 on the phone
original are the regression anchors.

## Validation (Dec 27, 2026)

- 10.6 s excerpt: video 30, audio 30 blind, agree, 200/min.
- Full 67 s clip with a trip at ~40 s: fused 191 total
  (122 before the trip at 200/min, 69 after at 167/min),
  max streak 122, best rolling 60 s = 177.
- First on-device run (Skip 119, Dec 28, 2026): video 0 / audio 179 /
  fused 0 — body right of the fixed ROI. Fixed in v4.4.47 (auto-ROI,
  detrended centroid, motion-plateau fallback, phase-aligned fusion,
  audio-only low-review fallback): Skip 119 now video 176 / audio 178
  / fused 176 (Samuel: actual ~179), Skip 118 excerpt still
  30 / 30 / 30. Phone retest Dec 28, 2026: video 178 / audio 178 / fused 178 on
  the phone original. v4.4.48 adds hud-y position, debug burn,
  media-scan of outputs, and fast preview encode.
  Known risks: light clothing on light background (dark-centroid
  assumption; motion fallback covers some of it), soft rope/carpet
  killing the whoosh (audio then degrades to advisory instead of
  false-flagging).
