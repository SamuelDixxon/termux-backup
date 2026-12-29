#!/usr/bin/env python3
"""Fixture tests for .shortcuts/skip-experiment (stubbed dialog/engine)."""
import json, os, stat, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WIDGET = ROOT / ".shortcuts" / "skip-experiment"
passed = failed = 0

def check(name, cond, extra=""):
    global passed, failed
    if cond: passed += 1; print(f"ok {name}")
    else: failed += 1; print(f"FAIL {name} {extra}")

ENGINE = '''#!/usr/bin/env python3
import json, sys
args = sys.argv[1:]
if "--parse-dialog" in args:
    d = json.load(sys.stdin)
    if d.get("code") == -2: sys.exit(0)
    vals = d.get("values") or []
    if vals: print(f"{vals[0]['index']}\\t{vals[0].get('text','')}")
    elif "index" in d: print(f"{d['index']}\\t{d.get('text','')}")
    sys.exit(0)
print("engine args:", " ".join(args))
open(__import__("os").environ["ENGINE_LOG"], "a").write(" ".join(args) + "\\n")
sidecar = {"proposed_total": 30, "cadence_reps_per_min": 200,
           "confidence_label": "high",
           "audio_channel": {"audio_peak_count_active": 30},
           "fusion": {"fused_total_estimate": 30}}
if "--json" in args:
    json.dump(sidecar, open(args[args.index("--json") + 1], "w"))
if "--burn" in args:
    open(args[args.index("--burn") + 1], "wb").write(b"preview")
if "--sweep" in args: print("sweep plateau 30")
'''

def run_case(dialog_responses, clip=True):
    td = tempfile.mkdtemp()
    home = Path(td); shared = home / "shared"; (shared / "skip").mkdir(parents=True)
    clip_path = shared / "skip" / "clip1.mp4"
    if clip: clip_path.write_bytes(b"fake")
    bin_dir = home / "bin"; bin_dir.mkdir()
    engine = home / "engine.py"; engine.write_text(ENGINE)
    (home / "responses.json").write_text(json.dumps(dialog_responses))
    dialog = bin_dir / "termux-dialog"
    dialog.write_text(f'''#!/usr/bin/env python3
import json, os
p = "{home}/responses.json"; n_file = "{home}/n"
n = int(open(n_file).read()) if os.path.exists(n_file) else 0
open(n_file, "w").write(str(n + 1))
open("{home}/dialog.log", "a").write(" ".join(__import__("sys").argv[1:]) + "\\n")
resp = json.load(open(p))
print(json.dumps(resp[min(n, len(resp) - 1)]))
''')
    for name, body in [("termux-toast", "exit 0"),
                       ("termux-clipboard-set", f'cat > "{home}/clipboard.txt"')]:
        p = bin_dir / name; p.write_text(f"#!/bin/sh\n{body}\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    dialog.chmod(dialog.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
               HOME=str(home), SKIP_EXPERIMENT_ENGINE=str(engine),
               SKIP_EXPERIMENT_SHARED=str(shared),
               SKIP_EXPERIMENT_STATE=str(home / "state"),
               ENGINE_LOG=str(home / "engine.log"))
    r = subprocess.run(["bash", str(WIDGET)], env=env,
                       capture_output=True, text=True, timeout=60)
    return home, clip_path, r

flip = lambda i: {"code": -1, "text": "[x]", "index": 17,
                  "values": [{"index": i, "text": "x"}]}
dismissed = {"code": -2, "text": "", "values": []}

# 1. Count mode, Flip dialog shape (.values wins over bogus index 17)
home, clip, r = run_case([flip(0), flip(0), flip(0)])
check("count exit 0", r.returncode == 0, r.stderr)
check("count summary", "Fused 30" in r.stdout, r.stdout)
cb = (home / "clipboard.txt").read_text() if (home / "clipboard.txt").exists() else ""
check("clipboard payload", "mode=count" in cb and "engine args:" in cb, cb[:200])
check("no ledger", not list(home.rglob("skip_reps.json")))

# 2. Sweep dispatch
home, clip, r = run_case([flip(0), flip(1), flip(0)])
log = (home / "engine.log").read_text() if (home / "engine.log").exists() else ""
check("sweep flag", "--sweep" in log, log)

# 3. JSON sidecar mode writes beside clip
home, clip, r = run_case([flip(0), flip(2), flip(0)])
check("sidecar written", (clip.parent / "clip1.skip-experiment.json").exists())

# 4. Burn preview: new file, original intact, no overwrite on rerun name
home, clip, r = run_case([flip(0), flip(3), flip(0)])
prev = clip.parent / "clip1_skip-preview.mp4"
check("preview written", prev.exists() and clip.read_bytes() == b"fake")
check("burn no ledger args", "--record" not in (home / "engine.log").read_text())

# 5. Timing mode reports elapsed
home, clip, r = run_case([flip(0), flip(4), flip(0)])
check("timing elapsed", "s)" in r.stdout and "Fused 30" in r.stdout, r.stdout)

# 6. Cancel at clip picker: clean exit, engine never runs, no writes
home, clip, r = run_case([dismissed])
check("cancel exit 0", r.returncode == 0, r.stderr)
check("cancel no engine", not (home / "engine.log").exists())
check("cancel no sidecar", not list(home.rglob("*.skip-experiment.json")))

# 7. Cancel at mode picker
home, clip, r = run_case([flip(0), dismissed])
check("mode cancel clean", r.returncode == 0 and not (home / "engine.log").exists())

# 8. No clips: loud failure
home, clip, r = run_case([flip(0)], clip=False)
check("no clips loud", r.returncode == 1 and "No skip/Camera clips" in r.stderr, r.stderr)

# 9. v4.4.48: debug preview style + fast-burn flag dispatch
home, clip, r = run_case([flip(0), flip(3), flip(2)])
log = (home / "engine.log").read_text() if (home / "engine.log").exists() else ""
check("debug style dispatched", "--burn-style debug" in log, log)
check("preview fast-burn flag", "--fast-burn" in log, log)

print(f"{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
