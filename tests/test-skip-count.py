#!/usr/bin/env python3
"""Fixture tests for lib/skip-count.py (no clips, no phone needed).
Run: python3 tests/test-skip-count.py"""
import importlib.util, json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "skip_count", os.path.join(ROOT, "lib", "skip-count.py"))
sc = importlib.util.module_from_spec(spec); spec.loader.exec_module(sc)
fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

with tempfile.TemporaryDirectory() as td:
    led = os.path.join(td, "skip_reps.json")
    st, tot = sc.record_ledger(led, "aaa", 30, False)
    check("ledger add", st == "added" and tot == 30)
    st, tot = sc.record_ledger(led, "aaa", 30, False)
    check("ledger dedupe by hash", st == "duplicate" and tot == 30)
    st, tot = sc.record_ledger(led, "bbb", 191, True)
    check("ledger cumulative computed", st == "added" and tot == 221)
    st, tot = sc.record_ledger(led, "aaa", 31, True, recount=True)
    check("ledger recount replaces", st == "replaced" and tot == 222)

# dialog parse: Flip shape, bogus top-level index, .values is truth
flip = json.dumps({"code": -1, "text": "[c]", "index": 17,
                   "values": [{"index": 2, "text": "c"}]})
check("dialog .values wins over bogus .index",
      sc.parse_dialog_choice(flip) == (2, "c"))
check("dialog dismissed", sc.parse_dialog_choice('{"code":-2}') == (None, ""))
check("dialog legacy index",
      sc.parse_dialog_choice('{"code":-1,"index":1,"text":"b"}') == (1, "b"))

# burn filter: segments, no apostrophes in text, hidden fixed frame
g = sc.burn_filter([1.0, 1.3, 1.6], 3, 2.0, style="both",
                   cumulative="hidden", cumulative_total=221)
check("burn live segments", g.count("drawtext") == 5
      and "REPS 3 DONE" in g and "between(t,1.30,1.60)" in g)
check("burn hidden cumulative first frame",
      "TOTAL 221" in g and "between(t,0,0.05)" in g)
payloads = [p.split("text='", 1)[1].split("'", 1)[0]
            for p in g.split(",drawtext") ]
check("burn text no apostrophes", all("'" not in p for p in payloads))
g2 = sc.burn_filter([], 42, 10.0, style="final", cumulative="public",
                    cumulative_total=100)
check("burn final+public", "REPS 42" in g2 and "TOTAL 100" in g2)

# CLI errors are loud
def run(*a):
    return subprocess.run([sys.executable,
                           os.path.join(ROOT, "lib", "skip-count.py"), *a],
                          capture_output=True, text=True)
r = run("clip.mp4", "--bogus")
check("unknown arg errors", r.returncode != 0)
r = run("clip.mp4", "--record", "--ledger", "/tmp/x.json")
check("record without confirmed errors",
      r.returncode != 0 and "no silent" in r.stderr + r.stdout)
r = run("/nonexistent/clip.mp4")
check("missing clip errors loud",
      r.returncode != 0 and "not found" in r.stderr + r.stdout)
r = subprocess.run([sys.executable,
                    os.path.join(ROOT, "lib", "skip-count.py"),
                    "--parse-dialog"], input=flip,
                   capture_output=True, text=True)
check("parse-dialog CLI", r.stdout.strip() == "2\tc")

# --- v4.4.47: auto-ROI, detrended centroid, motion fallback, F3 HUD ---
import numpy as np
# synthetic frames: dark block hopping at x 0.8 (right of legacy ROI)
n = 60 * 12
f = np.full((n, sc.H, sc.W), 200.0)
for i in range(n):
    lift = int(6 * abs(np.sin(np.pi * i / 18)))  # hop every 0.3 s
    f[i, 150 - lift:190 - lift, 125:145] = 30
box = sc.auto_roi(f)
check("auto_roi finds right-side subject", box[0] > 0.5 and box[2] > 0.85)
cent, mot = sc.signals(f, box)
reps, iv, sig = sc.choose_video_reps(cent, mot)
check("synthetic right-side hops counted", 36 <= len(reps) <= 44)
# drift must not bury oscillation: centroid ramping +40 px over clip
t = np.arange(n) / 60
cent_drift = 100 + 40 * t / t[-1] - 1.5 * np.abs(np.sin(np.pi * t / 0.3))
reps_d, _ = sc.count_reps(cent_drift, mot)
check("detrended centroid survives drift", len(reps_d) >= 30)
# flat centroid + periodic motion -> motion signal wins
reps_m, _, sig_m = sc.choose_video_reps(np.full(n, 100.0), mot)
check("motion fallback when centroid flat",
      sig_m["signal"] == "motion" and len(reps_m) >= 30)
# F3 HUD filter
g3 = sc.burn_filter([1.0, 1.3, 1.6], 3, 2.0, style="f3",
                    cumulative="hidden", cumulative_total=221,
                    hud={"label": "Skip 119", "video": 176, "audio": 178,
                         "verdict": "agree", "confidence": "medium-high",
                         "best_streak": 176})
check("f3 hud lines", "Skip 119" in g3 and "Reps\\: 3 / 3" in g3
      and "Frame\\: %{n}" in g3 and "Cadence\\:" in g3
      and "Video 176 Audio 178" in g3 and "font=monospace" in g3)
check("f3 hidden cumulative bottom-left",
      "TOTAL 221" in g3 and "between(t,0,0.05)" in g3 and "y=h-th-24" in g3)
payloads3 = [p.split("text='", 1)[1].rsplit("':", 1)[0]
             for p in g3.split(",drawtext")]
check("f3 text no apostrophes", all("'" not in p for p in payloads3))

# --- v4.4.48: hud-y position, debug style, media scan, fast burn ---
g4 = sc.burn_filter([1.0, 1.3], 2, 2.0, style="live")
check("live counter lowered to hud-y 0.10", "y=h*0.100" in g4)
g5 = sc.burn_filter([1.0, 1.3], 2, 2.0, style="f3", hud_y=0.12,
                    hud={"label": "Skip 119"})
check("f3 hud-y configurable", "y=h*0.120" in g5)
g6 = sc.burn_filter([1.0, 1.3, 1.6], 3, 2.0, style="debug",
                    hud={"label": "Skip 119", "video": 178, "audio": 178,
                         "verdict": "agree", "confidence": "medium-high",
                         "best_streak": 178,
                         "roi": [0.463, 0.25, 1.0, 0.8],
                         "audio_ts": [1.05, 1.35, 1.65],
                         "motion_envelope": [0.2, 0.9, 0.5, 1.0],
                         "debug_lines": ["Signal motion motion 181/180/180 cent 170/161/147",
                                         "Match 156 unmV 22 unmA 22 phase 0.03s",
                                         "Audio hf_slap r=0.778 ROI x0.46-1.00 y0.25-0.80"]})
check("debug roi box", "drawbox=x=iw*0.463" in g6 and "color=yellow" in g6)
check("debug rep+audio flashes",
      "color=lime" in g6 and "color=cyan" in g6
      and "between(t,1.00,1.12)" in g6)
check("debug diagnostic lines",
      "Signal motion" in g6 and "Match 156" in g6 and "hf_slap" in g6)
check("debug motion strip", g6.count("t=fill") == 4)
payloads6 = [p.split("text='", 1)[1].rsplit("':", 1)[0]
             for p in g6.split(",drawtext") if "text='" in p]
check("debug text no apostrophes", all("'" not in p for p in payloads6))
# media_scan: guarded, non-fatal when absent; called when present
sc.media_scan("/nonexistent/out.mp4")  # must not raise
check("media_scan absent is non-fatal", True)
with tempfile.TemporaryDirectory() as td:
    marker = os.path.join(td, "scanned.txt")
    stub = os.path.join(td, "termux-media-scan")
    with open(stub, "w") as fh:
        fh.write(f"#!/bin/sh\necho \"$1\" > {marker}\n")
    os.chmod(stub, 0o755)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = td + ":" + old_path
    try:
        sc.media_scan(os.path.join(td, "out.mp4"))
    finally:
        os.environ["PATH"] = old_path
    check("media_scan invoked when present",
          os.path.exists(marker) and "out.mp4" in open(marker).read())
# fast burn renders (half-res) and scans; skip if ffmpeg absent
if sc.shutil.which("ffmpeg"):
    with tempfile.TemporaryDirectory() as td:
        src = os.path.join(td, "in.mp4"); out = os.path.join(td, "out.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc=size=320x568:rate=30:duration=1",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                        "-shortest", src], check=True)
        graph = sc.burn_filter([0.3, 0.6], 2, 1.0, style="debug",
                               hud={"label": "T", "roi": [0.1, 0.25, 0.9, 0.8],
                                    "audio_ts": [0.35, 0.65],
                                    "motion_envelope": [0.5, 1.0],
                                    "debug_lines": ["Signal motion"]})
        sc.burn_video(src, out, graph, fast=True)
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams",
                                "v:0", "-show_entries", "stream=width,height",
                                "-of", "csv=p=0", out],
                               capture_output=True, text=True).stdout.strip()
        check("fast burn half-res output " + probe, probe == "160,284")

print(f"\n{len(fails)} failures")
sys.exit(1 if fails else 0)
