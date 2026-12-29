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

print(f"\n{len(fails)} failures")
sys.exit(1 if fails else 0)
