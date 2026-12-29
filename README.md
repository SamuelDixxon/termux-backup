# termux-backup · Content Pipeline

![Shell](https://img.shields.io/badge/shell-bash-89e051?style=flat-square)
![Python](https://img.shields.io/badge/python-3.x-3572A5?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Android%20%2F%20Termux-brightgreen?style=flat-square)
![Devices](https://img.shields.io/badge/devices-S23%2B%20%7C%20Pixel%209a%20%7C%20ZFlip7-blue?style=flat-square)

A session-driven, multi-source content pipeline running entirely on Android via Termux.
No laptop. No cloud subscription. 25 min manual post-shoot workflow reduced to under 4 min automated.

> Built by **Samuel Dixon** -- Product Test Engineer, Austin TX
> linktr.ee/sdixoninvesting -- @sdixoninvesting

---

## Why This Project

This started as a personal content pipeline and became a running exercise in
the same discipline I used in semiconductor product/test engineering,
applied to consumer Android hardware instead of a DUT:

- **System design** -- a 5-stage pipeline (capture routing -> zip archival ->
  cross-device sync -> metadata tagging -> long-term storage) with a shared
  JSON schema (`segments_data.json`) as the single source of truth every
  stage reads and writes.
- **Automation, not scripts** -- Bash/Python tooling that moves files,
  drives `ffmpeg` for thumbnail labeling and video composition, manages
  clipboard/metadata state, and talks to Android's dialog/media APIs
  through Termux, with no laptop or cloud service involved.
- **Debugging methodology** -- most of the real engineering here happened
  in a string of `set -x` trace-driven debugging sessions that found and
  fixed actual production bugs: a classic bash argument-parsing footgun
  (`for arg in "$@"` desyncing from `shift`), a silent-failure anti-pattern
  that made every ffmpeg error look identical to success, a process hang
  caused by ffmpeg's own interactive stdin listener, and race conditions
  specific to Android's FUSE-mounted shared storage. See
  [docs/debugging.md](docs/debugging.md) for the full list, kept honest
  rather than cleaned up after the fact.
- **Cross-device empirical testing** -- `hwbench` runs an identical test
  matrix (software vs. MediaCodec hardware encode/decode, N repeated
  trials, mean/stdev) on a Samsung Exynos device and a Google Tensor
  device, producing comparable CSVs instead of trusting vendor claims or
  forum reports.
- **Process improvement, measured** -- the original manual post-shoot
  workflow (25 minutes) is now under 4 minutes automated, and every
  refactor in this repo's history exists because duplicating logic across
  files caused real bugs to go half-fixed -- consolidated to single
  sources of truth once that became clear.

---

## Active Work

What I'm building and measuring right now, in the open:

- **hwbench2 -- a hardware encode benchmark run like a real experiment.**
  The original `hwbench` showed MediaCodec results were worth questioning;
  the sequel is a formal DOE: 3 handsets × H.264/HEVC × software/hardware
  encode, 5 trials + 10 sustained thermal runs per cell (180 runs), with
  controls for battery state, thermals, and background activity.
  Scripts and experiment plan live in [hwbench2/](hwbench2/) — drafted,
  on-device validation is next.
  ([docs/hwbench.md](docs/hwbench.md) covers the original harness.)
- **Deliberate practice, published.** Weekly build blocks turn phone time
  into terminal-emulator craft: one experiment, one write-up, one
  résumé-ready artifact at a time. This README refactor was the first.

---

## Cross-device sync

Three phones share one repo, so sync is designed to make conflicts
structurally impossible rather than resolved after the fact:

- **Rebase before push** — phones fast-forward onto `origin/main`; history
  stays linear, no merge commits.
- **One sync log per device** (`sync_history_<device>.csv`) — git detects
  conflicts at file granularity, so one file per writer means two phones
  can never write the same bytes. (The old shared `sync_history.csv` was
  split per-device on 2026-10-04; full history via
  `cat sync_history_*.csv`.)
- **Max-wins counter merges** — `segments_data.json` conflicts auto-resolve
  with the higher episode counter winning; anything else refuses and asks
  a human.

## Nightly sync + Pi backup

`nightly-sync` runs at most once a day when the phone is on unmetered
network and charging (`schedule-sync` registers it with
`termux-job-scheduler`). After the GitHub round trip it incrementally
backs up Export zips to a Raspberry Pi SSD over SSH — most nights that
is just the new zips, and away from home it skips quietly.

```mermaid
flowchart TD
    A["termux-job-scheduler<br/>unmetered network + charging"] --> B["1/3 sync-in"]
    B <--> C[("GitHub repo")]
    B --> D["2/3 backup-all"]
    D --> C
    D --> E{"3/3 Pi reachable<br/>over SSH?"}
    E -- "no (away / Pi off)" --> F["Quiet skip, logged"]
    E -- yes --> G{"SSD mounted<br/>on the Pi?"}
    G -- no --> H["Log + notification"]
    G -- yes --> I["Incremental rsync of Export zips<br/>to Pi SSD termux-backup/Export"]
    I -- failure --> H
    I -- success --> J["Done, logged"]
```

Details: [docs/scheduling.md](docs/scheduling.md). Manual test at home:
`bash ~/termux-backup/lib/transfer-export --pi` (deploy with `sync-in`
first). The Pi address is one config line in `lib/transfer-export`.

### Potential improvements

Not implemented, roughly in priority order:

1. **Stable Pi address** — router DHCP reservation, or mDNS/stable
   hostname, so the configured address survives reboots.
2. **Tailscale transport** — replace the LAN address so uploads work
   from other networks, not only at home.
3. **Auto-zip before the Pi step** — zip hot/changed segments first;
   today only zips already in Export/ sync.
4. **Retention policy for old dated zips** on the SSD — decide what to
   keep before any pruning; never auto-delete without an explicit policy.
5. **Hash manifest / periodic verification** on the Pi, so silent
   corruption is caught instead of assumed away.
6. **SSD free-space/health alert** before a full or failing drive turns
   into a failed backup.
7. **Second phone setup** — SSH key and config so the other phone can
   back up to the Pi too.

## Storage cleanup

Burning a label keeps the original clip in `<segment>/.burned_originals/`
as insurance, and originals pile up fast -- on 2026-11-15 the phone held
2.7 GB across 15 segment folders, 2.2 GB of it originals. `clean-storage`
is the standalone tool that reclaims it (no git, no network, so it works
even when a backup can't run):

- **Report** -- per-segment labeled + originals counts and sizes, biggest
  first. Only folders named after a real segment in `segments_data.json`
  are listed, so stock Android dirs (DCIM, Download, ...) stay out.
- **Originals** -- files in `.burned_originals/` older than 7 days are
  auto-deleted, no prompt (the labeled copy is what gets archived, so the
  original is redundant insurance past that window). Emptied dirs drop.
- **Labeled** -- files older than 30 days are offered in a pick-list,
  oldest first, showing the episode number parsed from the filename.
  Only what you pick is deleted. Labeled files are never auto-deleted.
  Only files already in an Export/ zip are offered; anything else is
  listed as not backed up, never offered.

```bash
clean-storage --dry-run        # preview: report + what would be deleted
clean-storage                  # report + purge + pick-list
clean-storage climb grip       # limit the run to those segments
clean-storage --auto           # totals + originals only; what backup-all calls
```

One bug worth knowing: `~/storage/shared` is a symlink on Termux, and GNU
`find` does not descend into a symlinked starting point, so the first
version reported zero folders on the phone. The scan root is resolved
with `readlink -f` before any `find` runs
([docs/debugging.md](docs/debugging.md)).

## Skip rep counter

`skip-count` counts jump-rope reps in a tripod clip on the phone —
no ML model, no cloud. Two independent signals (video + audio) count
the same hops, you confirm or correct the total, and it can burn a
live counter into the video. Confirmed reps go in a per-clip ledger;
episode numbering is untouched. First on-device run found a real bug
(body outside a fixed region of interest, video read 0 while audio
read 179 — and 179 was right); the fix and the validation numbers are
in [docs/skip-count.md](docs/skip-count.md).

```mermaid
flowchart TD
    A["Tripod clip<br/>feet in frame"] --> B["Video: auto-ROI finds<br/>where the motion is"]
    A --> C["Audio: FFT band envelopes<br/>rope whoosh pulses per hop"]
    B --> D["Centroid vs motion-energy<br/>stable-plateau signal wins"]
    C --> E["Best band picked blind<br/>by autocorrelation"]
    D --> F{"Fusion: phase-align,<br/>match peaks"}
    E --> F
    F --> G["Confirm / edit / cancel<br/>cancel writes nothing"]
    G --> H["Optional burn: live / F3 HUD /<br/>F3 debug / final total"]
    G --> I["Ledger entry by clip SHA-256<br/>cumulative total computed on read"]
```

**Use it:** `pkg install python ffmpeg python-numpy`, `sync-in`, then
tap the **skip-count** widget: pick a recent skip/Camera clip, review
video / audio / fused counts, Accept / Edit total / Cancel, pick a
burn style. **skip-experiment** is the same engine with no ledger
writes — count only, stability sweep, JSON sidecar, burn preview
(fast half-res, media-scanned so Gallery sees it), timing run.

**Burn styles:** live counter, final total, both, `f3` (Minecraft-F3
debug HUD: reps, time, frame, cadence, streak, video/audio, fusion
verdict), and `debug` (F3 plus the counting diagnostics drawn on the
frame — ROI box, green flash per counted rep, cyan flash per audio
peak, plateau counts, motion-envelope strip). Reading the debug HUD:
a flat plateau line (e.g. motion 180/178/178) means that signal's
count barely moves when the detection threshold changes, so it is
trusted; a sliding line (centroid 172/164/149) is why the other
signal won. Green and cyan flashes firing together = the two signals
agree hop by hop.

**Limits, honestly:** tripod framing with feet in frame; the ROI box
is chosen once per clip from where motion is and does not follow you
if you drift across the frame mid-set (dynamic options are weighed in
[docs/skip-count.md](docs/skip-count.md)); counting is post-hoc, not
real-time while filming (signal selection and fusion need the whole
clip); dark clothing on a dark floor weakens the centroid signal
(the motion fallback covers the known case); a soft rope on carpet
can kill the audio whoosh, and audio then degrades to advisory
instead of false-flagging.

## Layout after the declutter (v4.4.32–v4.4.36)

Five releases in November 2026 reorganized where everything lives, so the
Termux widget list is entry points only:

- **`.shortcuts/` = widget entry points only** (15 files). Everything in
  this folder renders as a widget row, so nothing else lives here — no
  libraries, no state, no docs. The rare tools sit behind one launcher
  row, `toolbox` (v4.4.36): a dialog picker for the tools in `lib/`.
- **Shared code in `lib/`** — `video-utils.sh`, `merge-counters`,
  `segment_manager.py`, `seg_alias.py`, plus (since v4.4.36) the rare
  tools `schedule-sync`, `transfer-export`, `clean-session`, `pi-check`,
  `tools` and the scheduler-run `nightly-sync`. On the phone the scripts reference
  it at `$HOME/termux-backup/lib/`, straight from the git clone; sync-in's
  pull keeps it fresh, no mirror step.
- **Live state is phone-local** in `~/.termux-backup-state/` —
  `session.json`, `week_recap_state.json`, nightly-sync logs, the pi-check
  probe. The episode counters' repo home is `state/segments_data.json`;
  sync-in and backup-all copy it across the boundary with max-wins merges,
  so counters only ever increase.
- **`org-camera-album` is a thin wrapper** for `org-media --camera-album`
  (sweep Camera + Edits into a new folder). Other scopes go through
  `org-media --source` (`camera`, `screenshots`, `downloads`, `edits`,
  comma-separated for multi-source).
- **Retired, recoverable from git history:** `legacy/` (v4.4.32), the
  standalone `org-camera-album` script (v4.4.33), and the chain scripts
  `pipeline` + `content-pipeline-segment-first` (v4.4.35, unused — the
  stages still run individually). The `mkshot`/`mkshot_burn` helpers
  survive as `.bashrc` functions (aliases `mks`/`mksb`).

Version-by-version detail: [docs/changelog.md](docs/changelog.md).

## Tools

Widget entry points live in `.shortcuts/` (Termux:Widget-ready) and self-describe
via `# SUMMARY:` / `# GROUP:` header lines. Shared code lives in `lib/` and runs
straight from the repo clone; live state (counters, session) lives on-device in
`~/.termux-backup-state/` (repo home: `state/`). On-device, `tools` renders this
inventory grouped; on login the shell prints a one-line banner and only
mentions what's new since your last session.

**Pipeline** — `manager` (hashtag CRUD). The chain scripts `pipeline` and `content-pipeline-segment-first` were retired in v4.4.35 (unused — the stages still run individually via the stage aliases in .bashrc)

**Media** — `org-camera-album` (wrapper for org-media --camera-album: move DCIM/Camera + Edits into a new folder) · `org-media` (organize Camera/Screenshots/Downloads/Edits with filters + dry-run; no-arg = original behavior) · `org-camera-album-burn.sh` (organize into a segment + burn sequential thumbnails) · `burn_thumb.sh` (burn text labels onto video) · `skip-count` (count jump-rope reps video+audio, confirm, burn live counter; engine in lib/, see docs/skip-count.md) · `skip-experiment` (same engine, experiment modes count/sweep/json/burn-preview/timing, no ledger writes) · `tapestry` (NxN clip grid) · `sandwich` (stitch clips into one reel) · `video-utils.sh` (shared ffmpeg helpers, in lib/)

**Backup & sync** — `backup-all` (mirror to git repo: rebase-before-push, counter-safe) · `sync-in` (pull repo, mirror scripts, update .bashrc) · `merge-counters` (auto-resolve counter conflicts, max wins; in lib/) · `backup-folder` (dialog-driven zip to Export/) · `batch-backup` (zip segment folders, 4 modes) · `transfer-export` (Export/ → SD card or Raspberry Pi; in lib/) · `pi-check` (diagnose the phone → Pi SSH path, patch transfer-export, prove one transfer; in lib/) · `clean-storage` (per-segment storage report, auto-purge stale burned originals, labeled pick-list)

**Content** — `pistol_squat_log.sh` (log a session, copy summary) · `week-recap` (title + description for a week's bundle)

**Utility** — `toolbox` (rare-tools launcher: schedule-sync, transfer-export, clean-session, pi-check, tools) · `tools` (this inventory, live; in lib/) · `clean-session` (fresh Termux start; in lib/)

## Docs

| Doc | Answers |
|---|---|
| [docs/architecture.md](docs/architecture.md) | How does data move? (system diagram + data flow) |
| [docs/pipeline.md](docs/pipeline.md) | What are the 5 stages, and what's the session-first v4 proposal? |
| [docs/components.md](docs/components.md) | How does each component work? (deep dives) |
| [docs/hwbench.md](docs/hwbench.md) | Is MediaCodec actually reliable? (benchmark harness) |
| [hwbench2/README.md](hwbench2/README.md) | What's the 3-SoC encode experiment? (design + scripts) |
| [docs/testing.md](docs/testing.md) | How is this tested? (stage aliases, `regress`) |
| [docs/debugging.md](docs/debugging.md) | What broke, and what did it teach? |
| [docs/proposals.md](docs/proposals.md) | What's next? (voice control, efficiency ideas) |
| [docs/operations.md](docs/operations.md) | Install, dependencies, storage zones, Pi setup, utility reference |
| [docs/scheduling.md](docs/scheduling.md) | How does the project stay synced on its own? (nightly-sync, scheduler tradeoffs) |
| [docs/skip-count.md](docs/skip-count.md) | How does the jump-rope counter work? (signals, fusion, debug HUD, dynamic-ROI options) |
| [docs/changelog.md](docs/changelog.md) | What changed, when -- and what's still unverified |

---

## Quick install

```bash
pkg update && pkg install git rsync python jq zip termux-api ffmpeg coreutils
termux-setup-storage
git clone https://github.com/SamuelDixxon/termux-backup ~/termux-backup
cp ~/termux-backup/.shortcuts/* ~/.shortcuts/
cp ~/termux-backup/.bashrc ~/.bashrc
source ~/.bashrc
chmod +x ~/.shortcuts/*
```

Full install notes, dependencies, and Raspberry Pi setup:
[docs/operations.md](docs/operations.md).

---

## Author

**Samuel Dixon** -- Product Test Engineer -- Austin TX
[linktr.ee/sdixoninvesting](https://linktr.ee/sdixoninvesting)

*Outdoors -- Tech -- Fitness -- Education*
