#!/usr/bin/env python3
"""Signal-only jump-rope rep counter (v4.4.45; design: docs/skip-count.md).

Counts hops (not rope passes) from a tripod clip:
  primary signal  = vertical centroid of dark pixels (shorts/shoes) in a
                    body ROI; each airborne phase is one trough peak.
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
  skip-count.py clip.mp4 --burn out.mp4 [--burn-style live|final|both]
                         [--cumulative off|public|hidden]
                         [--confirmed-total N] [--ledger PATH --record]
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


def count_reps(centroid, motion, prom_frac=0.35, min_interval=0.25):
    intervals = active_intervals(motion)
    x = -(centroid - np.median(centroid))  # airborne = centroid up = peak
    prom = prom_frac * np.percentile(x, 95)
    peaks = find_peaks(x, int(min_interval * FPS), prom)
    reps = [i / FPS for i in peaks
            if any(a <= i / FPS <= b + 0.2 for a, b in intervals)]
    return reps, intervals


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
    centroid, motion = signals(f, box)
    reps, intervals = count_reps(centroid, motion)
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
    }
    audio_report, audio_plot = audio_channel(clip, reps_clean, intervals)
    result["audio_channel"] = audio_report
    aud = audio_report.get("audio_peak_timestamps_s", [])
    used, matched, unmatched_v = set(), [], []
    for v in reps_clean:
        cand = [(abs(p - (v + 0.05)), j) for j, p in enumerate(aud)
                if j not in used and abs(p - (v + 0.05)) < 0.15]
        if cand:
            used.add(min(cand)[1]); matched.append(v)
        else:
            unmatched_v.append(v)
    unmatched_a = [aud[j] for j in range(len(aud)) if j not in used]
    if matched:
        lo_m, hi_m = matched[0], matched[-1]
        interior_a = [p - 0.05 for p in unmatched_a
                      if lo_m < p < hi_m and not in_reset(p)]
        interior_v = [v for v in unmatched_v if lo_m < v < hi_m]
    else:
        interior_a, interior_v = [], []
    fused = sorted(matched + interior_a + interior_v)
    # No usable audio: fused falls back to clean video reps, never to 0.
    if not aud:
        fused = list(reps_clean)
    result["fusion"] = {
        "matched_reps": len(matched),
        "unmatched_video_s": [round(v, 2) for v in unmatched_v],
        "unmatched_audio_s": [round(p, 2) for p in unmatched_a],
        "interior_audio_only_counted_s": [round(p + 0.05, 2) for p in interior_a],
        "fused_total_estimate": len(fused),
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
        for pf in [0.15, 0.2, 0.25, 0.35, 0.5, 0.65]:
            for mi in [0.20, 0.25, 0.28]:
                r, _ = count_reps(centroid, motion, pf, mi)
                sw[f"prom{pf}_minint{mi}"] = len(r)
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
                cumulative="off", cumulative_total=None):
    """Build ffmpeg filtergraph text. Live counter increments at each rep
    timestamp (capped at confirmed_total); final holds the total.
    cumulative=public shows cumulative total with final; hidden burns it
    only on the first ~0.05 s (fixed frame, recoverable, not shown in
    normal playback)."""
    if style not in ("live", "final", "both"):
        sys.exit(f"skip-count: bad --burn-style {style}")
    if cumulative not in ("off", "public", "hidden"):
        sys.exit(f"skip-count: bad --cumulative {cumulative}")
    base = ("drawtext=text='{text}':fontsize=h/18:fontcolor=white:"
            "box=1:boxcolor=black@0.55:boxborderw=12:x=w-tw-24:y=24"
            ":enable='{enable}'")
    parts = []
    ts = [t for t in timestamps if 0 <= t <= duration_s]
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
        cum = ("drawtext=text='TOTAL {n}':fontsize=h/28:fontcolor=white:"
               "box=1:boxcolor=black@0.55:boxborderw=8:x=24:y=24"
               ":enable='{enable}'")
        enable = ("between(t,0,0.05)" if cumulative == "hidden"
                  else f"between(t,0,{duration_s:.2f})")
        parts.append(cum.format(n=int(cumulative_total), enable=enable))
    graph = ",".join(parts)
    for p in parts:  # text payloads must never contain apostrophes
        payload = p.split("text='", 1)[1].split("'", 1)[0]
        if "'" in payload:
            sys.exit("skip-count: apostrophe in burn text (known bug)")
    return graph


def burn_video(clip, out, graph):
    if not shutil.which("ffmpeg"):
        sys.exit("skip-count: ffmpeg missing. On Termux: "
                 "pkg install python ffmpeg python-numpy")
    # Graph passed as one -vf arg: filter_script options were removed in
    # newer ffmpeg, and even 200 rep segments stay well under ARG_MAX.
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", clip,
           "-vf", graph, "-c:a", "copy", out]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(out):
            os.remove(out)
        sys.exit(f"skip-count: burn failed: {r.stderr.strip()[-400:]}")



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
    ap.add_argument("--roi", default="0.05,0.30,0.80,0.80")
    ap.add_argument("--json", help="write sidecar JSON here")
    ap.add_argument("--from-json", help="reuse a prior sidecar, no recount")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--plot", help="optional signal plot (needs matplotlib)")
    ap.add_argument("--burn", metavar="OUT.mp4")
    ap.add_argument("--burn-style", choices=["live", "final", "both"],
                    default="both")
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
    box = tuple(float(v) for v in args.roi.split(","))
    if len(box) != 4:
        sys.exit("--roi needs x0,y0,x1,y1")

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
        graph = burn_filter(fused_ts, confirmed, result["duration_s"],
                            style=args.burn_style,
                            cumulative=args.cumulative,
                            cumulative_total=cumulative)
        burn_video(args.clip, args.burn, graph)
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
