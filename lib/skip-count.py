#!/usr/bin/env python3
"""Signal-only jump-rope rep counter (v4.4.48; design: docs/skip-count.md).

Counts hops (not rope passes) from a tripod clip:
  ROI             = auto by default: subject x-range from the motion
                    column profile (a fixed ROI missed Skip 119, whose
                    body sat right of x=0.80; video read 0). --roi
                    x0,y0,x1,y1 still overrides.
  primary signal  = vertical centroid of dark pixels (shorts/shoes) in
                    the ROI, detrended (~1 s rolling mean removed, so
                    exposure/position drift cannot pin the centroid
                    and bury the ~1 px hop oscillation under a global
                    prominence threshold); each airborne phase is one
                    trough peak. When the centroid count is not stable
                    across prominence thresholds (dark floor/shoes,
                    small feet), lower-body motion-energy peaks are
                    used instead -- whichever signal has the stable
                    plateau wins, and the choice is reported.
  active intervals = seeded frame-diff motion-energy runs in the lower-body
                    ROI (multiple sets kept), so setup movement is excluded;
                    trip/restart windows (envelope >> hopping plateau) are
                    flagged and their reps excluded as ambiguous.
  cross-check     = lower-body motion bursts (takeoff/landing transitions,
                    expected count = hops + 1) and a real audio channel:
                    per-band envelopes (broadband is gym rumble; the rope
                    whoosh lives at 8-16 kHz), best band picked blind by
                    autocorrelation, peaks counted in the active interval,
                    phase-checked against video reps. Audio flags
                    disagreement, never overrides the hop count, and
                    audio/motion ~2:1 (double-unders) is a pass.

Usage:
  skip-count.py clip.mp4 [--json sidecar.json] [--sweep] [--plot out.png]
  skip-count.py clip.mp4 --burn out.mp4
                         [--burn-style live|final|both|f3|debug]
                         [--cumulative off|public|hidden] [--label TEXT]
                         [--confirmed-total N] [--ledger PATH --record]
                         [--hud-y FRAC] [--fast-burn]
  --burn-style f3 = Minecraft-F3-style debug HUD, monospace, set down
                    from the top (--hud-y, default 0.10 of frame
                    height, clear of the episode label): label, reps,
                    time, frame, rolling cadence, streak, video/audio
                    counts, fusion verdict/confidence.
  --burn-style debug = f3 plus counting diagnostics: auto-ROI box on
                    frame (green flash per counted rep, cyan inset
                    flash per audio peak), chosen signal + plateau
                    counts, matched/unmatched + phase offset, best
                    audio band + autocorr, motion-envelope strip.
  --fast-burn = preview encode: half resolution, veryfast preset,
                    h264_mediacodec tried first when ffmpeg has it,
                    automatic libx264 fallback. Real burn stays
                    full-res default preset. Burn outputs are
                    termux-media-scanned when available so Gallery
                    sees them immediately.
  skip-count.py clip.mp4 --from-json sidecar.json --confirmed-total N
                         [--burn out.mp4] [--ledger PATH --record]
ROI is in frame fractions for the body/dark-centroid region.
--record requires --confirmed-total: counters never change silently.
Phone deps: pkg install python ffmpeg python-numpy
"""
import argparse, hashlib, json, os, shutil, subprocess, sys
try:
    import numpy as np
except ImportError:
    sys.exit("skip-count: numpy missing. On Termux: "
             "pkg install python ffmpeg python-numpy")

FPS = 60
W, H = 164, 292  # downscaled gray frames; plenty for a 1-D signal


def load_frames(clip):
    cmd = ["ffmpeg", "-v", "error", "-i", clip, "-vf",
           f"fps={FPS},scale={W}:{H},format=gray", "-f", "rawvideo", "-"]
    raw = subprocess.check_output(cmd)
    n = len(raw) // (W * H)
    if n == 0:
        sys.exit("no video frames decoded")
    return np.frombuffer(raw[:n * W * H], dtype=np.uint8).reshape(n, H, W).astype(float)


def roi(f, x0, y0, x1, y1):
    return f[:, int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]


def smooth(x, k=5):
    return np.convolve(x, np.ones(k) / k, mode="same")


def detrend(x, k=FPS + 1):
    """Remove slow drift (rolling mean, edge-padded). Hop oscillation is
    ~0.3 s; drift from auto-exposure or the jumper settling farther from
    camera is seconds-scale and must not set the prominence scale."""
    pad = np.pad(x, (k // 2, k // 2), mode="edge")
    return x - np.convolve(pad, np.ones(k) / k, mode="valid")


def auto_roi(f):
    """Subject x-range from the frame-diff motion column profile.

    The jumper is where the motion is; a fixed ROI tuned to one clip
    (body left-of-center) read video=0 on Skip 119 (body at x 0.75-0.97,
    feet outside x1=0.80, dark floor dominating the centroid). Returns
    (x0, 0.25, x1, 0.80) in frame fractions, padded, or the legacy
    default when no column stands out (fail loud via the count itself,
    never a silently invented subject)."""
    d = np.abs(np.diff(f, axis=0)).mean(axis=0)
    col = d[int(0.25 * H):int(0.85 * H)].mean(axis=0)
    col = np.convolve(col, np.ones(9) / 9, mode="same")
    if col.max() <= 0:
        return (0.05, 0.30, 0.80, 0.80)
    thr = 0.35 * col.max()
    a = b = int(np.argmax(col))
    while a > 0 and col[a - 1] > thr:
        a -= 1
    while b < len(col) - 1 and col[b + 1] > thr:
        b += 1
    return (round(max(0.0, a / W - 0.08), 3), 0.25,
            round(min(1.0, (b + 1) / W + 0.08), 3), 0.80)


def find_peaks(x, dist, prom):
    """Local maxima with prominence >= prom, greedy min-distance dist."""
    cand = [i for i in range(1, len(x) - 1) if x[i] >= x[i - 1] and x[i] >= x[i + 1]]
    cand = [i for i in cand
            if x[i] - max(x[max(0, i - dist):i + 1].min(), x[i:i + dist + 1].min()) >= prom]
    cand.sort(key=lambda i: -x[i])
    chosen = []
    for i in cand:
        if all(abs(i - j) >= dist for j in chosen):
            chosen.append(i)
    return sorted(chosen)


def signals(f, box):
    x0, y0, x1, y1 = box
    body = roi(f, x0, y0, x1, y1)
    dark = body < 70
    ys = np.arange(body.shape[1])[None, :, None]
    centroid_y = (dark * ys).sum(axis=(1, 2)) / np.maximum(dark.sum(axis=(1, 2)), 1)
    lower = roi(f, x0, max(y0, 0.5), x1, 0.85)
    motion = np.r_[0, np.abs(np.diff(lower, axis=0)).mean(axis=(1, 2))]
    return smooth(centroid_y), smooth(motion)


def active_interval(motion):
    """Sustained high motion-energy envelope; returns (start_s, end_s)."""
    env = smooth(motion, FPS // 2)
    # Hysteresis: runs are seeded where envelope nears plateau (setup
    # movement ramps gradually and must not count as a first rep), then
    # extended at a low threshold so mid-set dips/trips stay inside.
    hi = 0.90 * np.percentile(env, 90)
    lo = 0.55 * np.percentile(env, 90)
    on = np.where(env > lo)[0]
    if len(on) == 0:
        return 0.0, len(motion) / FPS
    runs, start, prev = [], on[0], on[0]
    for i in on[1:]:
        if i - prev > FPS:
            runs.append((start, prev)); start = i
        prev = i
    runs.append((start, prev))
    seeded = []
    for a, b in runs:
        above = np.where(env[a:b + 1] > hi)[0]
        if len(above):
            seeded.append((a + above[0], b))
    if not seeded:
        seeded = runs
    a, b = max(seeded, key=lambda r: r[1] - r[0])
    return a / FPS, b / FPS


def active_intervals(motion):
    """All seeded sustained-motion runs >=1.5 s, merged across <=2 s gaps.

    A trip/restart or a second set must not be dropped just because it is
    shorter than the first set (full-clip failure: only 1.0-44.2 s of a
    67 s clip was counted). Returns list of (start_s, end_s)."""
    env = smooth(motion, FPS // 2)
    hi = 0.90 * np.percentile(env, 90)
    lo = 0.55 * np.percentile(env, 90)
    on = np.where(env > lo)[0]
    if len(on) == 0:
        return [(0.0, len(motion) / FPS)]
    runs, start, prev = [], on[0], on[0]
    for i in on[1:]:
        if i - prev > FPS:
            runs.append((start, prev)); start = i
        prev = i
    runs.append((start, prev))
    seeded = []
    for a, b in runs:
        above = np.where(env[a:b + 1] > hi)[0]
        if len(above):
            seeded.append((a + above[0], b))
    if not seeded:
        seeded = runs
    seeded = [(a, b) for a, b in seeded if b - a >= 1.5 * FPS] or seeded
    merged = [list(seeded[0])]
    for a, b in seeded[1:]:
        if a - merged[-1][1] <= 2 * FPS:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return [(a / FPS, b / FPS) for a, b in merged]


def reset_windows(motion):
    """Trip/restart windows: motion envelope far above the hopping plateau
    (leg lift + rope reset). Full clip: env peaks 3.9 vs p90 2.05 at the
    ~40 s trip; clean excerpt never exceeds 1.15x p90. Reps detected
    inside are ambiguous (centroid rises on a leg lift, not a hop)."""
    env = smooth(motion, FPS // 2)
    thresh = 1.4 * np.percentile(env, 90)
    idx = np.where(env > thresh)[0]
    if len(idx) == 0:
        return []
    runs, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > FPS // 2:
            runs.append((start, prev)); start = i
        prev = i
    runs.append((start, prev))
    return [(a / FPS - 0.2, b / FPS + 0.2) for a, b in runs
            if b - a >= 0.3 * FPS]


def _peaks_in(x, intervals, prom_frac, min_interval=0.25):
    prom = prom_frac * np.percentile(x, 95)
    peaks = find_peaks(x, int(min_interval * FPS), prom)
    return [i / FPS for i in peaks
            if any(a <= i / FPS <= b + 0.2 for a, b in intervals)]


def count_reps(centroid, motion, prom_frac=0.15, min_interval=0.25):
    intervals = active_intervals(motion)
    x = -detrend(centroid)  # airborne = centroid up = peak
    return _peaks_in(x, intervals, prom_frac, min_interval), intervals


def motion_reps(motion, intervals, prom_frac=0.20, min_interval=0.25):
    """Lower-body motion-energy peaks (takeoff/landing transitions).
    On Skip 119 this plateaued at 179-181 across prominence 0.1-0.35
    while the dark centroid (dark shoes on dark floor, feet small)
    slid 149-172; on Skip 118 it reads hops+1 transitions."""
    return _peaks_in(detrend(motion), intervals, prom_frac, min_interval)


def _plateau_spread(counts):
    return (max(counts) - min(counts)) / max(counts) if max(counts) else 1.0


def choose_video_reps(centroid, motion):
    """Pick the video signal with a stable prominence plateau.

    Centroid is primary (true airborne phase); it is trusted only when
    its count barely moves across prominence 0.10/0.20/0.35. Otherwise
    motion peaks win if their plateau is stable. Returns
    (reps, intervals, report_dict)."""
    intervals = active_intervals(motion)
    cent = {pf: _peaks_in(-detrend(centroid), intervals, pf)
            for pf in (0.10, 0.20, 0.35)}
    mot = {pf: motion_reps(motion, intervals, pf)
           for pf in (0.10, 0.20, 0.35)}
    cent_counts = [len(v) for v in cent.values()]
    mot_counts = [len(v) for v in mot.values()]
    cent_spread = _plateau_spread(cent_counts)
    mot_spread = _plateau_spread(mot_counts)
    if cent_counts[0] and cent_spread <= 0.08:
        reps, signal = cent[0.10], "centroid"
    elif mot_counts[1] and mot_spread <= max(0.08, cent_spread):
        reps, signal = mot[0.20], "motion"
    elif cent_counts[0]:
        reps, signal = cent[0.10], "centroid-unstable"
    else:
        reps, signal = mot[0.20], "motion"
    report = {"signal": signal,
              "centroid_counts_by_prom": {str(k): len(v)
                                          for k, v in cent.items()},
              "motion_counts_by_prom": {str(k): len(v)
                                        for k, v in mot.items()},
              "centroid_plateau_spread": round(cent_spread, 3),
              "motion_plateau_spread": round(mot_spread, 3)}
    return reps, intervals, report


AUDIO_BANDS = {  # name: (lo_hz, hi_hz); broadband is mostly gym rumble,
    "broadband": (20, 20000),        # rope whoosh/slap is high-frequency
    "lf_thump": (40, 200),
    "lowmid": (200, 800),
    "mid": (800, 3000),
    "hf_slap": (3000, 8000),
    "vhf_whoosh": (8000, 16000),
}


def audio_channel(clip, reps, active):
    """Second signal from sound. Returns (report_dict, plot_data_or_None).

    Band selection is blind (autocorrelation in the cadence lag range);
    video reps are used only afterward for phase/ETA verification, so the
    audio count is an independent cross-check, not a fit to the answer.
    """
    sr = 48000
    try:
        raw = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", clip, "-vn", "-ac", "1",
             "-ar", str(sr), "-f", "s16le", "-"], stderr=subprocess.DEVNULL)
    except subprocess.CalledProcessError:
        return {"present": False}, None
    if len(raw) < sr:
        return {"present": False}, None
    a = np.frombuffer(raw, dtype=np.int16).astype(float) / 32768
    win, hop = 1024, 240                    # envelope rate 200 Hz
    er = sr / hop
    n = (len(a) - win) // hop
    frames = np.lib.stride_tricks.as_strided(
        a, (n, win), (a.strides[0] * hop, a.strides[0])) * np.hanning(win)
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    fr = np.fft.rfftfreq(win, 1 / sr)
    t = np.arange(n) / er
    if isinstance(active, tuple):
        active = [active]
    a0, b0 = active[0][0], active[-1][1]
    act = np.zeros(len(t), dtype=bool)
    for ia, ib in active:
        act |= (t >= ia) & (t <= ib)

    def envelope(lo, hi):
        m = (fr >= lo) & (fr < hi)
        e = np.log(np.sqrt(power[:, m].mean(1)) + 1e-9)
        return np.convolve(e, np.ones(5) / 5, mode="same")  # 25 ms smooth

    bands = {}
    for name, (lo, hi) in AUDIO_BANDS.items():
        e = envelope(lo, hi)
        x = e[act] - e[act].mean()
        spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
        f = np.fft.rfftfreq(len(x), 1 / er)
        m = (f > 1.0) & (f < 4.5)
        top = float(f[m][np.argmax(spec[m])])
        ac = np.correlate(x, x, "full")[len(x) - 1:]
        ac = ac / ac[0]
        lags = np.arange(len(ac)) / er
        lm = (lags > 0.22) & (lags < 0.8)
        bands[name] = {"env": e, "fft_top_hz": round(top, 2),
                       "autocorr_r": round(float(ac[lm].max()), 3),
                       "autocorr_lag_s": round(float(lags[lm][np.argmax(ac[lm])]), 3)}
    # spectral flux as an extra feature
    flux = np.r_[0, np.maximum(np.diff(np.log(power + 1e-12), axis=0), 0).mean(1)]
    e = np.convolve(flux, np.ones(5) / 5, mode="same")
    x = e[act] - e[act].mean()
    ac = np.correlate(x, x, "full")[len(x) - 1:]; ac = ac / ac[0]
    lags = np.arange(len(ac)) / er; lm = (lags > 0.22) & (lags < 0.8)
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / er); m = (f > 1.0) & (f < 4.5)
    bands["spectral_flux"] = {"env": e, "fft_top_hz": round(float(f[m][np.argmax(spec[m])]), 2),
                              "autocorr_r": round(float(ac[lm].max()), 3),
                              "autocorr_lag_s": round(float(lags[lm][np.argmax(ac[lm])]), 3)}

    best_name = max(bands, key=lambda k: bands[k]["autocorr_r"])
    best = bands[best_name]
    e = best["env"]
    x = e[act] - e[act].mean()
    tt = t[act]
    # blind peak count in active interval + threshold plateau
    counts = {}
    for pf in (0.3, 0.5, 0.8, 1.2):
        counts[str(pf)] = len(find_peaks(x, int(0.22 * er), pf * x.std()))
    pk = [float(tt[i]) for i in find_peaks(x, int(0.22 * er), 0.5 * x.std())]
    plateau = len(set(counts.values())) == 1
    # phase vs video reps + event-triggered average SNR
    offsets = [min(pk, key=lambda p: abs(p - r)) - r for r in reps] if pk and reps else []
    z = (e - e[act].mean()) / e[act].std()
    w = int(0.15 * er)
    segs = [z[int(r * er) - w:int(r * er) + w] for r in reps
            if int(r * er) - w >= 0 and int(r * er) + w < len(z)]
    eta = np.mean(segs, axis=0) if segs else np.zeros(2 * w)
    eta_peak = float(eta.max())
    eta_lag = float((np.argmax(eta) - w) / er)
    rng = np.random.default_rng(0)
    rnd = []
    for _ in range(300):
        rc = rng.uniform(a0 + 0.2, b0 - 0.2, max(len(reps), 1))
        s = [z[int(c * er) - w:int(c * er) + w] for c in rc
             if int(c * er) - w >= 0 and int(c * er) + w < len(z)]
        if s:
            rnd.append(np.mean(s, axis=0).max())
    eta_p = float((np.array(rnd) >= eta_peak).mean()) if rnd else None

    r_ac = best["autocorr_r"]
    confidence = ("high" if r_ac >= 0.5 and plateau else
                  "medium" if r_ac >= 0.35 else "low")
    audio_n, video_n = len(pk), len(reps)
    if confidence == "low":
        verdict = "advisory_only_low_confidence"
    elif abs(audio_n - video_n) <= max(1, round(0.02 * video_n)):
        verdict = "agree"
    elif video_n and abs(audio_n / video_n - 2.0) <= 0.2:
        verdict = "agree_double_under_2to1"
    else:
        verdict = "DISAGREE_flag_for_review"
    report = {
        "present": True, "sample_rate": sr,
        "rms": round(float(np.sqrt((a * a).mean())), 4),
        "bands": {k: {kk: vv for kk, vv in v.items() if kk != "env"}
                  for k, v in bands.items()},
        "best_band": best_name,
        "best_band_fft_top_hz": best["fft_top_hz"],
        "best_band_autocorr_r": r_ac,
        "audio_peak_count_active": audio_n,
        "audio_peak_timestamps_s": [round(p, 2) for p in pk],
        "peak_count_by_prominence_std": counts,
        "plateau_stable": plateau,
        "median_offset_vs_video_rep_s": round(float(np.median(offsets)), 3) if offsets else None,
        "event_triggered_peak_sigma": round(eta_peak, 3),
        "event_triggered_lag_s": round(eta_lag, 3),
        "event_triggered_random_p": round(eta_p, 3) if eta_p is not None else None,
        "confidence": confidence,
        "fusion_verdict": verdict,
    }
    return report, (t, e, pk, best_name)



# ---------------------------------------------------------------------------
# Production layer (v4.4.45): analyze / burn / ledger / dialog parsing.
# Engine above is the validated prototype, unchanged in behavior:
# excerpt 30 video / 30 audio agree; full clip fused 191.
# ---------------------------------------------------------------------------

def analyze(clip, box, sweep=False):
    if not shutil.which("ffmpeg"):
        sys.exit("skip-count: ffmpeg missing. On Termux: "
                 "pkg install python ffmpeg python-numpy")
    if not os.path.isfile(clip):
        sys.exit(f"skip-count: clip not found: {clip}")
    f = load_frames(clip)
    if box is None:
        box = auto_roi(f)
    centroid, motion = signals(f, box)
    reps, intervals, video_signal = choose_video_reps(centroid, motion)
    a, b = intervals[0][0], intervals[-1][1]
    resets = reset_windows(motion)
    in_reset = lambda t: any(ra <= t <= rb for ra, rb in resets)
    reps_clean = [r for r in reps if not in_reset(r)]
    bursts = [i / FPS for i in find_peaks(
        motion - np.median(motion), int(0.25 * FPS),
        0.35 * np.percentile(motion - np.median(motion), 95))
        if a - 0.2 <= i / FPS <= b + 0.3]
    diffs = np.diff(reps) if len(reps) > 1 else np.array([])
    with open(clip, "rb") as fh:
        sha = hashlib.sha256(fh.read()).hexdigest()
    result = {
        "clip": os.path.basename(clip),
        "clip_sha256": sha,
        "engine": "signal-v1",
        "fps_sampled": FPS,
        "duration_s": round(len(f) / FPS, 2),
        "roi": list(box),
        "video_signal": video_signal,
        "active_interval_s": [round(a, 2), round(b, 2)],
        "active_intervals_s": [[round(x, 2), round(y, 2)] for x, y in intervals],
        "reset_windows_s": [[round(x, 2), round(y, 2)] for x, y in resets],
        "proposed_total": len(reps_clean),
        "video_raw_total_incl_reset": len(reps),
        "reps_in_reset_windows_s": [round(r, 2) for r in reps if in_reset(r)],
        "rep_timestamps_s": [round(t, 2) for t in reps],
        "median_interval_s": round(float(np.median(diffs)), 3) if len(diffs) else None,
        "cadence_reps_per_min": round(float(60 / np.median(diffs)), 1) if len(diffs) else None,
        "max_gap_s": round(float(diffs.max()), 2) if len(diffs) else None,
        "motion_burst_crosscheck": {"bursts": len(bursts),
                                    "implied_hops_bursts_minus_1": len(bursts) - 1},
        "confirmed_total": None,
        "manual": False,
        # 120-bucket normalized motion envelope for the debug-burn
        # strip; stored so --from-json burns can draw it too.
        "motion_envelope_120": [round(float(v), 3) for v in (
            np.array_split(smooth(motion, FPS // 2), 120)
            and [seg.max() / max(smooth(motion, FPS // 2).max(), 1e-9)
                 for seg in np.array_split(smooth(motion, FPS // 2), 120)])],
    }
    audio_report, audio_plot = audio_channel(clip, reps_clean, intervals)
    result["audio_channel"] = audio_report
    aud = audio_report.get("audio_peak_timestamps_s", [])
    # Phase-align before matching: centroid airborne peaks sit ~0.05 s
    # before the rope whoosh, motion-transition peaks at a different
    # phase. A fixed +0.05 offset mismatched Skip 119 motion reps and
    # fusion double-counted interior audio (fused 198 vs audio 178).
    # Pick the offset in [-0.25, 0.25] maximizing matches; report it.
    phase_offset = 0.05
    if aud and reps_clean:
        best = (-1, 0.05)
        for off in np.arange(-0.25, 0.251, 0.01):
            n_match = sum(1 for v in reps_clean
                          if min(abs(p - (v + off)) for p in aud) < 0.15)
            if n_match > best[0]:
                best = (n_match, float(off))
        phase_offset = round(best[1], 2)
    used, matched, unmatched_v = set(), [], []
    for v in reps_clean:
        cand = [(abs(p - (v + phase_offset)), j)
                for j, p in enumerate(aud)
                if j not in used and abs(p - (v + phase_offset)) < 0.15]
        if cand:
            used.add(min(cand)[1]); matched.append(v)
        else:
            unmatched_v.append(v)
    unmatched_a = [aud[j] for j in range(len(aud)) if j not in used]
    if matched:
        lo_m, hi_m = matched[0], matched[-1]
        interior_a = [p - phase_offset for p in unmatched_a
                      if lo_m < p < hi_m and not in_reset(p)]
        interior_v = [v for v in unmatched_v if lo_m < v < hi_m]
    else:
        interior_a, interior_v = [], []
    fused = sorted(matched + interior_a + interior_v)
    # Signals agree on count: hops win, no interior additions. Interior
    # single-signal reps only repair a real count disagreement (full
    # Skip 118: video 188 / audio 196 -> fused 191); when both signals
    # are complete but jittery (Skip 119 motion vs audio), adding
    # unmatched interior peaks double-counts (fused 197 vs ~178).
    if (reps_clean and aud
            and abs(len(aud) - len(reps_clean))
            <= max(1, round(0.02 * len(reps_clean)))):
        fused = list(reps_clean)
        interior_a, interior_v = [], []
    # No usable audio: fused falls back to clean video reps, never to 0.
    if not aud:
        fused = list(reps_clean)
    # Video found nothing but audio is strongly periodic at a plausible
    # hop cadence: propose the audio count, still low-review, instead of
    # a silent fused 0 (Skip 119 on-device: video 0 / audio 179, and
    # 179 was right). Weak audio keeps fused at 0 -- fail loud either
    # way, the confirm dialog decides.
    fusion_fallback = None
    if not reps_clean and aud:
        span = max(intervals[-1][1] - intervals[0][0], 1.0)
        cadence = 60.0 * len(aud) / span
        if (audio_report.get("best_band_autocorr_r", 0) >= 0.5
                and 60 <= cadence <= 260):
            fused = [p - phase_offset for p in aud]
            fusion_fallback = "audio_only_video_zero"
    result["fusion"] = {
        "matched_reps": len(matched),
        "unmatched_video_s": [round(v, 2) for v in unmatched_v],
        "unmatched_audio_s": [round(p, 2) for p in unmatched_a],
        "interior_audio_only_counted_s": [round(p + 0.05, 2) for p in interior_a],
        "fused_total_estimate": len(fused),
        "fallback": fusion_fallback,
        "phase_offset_s": phase_offset,
        "fused_rep_timestamps_s": [round(t, 2) for t in fused],
    }
    segs, cur = [], []
    for t in fused:
        if cur and (t - cur[-1] > 0.9 or
                    any(cur[-1] < ra and t > rb for ra, rb in resets)):
            segs.append(cur); cur = []
        cur.append(t)
    if cur:
        segs.append(cur)
    result["segments"] = [{
        "start_s": round(sg[0], 2), "end_s": round(sg[-1], 2),
        "reps": len(sg),
        "cadence_reps_per_min": round(float(60 / np.median(np.diff(sg))), 1)
        if len(sg) > 1 else None,
    } for sg in segs]
    result["max_consecutive_streak"] = max((len(sg) for sg in segs), default=0)
    result["best_rolling_60s_reps"] = max(
        (sum(1 for u in fused if t <= u < t + 60) for t in fused), default=0)
    verdict = audio_report.get("fusion_verdict", "no_audio")
    aconf = audio_report.get("confidence", "low")
    if verdict in ("agree", "agree_double_under_2to1") and aconf == "high":
        conf, label = 0.95, "high"
    elif verdict in ("agree", "agree_double_under_2to1"):
        conf, label = 0.85, "medium-high"
    elif verdict == "DISAGREE_flag_for_review":
        conf, label = 0.5, "low-review"
    else:
        conf, label = 0.7, "medium"
    result["confidence"] = conf
    result["confidence_label"] = label
    if sweep:
        sw = {}
        for pf in [0.1, 0.15, 0.2, 0.25, 0.35, 0.5]:
            for mi in [0.20, 0.25, 0.28]:
                r, _ = count_reps(centroid, motion, pf, mi)
                sw[f"centroid_prom{pf}_minint{mi}"] = len(r)
                sw[f"motion_prom{pf}_minint{mi}"] = len(
                    motion_reps(motion, intervals, pf, mi))
        result["sensitivity_sweep"] = sw
    return result, (centroid, motion, reps, intervals, resets, bursts,
                    audio_plot, aud)


def write_json(obj, path):
    tmp = path + ".tmp"
    with open(tmp, "w") as fh:
        json.dump(obj, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)


# --- ledger: per-clip entries keyed by SHA-256, total computed on read ---
def load_ledger(path):
    if not os.path.exists(path):
        return {"entries": []}
    with open(path) as fh:
        data = json.load(fh)
    if not isinstance(data.get("entries"), list):
        sys.exit(f"skip-count: ledger malformed (no entries list): {path}")
    return data


def ledger_total(data, exclude_sha=None):
    return sum(e["reps"] for e in data["entries"]
               if e["clip_sha256"] != exclude_sha)


def record_ledger(path, sha, reps, manual, recount=False):
    """Returns (status, cumulative_total). status: added|duplicate|replaced."""
    data = load_ledger(path)
    existing = [e for e in data["entries"] if e["clip_sha256"] == sha]
    if existing and not recount:
        return "duplicate", ledger_total(data)
    import datetime
    entry = {"clip_sha256": sha,
             "date": datetime.date.today().isoformat(),
             "reps": int(reps), "engine": "signal-v1",
             "manual": bool(manual)}
    data["entries"] = [e for e in data["entries"]
                       if e["clip_sha256"] != sha] + [entry]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    write_json(data, path)
    return ("replaced" if existing else "added"), ledger_total(data)


# --- burn: drawtext segments, no apostrophes in text (filtergraph bug) ---
def burn_filter(timestamps, confirmed_total, duration_s, style="both",
                cumulative="off", cumulative_total=None, hud=None,
                hud_y=0.10):
    """Build ffmpeg filtergraph text. Live counter increments at each rep
    timestamp (capped at confirmed_total); final holds the total.
    style=f3 is a Minecraft-F3-style debug HUD (top-left, monospace,
    semi-transparent backing): label, reps, time, frame, rolling
    cadence, streak, video/audio counts, fusion verdict/confidence.
    hud carries those fields; every value is real measured data.
    cumulative=public shows cumulative total with final; hidden burns it
    only on the first ~0.05 s (fixed frame, recoverable, not shown in
    normal playback)."""
    if style not in ("live", "final", "both", "f3", "debug"):
        sys.exit(f"skip-count: bad --burn-style {style}")
    if cumulative not in ("off", "public", "hidden"):
        sys.exit(f"skip-count: bad --cumulative {cumulative}")
    # Counter sits hud_y down the frame (default 10%), clear of the
    # episode label/title burned at the very top (Samuel, Dec 28).
    base = ("drawtext=text='{text}':fontsize=h/18:fontcolor=white:"
            "box=1:boxcolor=black@0.55:boxborderw=12:x=w-tw-24:"
            f"y=h*{hud_y:.3f}" ":enable='{enable}'")
    parts = []
    ts = [t for t in timestamps if 0 <= t <= duration_s]
    if style in ("f3", "debug"):
        hud = hud or {}
        label = hud.get("label") or "Skip"
        video_n = hud.get("video", "?")
        audio_n = hud.get("audio", "?")
        verdict = hud.get("verdict", "?")
        conf = hud.get("confidence", "?")
        best_streak = hud.get("best_streak", "?")
        f3 = ("drawtext=text='{text}':font=monospace:"
              f"fontsize=h/{52 if style == 'debug' else 44}:"
              "fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=12:"
              f"x=18:y=h*{hud_y:.3f}:line_spacing=7"
              ":enable='{enable}'")
        # streak/cadence per rep from the timestamps themselves
        bounds = [0.0] + ts + [duration_s]
        for i in range(len(ts) + 1):
            t0, t1 = bounds[i], bounds[i + 1]
            if t1 <= t0:
                continue
            n = min(i, confirmed_total)
            recent = [t for t in ts[:i] if t > t0 - 10.0]
            cad = int(round(6 * len(recent))) if i else 0
            streak = 0
            for j in range(i - 1, -1, -1):
                if j < i - 1 and ts[j + 1] - ts[j] > 0.9:
                    break
                streak += 1
            lines = [label,
                     f"Reps: {n} / {confirmed_total}",
                     f"Time: {t0:.1f} / {duration_s:.1f}s",
                     "Frame: %{n}",
                     f"Cadence: {cad}/min",
                     f"Streak: {streak} (best {best_streak})",
                     f"Video {video_n} Audio {audio_n}",
                     f"Fusion {verdict} {conf}"]
            if style == "debug":
                lines += hud.get("debug_lines", [])
            text = "\n".join(
                str(ln).replace("'", "").replace(":", r"\:")
                for ln in lines)
            parts.append(f3.format(
                text=text, enable=f"between(t,{t0:.2f},{t1:.2f})"))
    if style == "debug":
        hud = hud or {}
        rx0, ry0, rx1, ry1 = hud.get("roi", (0.05, 0.25, 0.95, 0.80))
        # ROI box the counter actually watched (yellow, always on)
        parts.append(
            f"drawbox=x=iw*{rx0:.3f}:y=ih*{ry0:.3f}"
            f":w=iw*{rx1 - rx0:.3f}:h=ih*{ry1 - ry0:.3f}"
            ":color=yellow@0.8:t=4")
        # green ROI flash at each counted rep, cyan inset flash at
        # each audio peak: watch the two signals fire (or not) live.
        def flash(times, inset, color):
            # Chunked: one enable expression with ~180 between() terms
            # blows ffmpeg filtergraph parsing (Cannot allocate memory).
            times = [t for t in times if 0 <= t <= duration_s]
            out = []
            for i in range(0, len(times), 20):
                wins = "+".join(f"between(t,{t:.2f},{t + 0.12:.2f})"
                                for t in times[i:i + 20])
                out.append(
                    f"drawbox=x=iw*{rx0:.3f}+{inset}:y=ih*{ry0:.3f}+{inset}"
                    f":w=iw*{rx1 - rx0:.3f}-{2 * inset}"
                    f":h=ih*{ry1 - ry0:.3f}-{2 * inset}"
                    f":color={color}@0.9:t=6:enable='{wins}'")
            return out
        parts += flash(ts, 0, "lime")
        parts += flash(hud.get("audio_ts", []), 14, "cyan")
        # motion-envelope strip along the bottom (120 buckets from
        # analyze; static drawboxes, no per-frame cost beyond draw)
        env = hud.get("motion_envelope") or []
        for i, v in enumerate(env):
            if v <= 0.01:
                continue
            parts.append(
                f"drawbox=x=iw*{i / len(env):.4f}:y=ih-ih*{0.07 * v:.4f}"
                f":w=iw/{len(env)}+1:h=ih*{0.07 * v:.4f}"
                ":color=white@0.45:t=fill")
    if style in ("live", "both") and ts:
        # REPS 0 until first rep, then n until next rep / end
        parts.append(base.format(text="REPS 0",
                                 enable=f"between(t,0,{ts[0]:.2f})"))
        for i, t in enumerate(ts):
            n = min(i + 1, confirmed_total)
            end = ts[i + 1] if i + 1 < len(ts) else duration_s
            label = f"REPS {n}" + (" DONE" if i == len(ts) - 1
                                    and style == "both" else "")
            parts.append(base.format(
                text=label, enable=f"between(t,{t:.2f},{end:.2f})"))
    if style == "final" or (style == "both" and not ts):
        parts.append(base.format(text=f"REPS {confirmed_total}",
                                 enable=f"between(t,0,{duration_s:.2f})"))
    if cumulative != "off":
        if cumulative_total is None:
            sys.exit("skip-count: --cumulative needs a cumulative total "
                     "(use --ledger or --cumulative-total)")
        cum_y = "h-th-24" if style in ("f3", "debug") else f"h*{hud_y:.3f}"
        cum = ("drawtext=text='TOTAL {n}':fontsize=h/28:fontcolor=white:"
               "box=1:boxcolor=black@0.55:boxborderw=8:x=24:y=" + cum_y +
               ":enable='{enable}'")
        enable = ("between(t,0,0.05)" if cumulative == "hidden"
                  else f"between(t,0,{duration_s:.2f})")
        parts.append(cum.format(n=int(cumulative_total), enable=enable))
    graph = ",".join(parts)
    for p in parts:  # text payloads must never contain apostrophes
        if "text='" not in p:
            continue
        payload = p.split("text='", 1)[1].rsplit("':", 1)[0]
        if "'" in payload:
            sys.exit("skip-count: apostrophe in burn text (known bug)")
    return graph


def media_scan(path):
    """Make a new file in shared storage visible to Gallery at once.
    Samuel could not see the burn preview until it was scanned.
    Guarded + non-fatal: absent on Pi/VM, and a scan failure must
    never fail a burn that already succeeded."""
    exe = shutil.which("termux-media-scan")
    if exe:
        try:
            subprocess.run([exe, os.path.abspath(path)],
                           capture_output=True, timeout=30)
        except Exception:
            pass


def burn_video(clip, out, graph, fast=False):
    if not shutil.which("ffmpeg"):
        sys.exit("skip-count: ffmpeg missing. On Termux: "
                 "pkg install python ffmpeg python-numpy")
    # Graph passed as one -vf arg: filter_script options were removed in
    # newer ffmpeg, and even 200 rep segments stay well under ARG_MAX.
    # fast=True is the preview path: half resolution + veryfast, and
    # Android hardware encode (h264_mediacodec) tried first when this
    # ffmpeg lists it, with automatic libx264 fallback on any failure.
    # Real burn (fast=False) is unchanged: full res, default preset.
    vf = graph
    attempts = [[]]
    if fast:
        vf = "scale=iw/2:ih/2," + graph
        attempts = [["-preset", "veryfast", "-crf", "23"]]
        enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True).stdout
        if "h264_mediacodec" in enc:
            attempts.insert(0, ["-c:v", "h264_mediacodec", "-b:v", "6M"])
    last_err = ""
    for extra in attempts:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", clip,
               "-vf", vf] + extra + ["-c:a", "copy", out]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode == 0 and os.path.getsize(out) > 0:
            media_scan(out)
            return
        last_err = r.stderr.strip()[-400:]
        if os.path.exists(out):
            os.remove(out)
    sys.exit(f"skip-count: burn failed: {last_err}")


def parse_dialog_choice(raw):
    """Parse termux-dialog radio/checkbox JSON. .values is ground truth
    (Flip sends a bogus top-level .index); fall back to .index/.text.
    Returns (index_or_None, text). Dismissed (code -2) -> (None, '')."""
    try:
        d = json.loads(raw)
    except Exception:
        return None, ""
    if d.get("code") == -2:
        return None, ""
    vals = d.get("values")
    if isinstance(vals, list) and vals:
        v = vals[0]
        return v.get("index"), str(v.get("text", ""))
    if isinstance(d.get("index"), int):
        return d["index"], str(d.get("text", ""))
    return None, str(d.get("text", ""))


def main():
    ap = argparse.ArgumentParser(prog="skip-count.py")
    ap.add_argument("clip", nargs="?")
    ap.add_argument("--roi", default="auto",
                    help="auto (motion-profile subject) or x0,y0,x1,y1")
    ap.add_argument("--json", help="write sidecar JSON here")
    ap.add_argument("--from-json", help="reuse a prior sidecar, no recount")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--plot", help="optional signal plot (needs matplotlib)")
    ap.add_argument("--burn", metavar="OUT.mp4")
    ap.add_argument("--burn-style",
                    choices=["live", "final", "both", "f3", "debug"],
                    default="both")
    ap.add_argument("--hud-y", type=float, default=0.10,
                    help="counter/HUD top as frame-height fraction "
                         "(default 0.10, clear of episode label)")
    ap.add_argument("--fast-burn", action="store_true",
                    help="preview encode: half-res, veryfast, "
                         "h264_mediacodec first if available")
    ap.add_argument("--label", help="HUD label for --burn-style f3 "
                    "(default: clip filename stem)")
    ap.add_argument("--cumulative", choices=["off", "public", "hidden"],
                    default="off")
    ap.add_argument("--cumulative-total", type=int)
    ap.add_argument("--confirmed-total", type=int)
    ap.add_argument("--ledger", help="ledger JSON path")
    ap.add_argument("--record", action="store_true",
                    help="record confirmed reps in --ledger (dedupe by hash)")
    ap.add_argument("--recount", action="store_true",
                    help="replace existing ledger entry for this clip")
    ap.add_argument("--parse-dialog", action="store_true",
                    help="read termux-dialog JSON on stdin, print index<TAB>text")
    args = ap.parse_args()

    if args.parse_dialog:
        idx, text = parse_dialog_choice(sys.stdin.read())
        print(f"{'' if idx is None else idx}\t{text}")
        return
    if not args.clip:
        ap.error("clip path required")
    if args.record and args.confirmed_total is None:
        sys.exit("skip-count: --record requires --confirmed-total "
                 "(no silent counter edits)")
    if args.record and not args.ledger:
        sys.exit("skip-count: --record requires --ledger PATH")
    if args.confirmed_total is not None and args.confirmed_total < 0:
        sys.exit("skip-count: --confirmed-total must be >= 0")
    if args.roi == "auto":
        box = None
    else:
        box = tuple(float(v) for v in args.roi.split(","))
        if len(box) != 4:
            sys.exit("--roi needs auto or x0,y0,x1,y1")

    plot_data = None
    if args.from_json:
        with open(args.from_json) as fh:
            result = json.load(fh)
        with open(args.clip, "rb") as fh:
            sha = hashlib.sha256(fh.read()).hexdigest()
        if result.get("clip_sha256") != sha:
            sys.exit("skip-count: sidecar hash does not match clip; recount")
    else:
        result, plot_data = analyze(args.clip, box, sweep=args.sweep)

    fused_ts = result["fusion"]["fused_rep_timestamps_s"]
    proposed = result["fusion"]["fused_total_estimate"]
    confirmed = (args.confirmed_total if args.confirmed_total is not None
                 else proposed)
    manual = args.confirmed_total is not None and confirmed != proposed

    # Ledger first: a duplicate must refuse burn+record, not half-apply.
    status, cumulative = None, args.cumulative_total
    if args.record:
        data = load_ledger(args.ledger)
        dup = any(e["clip_sha256"] == result["clip_sha256"]
                  for e in data["entries"])
        if dup and not args.recount:
            print(json.dumps({"status": "duplicate",
                              "cumulative_total": ledger_total(data)},
                             sort_keys=True))
            sys.exit(3)
        cumulative = ledger_total(data, exclude_sha=result["clip_sha256"]) \
            + confirmed
    elif cumulative is None and args.ledger:
        cumulative = ledger_total(load_ledger(args.ledger),
                                  exclude_sha=result["clip_sha256"]) + confirmed

    if args.burn:
        stem = os.path.splitext(os.path.basename(args.clip))[0]
        ac = result.get("audio_channel", {})
        vs = result.get("video_signal", {})
        fus = result.get("fusion", {})
        def plateau(d):
            return "/".join(str(d.get(k, "?"))
                            for k in ("0.1", "0.2", "0.35"))
        hud = {"label": args.label or stem,
               "video": result.get("proposed_total", "?"),
               "audio": ac.get("audio_peak_count_active", "?"),
               "verdict": ac.get("fusion_verdict", "?"),
               "confidence": result.get("confidence_label", "?"),
               "best_streak": result.get("max_consecutive_streak", "?"),
               "roi": result.get("roi", (0.05, 0.25, 0.95, 0.80)),
               "audio_ts": ac.get("audio_peak_timestamps_s", []),
               "motion_envelope": result.get("motion_envelope_120", []),
               "debug_lines": [
                   f"Signal {vs.get('signal', '?')}",
                   f"Plateau mot {plateau(vs.get('motion_counts_by_prom', {}))}",
                   f"Plateau cent {plateau(vs.get('centroid_counts_by_prom', {}))}",
                   f"Match {fus.get('matched_reps', '?')} "
                   f"unmV{len(fus.get('unmatched_video_s', []))} "
                   f"unmA{len(fus.get('unmatched_audio_s', []))} "
                   f"ph{fus.get('phase_offset_s', '?')}s",
                   f"Audio {ac.get('best_band', '?')} "
                   f"r={ac.get('best_band_autocorr_r', '?')}",
                   f"ROI x{result.get('roi', [0,0,0,0])[0]:.2f}"
                   f"-{result.get('roi', [0,0,0,0])[2]:.2f} "
                   f"y{result.get('roi', [0,0,0,0])[1]:.2f}"
                   f"-{result.get('roi', [0,0,0,0])[3]:.2f}",
               ]}
        graph = burn_filter(fused_ts, confirmed, result["duration_s"],
                            style=args.burn_style,
                            cumulative=args.cumulative,
                            cumulative_total=cumulative, hud=hud,
                            hud_y=args.hud_y)
        burn_video(args.clip, args.burn, graph, fast=args.fast_burn)
        result["burned_output"] = os.path.basename(args.burn)
        result["burn_style"] = args.burn_style
        result["cumulative_mode"] = args.cumulative

    if args.record:
        status, cumulative = record_ledger(
            args.ledger, result["clip_sha256"], confirmed, manual,
            recount=args.recount)
    if args.confirmed_total is not None:
        result["confirmed_total"] = confirmed
        result["manual"] = manual
    if cumulative is not None:
        result["cumulative_total"] = cumulative
    if status:
        result["ledger_status"] = status
    if args.json:
        write_json(result, args.json)
    if args.plot:
        make_plot(args.plot, result, plot_data)
    print(json.dumps(result, indent=2, sort_keys=True))


def make_plot(path, result, plot_data):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        sys.exit("skip-count: --plot needs matplotlib (optional; "
                 "counting and burn do not)")
    if plot_data is None:
        sys.exit("skip-count: --plot needs a fresh count, not --from-json")
    centroid, motion, reps, intervals, resets, bursts, audio_plot, aud = \
        plot_data
    a, b = intervals[0][0], intervals[-1][1]
    t = np.arange(len(centroid)) / FPS
    fig, ax = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    ax[0].plot(t, centroid, lw=1)
    ax[0].plot(reps, [centroid[int(r * FPS)] for r in reps], "ro", ms=4,
               label=f"airborne peaks = reps ({len(reps)})")
    [ax[0].axvspan(x, y, color="green", alpha=0.08) for x, y in intervals]
    [ax[0].axvspan(x, y, color="red", alpha=0.15) for x, y in resets]
    ax[0].set_ylabel("dark centroid y")
    ax[0].legend(loc="upper right"); ax[0].grid(alpha=0.3)
    ax[1].plot(t, motion, lw=1, color="darkorange")
    ax[1].axvspan(a, b, color="green", alpha=0.08)
    ax[1].set_ylabel("lower-body motion")
    ax[1].grid(alpha=0.3)
    if audio_plot:
        at, ae, apk, band_name = audio_plot
        ax[2].plot(at, ae, lw=1, color="seagreen")
        ax[2].plot(apk, [ae[min(int(p * 200), len(ae) - 1)] for p in apk],
                   "go", ms=4, label=f"audio peaks ({len(apk)})")
        for r in reps:
            ax[2].axvline(r, color="red", alpha=0.25, lw=0.8)
        ax[2].set_ylabel(f"audio log-env {band_name}")
        ax[2].legend(loc="upper right"); ax[2].grid(alpha=0.3)
    ax[2].set_xlabel("seconds")
    fig.tight_layout(); fig.savefig(path, dpi=130)


if __name__ == "__main__":
    main()
