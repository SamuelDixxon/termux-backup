#!/data/data/com.termux/files/usr/bin/bash
# =============================================================================
# ~/.bashrc  --  Samuel Dixon / termux-backup
# =============================================================================
# Loaded on every Termux session. Contains:
#   - Core storage functions: z_backup, z_restore
#   - Pipeline shortcuts and aliases
#   - Segment management utilities
#   - FFmpeg media production functions
#   - Debug and dev utilities
#   - Signal processing experiments (educational / ATE crossover)
# =============================================================================

# Interactive shells only: fastfetch probes hardware and costs seconds.
# Non-interactive shells (scp, rsync, scripts sourcing .bashrc) stay instant.
if [[ $- == *i* ]]; then
    fastfetch
fi

# =============================================================================
# EXTERNAL SCRIPT SOURCING
# =============================================================================
# burn_thumb.sh is the canonical, standalone implementation of the thumbnail
# burner (_burn_thumb_core, burn_thumb, burn_thumb_segment + their aliases).
# Sourced here instead of duplicated -- duplicating it in .bashrc meant every
# bugfix had to be applied twice and drifted out of sync. mkshot_burn below
# depends on _burn_thumb_core from this file.
# =============================================================================
BURN_THUMB_SCRIPT="$HOME/.shortcuts/burn_thumb.sh"
if [ -f "$BURN_THUMB_SCRIPT" ]; then
    source "$BURN_THUMB_SCRIPT"
else
    echo "! burn_thumb.sh not found at $BURN_THUMB_SCRIPT -- burnthumb/mkshot-burn unavailable"
fi


# =============================================================================
# CORE: z_backup / z_restore
# =============================================================================

z_backup() {
    local folder="$1"
    local shared="$HOME/storage/shared"
    local export_dir="$shared/Export"
    local src=""
    local ZIP_BIN="/data/data/com.termux/files/usr/bin/zip"
    if [ ! -x "$ZIP_BIN" ]; then
        ZIP_BIN="$(command -v zip 2>/dev/null)"
        [ -z "$ZIP_BIN" ] && echo "x zip not found -- pkg install zip" && return 1
    fi
    if [ -d "$shared/$folder" ]; then
        src="$shared/$folder"
    elif [ -d "$shared/DCIM/$folder" ]; then
        src="$shared/DCIM/$folder"
    else
        echo "x '$folder' not found in shared/ or DCIM/"
        return 1
    fi
    mkdir -p "$export_dir" || { echo "x Cannot create Export/"; return 1; }
    if [ -z "$(ls -A "$src" 2>/dev/null)" ]; then
        echo "! SKIPPED: '$folder' is empty"
        return 0
    fi
    local timestamp
    timestamp=$(date +%Y%m%d-%H%M)
    local zip_path="$export_dir/${folder}_${timestamp}.zip"
    cd "$src" || { echo "x Cannot cd into $src"; return 1; }
    # Exclude .burned_originals/: pre-burn originals are insurance only, the
    # labeled copies are what get archived. backup-all purges stale ones.
    "$ZIP_BIN" -9 -r "$zip_path" . -x '*/.burned_originals/*' >/dev/null 2>&1
    local zip_exit=$?
    if [ $zip_exit -eq 0 ]; then
        local zip_size
        zip_size=$(du -sh "$zip_path" 2>/dev/null | cut -f1)
        echo "OK $folder -> Export/${folder}_${timestamp}.zip ($zip_size)"
    else
        echo "x Zip failed for $folder (exit $zip_exit)"
        rm -f "$zip_path" 2>/dev/null
        return 1
    fi
}

z_restore() {
    local folder="$1"
    local target="$HOME/storage/shared/$folder"
    local export_dir="$HOME/storage/shared/Export"
    local zipfile
    zipfile=$(ls -t "${export_dir}/${folder}_"*.zip 2>/dev/null | head -n1)
    [ -z "$zipfile" ] && echo "x No backup found for: $folder" && return 1
    mkdir -p "$target"
    unzip -o "$zipfile" -d "$target" >/dev/null
    if [ $? -eq 0 ]; then
        echo "OK RESTORED $folder <- $(basename "$zipfile")"
        termux-media-scan -r "$target" 2>/dev/null
    else
        echo "x Unzip failed"
    fi
}

alias zb='z_backup'
alias zr='z_restore'

# =============================================================================
# NAVIGATION
# =============================================================================
alias shared='cd $HOME/storage/shared'
alias dcim='cd $HOME/storage/shared/DCIM/Camera'
alias exp='cd $HOME/storage/shared/Export'
alias sc='cd $HOME/.shortcuts'
alias repo='cd $HOME/termux-backup'
alias ..='cd ..'
alias ...='cd ../..'
alias ll='ls -lah'
alias ltr='ls -ltr'
alias lsize='ls -lhS'
alias ldirs='ls -d */'
alias lrecent='ls -lt | head'

# =============================================================================
# SAFETY
# =============================================================================
alias rm='rm -i'
alias cp='cp -i'
alias mv='mv -i'
alias mkdir='mkdir -pv'

# =============================================================================
# STORAGE / DISK
# =============================================================================
alias dfh='df -h'
alias dush='du -sh *'
alias duexp='du -sh $HOME/storage/shared/Export/*'

# =============================================================================
# CLIPBOARD
# =============================================================================
alias cpwd='pwd | termux-clipboard-set && echo "path copied"'
alias cpfile='termux-clipboard-set <'
alias clip='termux-clipboard-set'

# =============================================================================
# GIT
# =============================================================================
alias gs='git status'
alias gd='git diff'
alias gl='git log --oneline -10'
alias gp='git push origin main'
alias ga='git add -A'
alias gc='git commit -m'
alias gpull='git pull origin main'
alias glog='git log --oneline --graph --decorate -20'

# =============================================================================
# DEVICE / NETWORK
# =============================================================================
alias bat='termux-battery-status | jq .'
alias myip='termux-wifi-connectioninfo | jq -r ".ip"'
alias ssid='termux-wifi-connectioninfo | jq -r ".ssid"'
alias rssi='termux-wifi-connectioninfo | jq -r ".rssi"'

# =============================================================================
# PIPELINE SHORTCUTS
# =============================================================================
alias pipeline='bash $HOME/.shortcuts/content-pipeline'
alias bb='bash $HOME/.shortcuts/batch-backup'
alias bball='bash $HOME/.shortcuts/batch-backup --all'
alias zipall='bash $HOME/.shortcuts/batch-backup --all'  # v4.4.30: clearer name for bball; both work
alias bbhot='bash $HOME/.shortcuts/batch-backup --hot'
alias bbunzipped='bash $HOME/.shortcuts/batch-backup --unzipped'
alias mgr='python3 $HOME/termux-backup/lib/segment_manager.py'
alias quick='python3 $HOME/termux-backup/lib/segment_manager.py --quick'
alias syncup='bash $HOME/.shortcuts/backup-all'
alias transfer='bash $HOME/.shortcuts/transfer-export'
alias tapestry='bash $HOME/.shortcuts/tapestry'
alias sandwich='bash $HOME/.shortcuts/sandwich'

# =============================================================================
# STAGE ALIASES -- isolated per-stage invocation + regression testing
# =============================================================================
# Run any single pipeline stage on its own, without going through the full
# content-pipeline script. Useful for testing one stage after a change
# without re-running everything else.
alias stage1='bash $HOME/.shortcuts/org-camera-album'
alias stage1b='bash $HOME/.shortcuts/org-camera-album-burn.sh'
alias stage15grid='bash $HOME/.shortcuts/tapestry'
alias stage15reel='bash $HOME/.shortcuts/sandwich'
alias stage2='bash $HOME/.shortcuts/batch-backup'
alias stage2hot='bash $HOME/.shortcuts/batch-backup --hot'
alias stage3='bash $HOME/.shortcuts/backup-all'
alias stage4='python3 $HOME/termux-backup/lib/segment_manager.py'
alias stage4quick='python3 $HOME/termux-backup/lib/segment_manager.py --quick'
alias stage5='bash $HOME/.shortcuts/transfer-export'

# Non-destructive regression sweep. Deliberately scoped to Stage 1.5 only
# (tapestry + sandwich) -- Stage 1's burn path consumes real DCIM/Camera
# contents, and Stages 2/3/5 touch real zip archives, your actual GitHub
# repo, and actual transfer targets. None of those should run unattended
# just because someone typed `regress`. Test those individually via their
# aliases above, with intent.
#
# Prerequisite: needs a few sample clips already sitting in
# ~/storage/shared/regtest/ -- this tests the scripts, it can't fabricate
# real video files.
pipeline_regress() {
    local TESTSEG="${1:-regtest}"
    local DATA="$HOME/.termux-backup-state/segments_data.json"

    echo "=== Pipeline regression sweep: $TESTSEG ==="
    echo ""

    if [ -f "$DATA" ]; then
        python3 -c "
import json
path = '$DATA'
d = json.load(open(path))
if not any(s['name'] == '$TESTSEG' for s in d['segments']):
    new_id = max((s['id'] for s in d['segments']), default=0) + 1
    d['segments'].append({
        'id': new_id, 'name': '$TESTSEG',
        'short_desc': 'regression test segment', 'full_desc': 'regression test segment',
        'counter': 0, 'hashtags': ['#test']
    })
    json.dump(d, open(path, 'w'), indent=2)
    print(f'Created test segment: $TESTSEG')
"
    fi

    local target="$HOME/storage/shared/$TESTSEG"
    if [ ! -d "$target" ] || [ -z "$(find "$target" -maxdepth 1 -type f 2>/dev/null)" ]; then
        echo "x No clips found in $target -- add a few sample clips first, then re-run."
        return 1
    fi

    local fails=0

    echo "--- Stage 1.5: tapestry (grid) ---"
    if bash "$HOME/.shortcuts/tapestry" "$TESTSEG" --cols 2 --max 4; then
        echo "  OK"
    else
        echo "  FAIL"
        fails=$((fails + 1))
    fi
    echo ""

    echo "--- Stage 1.5: sandwich (concat) ---"
    if bash "$HOME/.shortcuts/sandwich" "$TESTSEG" --max 4; then
        echo "  OK"
    else
        echo "  FAIL"
        fails=$((fails + 1))
    fi
    echo ""

    echo "=== Regression: $fails failure(s) ==="
    return "$fails"
}
alias regress='pipeline_regress'
alias voice='bash $HOME/.shortcuts/voice-command'
alias socmgr='python3 $HOME/.shortcuts/.hidden/social-manager.py'

# =============================================================================
# DEV TOOLS
# =============================================================================
alias py='python3'
alias jqp='jq . <'
alias ports='ss -tulnp'
alias psg='ps aux | grep'
alias bashreload='source ~/.bashrc && echo "bashrc reloaded"'
alias bashcheck='bash -n ~/.bashrc && echo "no syntax errors"'

# =============================================================================
# FUNCTION: seg_status
# Quick table: segment name, counter, folder on disk, zip in Export
# Flags hot segments (>=50) with no zip as !!
# =============================================================================
seg_status() {
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    local SHARED="$HOME/storage/shared"
    local EXPORT="$SHARED/Export"
    [ ! -f "$DATA" ] && echo "segments_data.json not found" && return 1
    printf "\n%-20s %6s %7s %8s\n" "SEGMENT" "COUNT" "FOLDER" "ZIPPED"
    printf "%-20s %6s %7s %8s\n" "-------" "-----" "------" "------"
    python3 -c "
import json, os, glob
data = json.load(open('$DATA'))
segs = sorted(data['segments'], key=lambda x: x['counter'], reverse=True)
for s in segs:
    name   = s['name']
    count  = s['counter']
    folder = os.path.isdir('$SHARED/' + name)
    zipped = len(glob.glob('$EXPORT/' + name + '_*.zip')) > 0
    flag   = '!!' if count >= 50 and not zipped else ''
    print(f'{name:<20} {count:>6}  {\"yes\" if folder else \"no\":>7}  {\"yes\" if zipped else \"NO\":>8}  {flag}')
"
    echo ""
    echo "!! = hot segment with no zip -- run: bbhot"
}
alias segstat='seg_status'

# =============================================================================
# FUNCTION: export_summary
# List all zips in Export/ sorted by date with sizes
# =============================================================================
export_summary() {
    local EXPORT="$HOME/storage/shared/Export"
    [ ! -d "$EXPORT" ] && echo "Export/ not found" && return 1
    local count total
    count=$(find "$EXPORT" -name "*.zip" | wc -l)
    total=$(du -sh "$EXPORT" 2>/dev/null | cut -f1)
    echo ""
    echo "Export/ -- $count zip(s) -- $total total"
    echo ""
    ls -lht "$EXPORT"/*.zip 2>/dev/null | \
        awk '{printf "  %-45s %6s  %s %s\n", $NF, $5, $6, $7}' | \
        sed "s|$EXPORT/||"
    echo ""
}
alias exsum='export_summary'

# =============================================================================
# FUNCTION: seg_add
# Add a segment without opening the REPL
# Usage: seg-add "name" "description" "#tag1 #tag2"
# =============================================================================
seg_add() {
    local NAME="$1" DESC="$2" TAGS="$3"
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    if [ -z "$NAME" ] || [ -z "$DESC" ] || [ -z "$TAGS" ]; then
        echo "Usage: seg-add <name> <description> \"#tag1 #tag2\""
        return 1
    fi
    python3 -c "
import json
data = json.load(open('$DATA'))
new_id = max(s['id'] for s in data['segments']) + 1
data['segments'].append({
    'id': new_id, 'name': '$NAME',
    'short_desc': '$DESC', 'full_desc': '$DESC',
    'counter': 0, 'hashtags': '$TAGS'.split()
})
json.dump(data, open('$DATA','w'), indent=2)
print(f'Added: $NAME (id={new_id})')
"
}
alias segadd='seg_add'

# =============================================================================
# FUNCTION: seg_set_counter
# Set a segment counter directly -- useful for mass uploads
# where you want to sync counter to actual post count without
# incrementing one by one through the manager.
# Usage: seg-set pistol 180
# =============================================================================
seg_set_counter() {
    local NAME="$1"
    local COUNT="$2"
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    if [ -z "$NAME" ] || [ -z "$COUNT" ]; then
        echo "Usage: seg-set <segment-name> <counter>"
        return 1
    fi
    python3 -c "
import json
data = json.load(open('$DATA'))
match = [s for s in data['segments'] if s['name'] == '$NAME']
if not match:
    print('x Segment not found: $NAME')
else:
    old = match[0]['counter']
    match[0]['counter'] = $COUNT
    json.dump(data, open('$DATA','w'), indent=2)
    print(f'Updated $NAME: {old} -> $COUNT')
"
}
alias segset='seg_set_counter'

# =============================================================================
# FUNCTION: seg_bump
# Increment a segment counter by N (default 1)
# Usage: seg-bump pistol        # +1
#        seg-bump pistol 5      # +5 (e.g. posted 5 times today)
# =============================================================================
seg_bump() {
    local NAME="$1"
    local N="${2:-1}"
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    [ -z "$NAME" ] && echo "Usage: seg-bump <segment-name> [N]" && return 1
    python3 -c "
import json
data = json.load(open('$DATA'))
match = [s for s in data['segments'] if s['name'] == '$NAME']
if not match:
    print('x Segment not found: $NAME')
else:
    match[0]['counter'] += $N
    json.dump(data, open('$DATA','w'), indent=2)
    print(f'$NAME counter: {match[0][\"counter\"] - $N} -> {match[0][\"counter\"]}')
"
}
alias segbump='seg_bump'

# =============================================================================
# FUNCTION: mkshot
# Create segment folder + optionally move DCIM/Camera files into it
# Usage: mkshot pistol | mkshot mcp99
# =============================================================================
mkshot() {
    local name="$1"
    local shared="$HOME/storage/shared"
    local dcim="$shared/DCIM/Camera"
    local dest="$shared/$name"
    [ -z "$name" ] && echo "Usage: mkshot <folder-name>" && return 1
    mkdir -p "$dest"
    echo "Created: $dest"
    local count
    count=$(find "$dcim" -maxdepth 1 -type f 2>/dev/null | wc -l)
    if [ "$count" -gt 0 ]; then
        read -rp "Move $count file(s) from DCIM/Camera into $name/? (y/n): " yn
        if [ "${yn,,}" = "y" ]; then
            mv "$dcim"/* "$dest"/ 2>/dev/null
            termux-media-scan -r "$dcim" 2>/dev/null
            termux-media-scan -r "$dest" 2>/dev/null
            echo "Moved $count file(s) -> $dest/ (gallery refreshed)"
        fi
    else
        echo "DCIM/Camera is empty -- folder created, nothing moved."
    fi
}
alias mks='mkshot'

# =============================================================================
# FUNCTION: mkshot_burn
# Same as mkshot, but for an EXISTING segment: moves DCIM/Camera into the
# segment folder, then burns a sequential thumbnail label onto each moved
# clip using the segment's LIVE counter from segments_data.json, and writes
# the updated counter back in place. Same confirm-prompt / media-scan style
# as mkshot -- this is that function plus the burn step, not a rewrite.
#
# Burns ALL videos in the batch by default. Pass --first-only if you only
# want a single cover thumbnail labeled and the rest left untouched.
#
# FIXED: previously a single failed burn (e.g. one bad file) would `break`
# out of the whole loop and silently skip every file after it -- that's
# almost certainly why only one video was getting labeled. Failures are now
# per-file: skipped and reported, batch keeps going. Also now captures the
# exact list of files being moved up front instead of re-querying the
# destination folder right after `mv` -- on Android's FUSE-mounted shared
# storage that re-query can lag and return an incomplete listing. Hidden
# dotfiles (Android trash/pending items) and already-`_labeled` files are
# excluded from the source capture and burn step, respectively.
#
# Requires _burn_thumb_core, sourced from burn_thumb.sh at the top of this
# file (see EXTERNAL SCRIPT SOURCING section).
#
# Usage: mkshot-burn pistol
#        mkshot-burn pistol --dur 4
#        mkshot-burn pistol --first-only     # label just the first clip
#        mkshot-burn pistol --timeout 900    # longer clips need more time
# =============================================================================
mkshot_burn() {
    local name="$1"
    shift
    local dur=3
    local first_only=false
    while [ $# -gt 0 ]; do
        case "$1" in
            --dur)        dur="$2"; shift 2 ;;
            --first-only) first_only=true; shift ;;
            --timeout)    timeout_secs="$2"; shift 2 ;;
            *)            shift ;;
        esac
    done

    local shared="$HOME/storage/shared"
    local dcim="$shared/DCIM/Camera"
    local dest="$shared/$name"
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    local timeout_secs=600

    [ -z "$name" ] && echo "Usage: mkshot-burn <segment-name> [--dur N] [--first-only] [--timeout N]" && return 1
    [ ! -f "$DATA" ] && echo "x segments_data.json not found: $DATA" && return 1

    local counter
    counter=$(python3 -c "
import json
d = json.load(open('$DATA'))
match = [s for s in d['segments'] if s['name'] == '$name']
print(match[0]['counter'] if match else -1)
")
    if [ "$counter" = "-1" ]; then
        echo "x Segment '$name' not found in segments_data.json -- add it with seg-add first"
        return 1
    fi

    mkdir -p "$dest"
    echo "Created: $dest"

    # Capture the exact file list from DCIM/Camera BEFORE moving anything.
    # Excludes hidden dotfiles -- Android marks trashed/pending MediaStore
    # items that way, and they're usually corrupt or incomplete (ffmpeg will
    # fail on them with "moov atom not found").
    local src_files=()
    while IFS= read -r -d '' f; do
        src_files+=("$f")
    done < <(find "$dcim" -maxdepth 1 -type f ! -name '.*' -print0 | sort -z)

    local count="${#src_files[@]}"
    if [ "$count" -eq 0 ]; then
        echo "DCIM/Camera is empty -- nothing to move or burn."
        return 0
    fi

    read -rp "Move $count file(s) from DCIM/Camera into $name/ and burn labels? (y/n): " yn
    if [ "${yn,,}" != "y" ]; then
        echo "Cancelled."
        return 0
    fi

    local label_prefix
    label_prefix="$(echo "${name:0:1}" | tr '[:lower:]' '[:upper:]')${name:1}"

    local moved=0 processed=0 skipped=0
    for f in "${src_files[@]}"; do
        local fname moved_path
        fname=$(basename "$f")
        moved_path="${dest}/${fname}"

        mv "$f" "$moved_path" 2>/dev/null
        if [ ! -f "$moved_path" ]; then
            echo "x failed to move $fname -- skipping"
            skipped=$((skipped + 1))
            continue
        fi
        moved=$((moved + 1))

        # Already labeled once (e.g. re-saved from a prior run) -- move it,
        # don't re-burn it into a _labeled_labeled cascade.
        case "$fname" in
            *_labeled.*)
                continue
                ;;
        esac

        case "$fname" in
            *.mp4|*.MP4|*.mov|*.MOV)
                if $first_only && [ "$processed" -ge 1 ]; then
                    continue
                fi

                counter=$((counter + 1))
                local label="${label_prefix} ${counter}"
                local base ext output
                base=$(basename "$moved_path" | sed 's/\.[^.]*$//')
                ext="${moved_path##*.}"
                output="${dest}/${base}_labeled.${ext}"

                echo "  [$label] $fname"
                if _burn_thumb_core "$moved_path" "$output" "$label" "$dur" "$timeout_secs"; then
                    termux-media-scan "$output" 2>/dev/null
                    processed=$((processed + 1))
                    # Belt-and-suspenders: mkshot_burn only ever touches
                    # freshly-moved files so it doesn't have the rescan-
                    # the-whole-folder bug burn_thumb_segment/org-camera-
                    # album-burn.sh had, but relocate anyway for
                    # consistency across all three burn entry points.
                    mkdir -p "$dest/.burned_originals"
                    mv "$moved_path" "$dest/.burned_originals/" 2>/dev/null
                else
                    echo "  x burn failed on $fname -- skipping this one, counter rolled back, continuing"
                    counter=$((counter - 1))
                fi
                ;;
        esac
    done

    termux-media-scan -r "$dcim" 2>/dev/null
    termux-media-scan -r "$dest" 2>/dev/null

    python3 -c "
import json
data = json.load(open('$DATA'))
for s in data['segments']:
    if s['name'] == '$name':
        s['counter'] = $counter
        break
json.dump(data, open('$DATA','w'), indent=2)
"

    echo "OK Moved $moved/$count file(s) -> $dest/  |  labeled $processed video(s)  |  $name counter now at $counter"
    [ "$skipped" -gt 0 ] && echo "! $skipped file(s) failed to move -- check permissions/storage"
    $first_only && echo "(--first-only: rest of the clips were moved but left unlabeled)"
}
alias mksb='mkshot_burn'

# =============================================================================
# FUNCTION: pkg_check
# Verify all required packages are installed
# =============================================================================
pkg_check() {
    local REQUIRED=(zip python jq git rsync openssh ncftp ffmpeg termux-api)
    local missing=()
    echo ""
    echo "Termux package status:"
    echo ""
    for pkg in "${REQUIRED[@]}"; do
        if command -v "$pkg" >/dev/null 2>&1 || \
           [ -x "/data/data/com.termux/files/usr/bin/$pkg" ]; then
            printf "  OK      %s\n" "$pkg"
        else
            printf "  MISSING %s\n" "$pkg"
            missing+=("$pkg")
        fi
    done
    if [ ${#missing[@]} -gt 0 ]; then
        echo ""
        echo "Install: pkg install ${missing[*]}"
    else
        echo ""
        echo "All packages present."
    fi
    echo ""
}
alias pkgcheck='pkg_check'

# =============================================================================
# FUNCTION: termux_info
# One-screen device summary: battery, wifi, storage, segment count
# =============================================================================
termux_info() {
    echo ""
    echo "Device:   $(getprop ro.product.model)"
    echo "Android:  $(getprop ro.build.version.release)"
    echo "Bash:     $BASH_VERSION"
    echo ""
    echo "Storage:"
    df -h "$HOME/storage/shared" 2>/dev/null | awk 'NR==2 {
        printf "  shared/   used=%s  free=%s  total=%s\n", $3, $4, $2}'
    df -h "$HOME" 2>/dev/null | awk 'NR==2 {
        printf "  termux/   used=%s  free=%s  total=%s\n", $3, $4, $2}'
    echo ""
    echo "Battery:"
    termux-battery-status 2>/dev/null | jq -r \
        '"  " + (.percentage|tostring) + "% -- " + .status' \
        2>/dev/null || echo "  (termux-api not available)"
    echo ""
    echo "Network:"
    termux-wifi-connectioninfo 2>/dev/null | jq -r \
        '"  " + .ssid + "  " + .ip + "  " + (.rssi|tostring) + " dBm"' \
        2>/dev/null || echo "  (termux-api not available)"
    echo ""
    echo "Export/:  $(find $HOME/storage/shared/Export -name '*.zip' 2>/dev/null | wc -l) zip(s)"
    echo "Segments: $(python3 -c \
        "import json; d=json.load(open('$HOME/.termux-backup-state/segments_data.json')); print(len(d['segments']))" \
        2>/dev/null || echo '?')"
    echo ""
}
alias tinfo='termux_info'

# =============================================================================
# FUNCTION: lsclip
# List folder tree + copy to clipboard for sharing/debugging
# Usage: lsclip pistol | lsclip --sizes
# =============================================================================
lsclip() {
    local target="" show_sizes=false
    local shared="$HOME/storage/shared"
    for arg in "$@"; do
        case "$arg" in
            --sizes|-s) show_sizes=true ;;
            *)          target="$arg" ;;
        esac
    done
    if [ -z "$target" ]; then
        target="$(pwd)"
    elif [ -d "$shared/$target" ]; then
        target="$shared/$target"
    elif [ ! -d "$target" ]; then
        echo "lsclip: '$target' not found"
        return 1
    fi
    local output
    output="Path: $target"$'\n'"$(date '+%Y-%m-%d %H:%M')"$'\n'"---"$'\n'
    output+="$(find "$target" -not -path '*/.*' | sort | \
        sed "s|$target/||" | sed "s|$target||" | grep -v '^$')"
    local fc dc
    fc=$(find "$target" -type f -not -path '*/.*' | wc -l)
    dc=$(find "$target" -mindepth 1 -type d -not -path '*/.*' | wc -l)
    output+=$'\n'"---"$'\n'"$fc files, $dc dirs"
    echo "$output"
    echo "$output" | termux-clipboard-set 2>/dev/null && \
        echo "" && echo "(copied to clipboard)"
}
alias lsc='lsclip'
alias lscs='lsclip --sizes'

# =============================================================================
# FUNCTION: debug_folder
# Full audit of a folder: permissions, file types, zip status, segment match
# Usage: dbf pistol
# =============================================================================
debug_folder() {
    local name="${1:-$(pwd)}"
    local shared="$HOME/storage/shared"
    local export_dir="$shared/Export"
    local data_file="$HOME/.termux-backup-state/segments_data.json"
    local full_path=""
    if [ -d "$shared/$name" ]; then
        full_path="$shared/$name"
    elif [ -d "$name" ]; then
        full_path="$name"
    else
        echo "Folder not found: $name"
        return 1
    fi
    echo ""
    echo "=== debug-folder: $name ==="
    echo "Full path:   $full_path"
    echo "Permissions: $(ls -ld "$full_path" | awk '{print $1, $3, $4}')"
    local total
    total=$(find "$full_path" -maxdepth 1 -type f 2>/dev/null | wc -l)
    echo "Files (top): $total $([ "$total" -eq 0 ] && echo '-- EMPTY, z_backup will skip')"
    if [ "$total" -gt 0 ]; then
        echo "File types:"
        find "$full_path" -maxdepth 1 -type f 2>/dev/null | \
            sed 's/.*\.//' | sort | uniq -c | sort -rn | \
            while read -r count ext; do echo "  $count x .$ext"; done
    fi
    local zips
    zips=$(ls "$export_dir/$(basename "$full_path")"_*.zip 2>/dev/null | wc -l)
    if [ "$zips" -gt 0 ]; then
        echo "Zipped:      yes ($zips zip(s))"
        ls -lht "$export_dir/$(basename "$full_path")"_*.zip 2>/dev/null | \
            awk '{printf "  %s %s %s\n", $5, $6, $NF}' | \
            sed "s|$export_dir/||"
    else
        echo "Zipped:      NO"
    fi
    if [ -f "$data_file" ]; then
        local match
        match=$(python3 -c "
import json, re, sys
data = json.load(open('$data_file'))
name = '$(basename "$full_path")'
for s in data['segments']:
    if s['name'] == name or re.match(r'^' + re.escape(s['name']) + r'[0-9]+$', name):
        print(f\"matched: {s['name']} (counter={s['counter']})\")
        sys.exit(0)
print('no segment match')
" 2>/dev/null)
        echo "Segment:     $match"
    fi
    echo ""
}
alias dbf='debug_folder'

# =============================================================================
# FUNCTION: gc_empty
# Remove empty directories from shared/ (GUI-delete leaves shells behind)
# Usage: gc-empty | gc-empty --delete | gc-empty --delete --dcim
# =============================================================================
gc_empty() {
    local do_delete=false check_dcim=false
    local shared="$HOME/storage/shared"
    for arg in "$@"; do
        case "$arg" in
            --delete|-d) do_delete=true ;;
            --dcim)      check_dcim=true ;;
        esac
    done
    local NEVER="Export|Android|Alarms|Audiobooks|Books|Documents|Download"
    NEVER+="|Movies|Music|Notifications|Podcasts|Recordings|Ringtones"
    NEVER+="|SamsungNotes|RW_LIB|DCIM|Pictures|Book"
    echo ""
    $do_delete && echo "=== gc-empty: DELETING ===" || echo "=== gc-empty: DRY RUN ==="
    echo ""
    local found=0 removed=0
    while IFS= read -r -d '' dir; do
        local name fc
        name=$(basename "$dir")
        echo "$name" | grep -qE "^($NEVER)$" && continue
        fc=$(find "$dir" -type f 2>/dev/null | wc -l)
        if [ "$fc" -eq 0 ]; then
            ((found++)) || true
            if $do_delete; then
                rm -rf "$dir" 2>/dev/null && \
                    echo "  REMOVED  $name/" && ((removed++)) || true
            else
                echo "  EMPTY    $name/  (would remove)"
            fi
        fi
    done < <(find "$shared" -maxdepth 1 -mindepth 1 -type d -print0 2>/dev/null)
    if $check_dcim; then
        while IFS= read -r -d '' dir; do
            local fc name
            fc=$(find "$dir" -type f 2>/dev/null | wc -l)
            name=$(basename "$dir")
            if [ "$fc" -eq 0 ]; then
                ((found++)) || true
                $do_delete && rm -rf "$dir" 2>/dev/null && \
                    echo "  REMOVED  DCIM/$name/" && ((removed++)) || true
                $do_delete || echo "  EMPTY    DCIM/$name/"
            fi
        done < <(find "$shared/DCIM" -maxdepth 1 -mindepth 1 -type d -print0 2>/dev/null)
    fi
    echo ""
    $do_delete && echo "Removed: $removed empty dir(s)" && \
        [ "$removed" -gt 0 ] && termux-media-scan -r "$shared" 2>/dev/null && \
        echo "Gallery refreshed."
    $do_delete || echo "Found: $found empty dir(s)  -- run with --delete to remove"
    echo ""
}
alias gcempty='gc_empty'
alias gcd='gc_empty --delete'

# =============================================================================
# FUNCTION: clean_termux
# Clean 5 junk zones: XDG trash, apt cache, tmp, pip cache, FUSE trash
# Usage: clean-termux | clean-termux --dry | clean-termux --force
# =============================================================================
clean_termux() {
    local dry=false confirm=true
    for arg in "$@"; do
        case "$arg" in
            --dry)   dry=true ;;
            --force) confirm=false ;;
        esac
    done
    echo ""
    $dry && echo "=== CLEAN-TERMUX [dry run] ===" || echo "=== CLEAN-TERMUX ==="
    echo ""
    declare -a ZONES=(
        "XDG Trash|$HOME/.local/share/Trash|"
        "apt cache|$PREFIX/var/cache/apt/archives|*.deb"
        "Termux tmp|$PREFIX/tmp|"
        "pip cache|$HOME/.cache/pip|"
        "FUSE trash|$HOME/storage/shared|.Trash-*"
    )
    local total_bytes=0
    declare -a ZONE_SIZES=()
    for zone in "${ZONES[@]}"; do
        IFS='|' read -r label path pattern <<< "$zone"
        local size_bytes=0 size_str="0K"
        if [ -d "$path" ]; then
            if [ -n "$pattern" ]; then
                size_bytes=$(find "$path" -maxdepth 1 -name "$pattern" \
                    -exec du -sb {} + 2>/dev/null | awk '{sum+=$1} END{print sum+0}')
                size_str="${size_bytes}B"
            else
                size_str=$(du -sh "$path" 2>/dev/null | cut -f1)
                size_bytes=$(du -sb "$path" 2>/dev/null | cut -f1)
            fi
        fi
        ZONE_SIZES+=("$size_bytes")
        total_bytes=$((total_bytes + size_bytes))
        printf "  %-14s  %6s  %s\n" "$label" "$size_str" "$path"
    done
    local total_hr
    [ "$total_bytes" -gt 1048576 ] && \
        total_hr=$(echo "$total_bytes" | awk '{printf "%.1fM", $1/1048576}') || \
        total_hr=$(echo "$total_bytes" | awk '{printf "%.0fK", $1/1024}')
    echo ""
    echo "  Total reclaimable: $total_hr"
    echo ""
    $dry && echo "Dry run -- nothing deleted." && return 0
    [ "$total_bytes" -eq 0 ] && echo "Already clean." && return 0
    $confirm && read -rp "Wipe all zones? (yes/no): " answer
    [[ "${answer:-yes}" != "yes" ]] && echo "Cancelled." && return 0
    for zone in "${ZONES[@]}"; do
        IFS='|' read -r label path pattern <<< "$zone"
        [ ! -d "$path" ] && continue
        if [ -n "$pattern" ]; then
            find "$path" -maxdepth 1 -name "$pattern" -exec rm -rf {} + 2>/dev/null
        else
            find "$path" -mindepth 1 -delete 2>/dev/null
        fi
        printf "  OK  %s cleared\n" "$label"
    done
    command -v apt-get >/dev/null 2>&1 && \
        apt-get autoremove -y --purge >/dev/null 2>&1 && \
        apt-get autoclean >/dev/null 2>&1 && \
        echo "  OK  apt orphans cleaned"
    echo ""
    echo "Done -- $total_hr freed."
    echo ""
}
alias clean-termux='clean_termux'

# =============================================================================
# FUNCTION: empty_gallery_trash
# Remove Android gallery trash (MediaStore IS_TRASHED dotfiles)
# Bypasses the 30-day hold. Fires termux-media-scan after delete.
# Usage: empty-gallery-trash | --dry | --force
# =============================================================================
empty_gallery_trash() {
    local dry=false confirm=true
    for arg in "$@"; do
        case "$arg" in
            --dry)   dry=true ;;
            --force) confirm=false ;;
        esac
    done
    local SHARED="$HOME/storage/shared"
    declare -a SEARCH_DIRS=("$SHARED/DCIM" "$SHARED/Pictures" \
                            "$SHARED/Movies" "$SHARED/Download")
    echo ""
    $dry && echo "=== GALLERY TRASH [dry run] ===" || echo "=== GALLERY TRASH ==="
    echo ""
    local TRASH_LIST
    TRASH_LIST=$(find "${SEARCH_DIRS[@]}" -maxdepth 3 -name ".*" -type f \
        \( -iname "*.jpg" -o -iname "*.jpeg" -o -iname "*.png" -o \
           -iname "*.heic" -o -iname "*.mp4" -o -iname "*.mov" \) \
        2>/dev/null)
    if [ -z "$TRASH_LIST" ]; then
        echo "Gallery trash is empty."
        return 0
    fi
    local file_count size_bytes
    file_count=$(echo "$TRASH_LIST" | wc -l)
    size_bytes=$(echo "$TRASH_LIST" | xargs du -sb 2>/dev/null | \
                 awk '{sum+=$1} END{print sum+0}')
    echo "  Found $file_count trashed file(s)"
    $dry && echo "Dry run -- nothing deleted." && return 0
    $confirm && {
        echo "  These bypass the 30-day recovery window."
        read -rp "  Delete all $file_count files? (yes/no): " answer
        [[ "$answer" != "yes" ]] && echo "Cancelled." && return 0
    }
    declare -A SCAN_DIRS
    local deleted=0 failed=0
    while IFS= read -r f; do
        local dir
        dir=$(dirname "$f")
        if rm -f "$f" 2>/dev/null; then
            echo "  OK  $(basename "$f")"
            SCAN_DIRS["$dir"]=1
            ((deleted++)) || true
        else
            echo "  x   $(basename "$f") (failed)"
            ((failed++)) || true
        fi
    done <<< "$TRASH_LIST"
    for dir in "${!SCAN_DIRS[@]}"; do
        termux-media-scan -r "$dir" 2>/dev/null
    done
    echo ""
    echo "Deleted: $deleted  Failed: $failed"
}
alias empty-gallery-trash='empty_gallery_trash'

# =============================================================================
# =============================================================================
# TAPESTRY -- see ~/.shortcuts/tapestry
# =============================================================================
# Standalone script now, not a duplicated function -- it has real dependents
# (ffprobe validation, timeout protection, --help) that don't belong crammed
# into .bashrc. Aliased below in PIPELINE SHORTCUTS.

# =============================================================================
# FFMPEG: THUMBNAIL BURNER -- see burn_thumb.sh
# =============================================================================
# _burn_thumb_core, burn_thumb, burn_thumb_segment (and their aliases
# burnthumb / burnthumbsegment) are sourced from burn_thumb.sh at the top
# of this file. Kept as one file so fixes don't have to be applied twice.
# =============================================================================
# FFMPEG: AUDIO TOOLS (signal processing / ATE crossover)
# =============================================================================
# Extract audio, analyse spectrum, compute basic signal metrics.
# Educational bridge between content creation and your ATE background.

# -- Extract audio from video --------------------------------------------------
# Usage: extract-audio clip.mp4
extract_audio() {
    local input="$1"
    [ -z "$input" ] && echo "Usage: extract-audio <video.mp4>" && return 1
    local output="${input%.*}.aac"
    ffmpeg -i "$input" -vn -c:a copy "$output" -y 2>/dev/null
    echo "OK $output"
}
alias extractaudio='extract_audio'

# -- Probe media file (codec, resolution, duration, bitrate) ------------------
# Usage: probe clip.mp4
probe_media() {
    local input="$1"
    [ -z "$input" ] && echo "Usage: probe <file>" && return 1
    ffprobe -v quiet -print_format json -show_streams -show_format \
        "$input" 2>/dev/null | python3 -c "
import json, sys
d = json.load(sys.stdin)
fmt = d.get('format', {})
print(f\"File:      {fmt.get('filename','?')}\")
print(f\"Duration:  {float(fmt.get('duration',0)):.1f}s\")
print(f\"Size:      {int(fmt.get('size',0))//1024} KB\")
print(f\"Bitrate:   {int(fmt.get('bit_rate',0))//1000} kbps\")
for s in d.get('streams',[]):
    if s.get('codec_type') == 'video':
        print(f\"Video:     {s.get('codec_name')} {s.get('width')}x{s.get('height')} {s.get('r_frame_rate')} fps\")
    elif s.get('codec_type') == 'audio':
        print(f\"Audio:     {s.get('codec_name')} {s.get('sample_rate')}Hz {s.get('channels')}ch\")
"
}
alias probe='probe_media'

# -- Compress video for upload (reduce file size while keeping quality) --------
# Usage: compress-vid clip.mp4 | compress-vid clip.mp4 --crf 28
compress_vid() {
    local input="$1"
    local crf=26
    [ "$3" = "--crf" ] && crf="$4"
    [ -z "$input" ] && echo "Usage: compress-vid <video.mp4> [--crf N]" && return 1
    local output="${input%.*}_compressed.mp4"
    echo "Compressing $input (CRF=$crf)..."
    ffmpeg -i "$input" -c:v libx264 -preset slow -crf "$crf" \
        -c:a aac -b:a 128k -movflags +faststart \
        "$output" -y 2>/dev/null
    [ -f "$output" ] && echo "OK $output ($(du -sh "$output" | cut -f1))" || echo "x Failed"
}
alias compvid='compress_vid'

# -- Generate waveform image from audio (ATE-style signal visualisation) ------
# Usage: waveform clip.mp4
waveform_img() {
    local input="$1"
    [ -z "$input" ] && echo "Usage: waveform <audio/video file>" && return 1
    local output="${input%.*}_waveform.png"
    ffmpeg -i "$input" -filter_complex \
        "showwavespic=s=1280x200:colors=#1D9E75" \
        -frames:v 1 "$output" -y 2>/dev/null
    [ -f "$output" ] && echo "OK $output" || echo "x Failed"
}
alias waveform='waveform_img'

# =============================================================================
# DYNAMIC: per-segment cd aliases
# =============================================================================
# Generates a SHORT alias (<=5 chars) for each segment ("pistol" -> "pstl",
# "book review" -> "bkrvw", "dad q&a" -> "dadqa") that cd's straight into
# ~/storage/shared/<segment>. Built from segments_data.json every shell
# start, not hardcoded, so it stays in sync as segments get added/renamed.
#
# Abbreviation algorithm lives in seg_alias.py (single source of truth,
# shared with `seg-aliases` and `seg-alias-set` below) -- not duplicated
# inline here. See that file's docstring for the exact algorithm and how
# to override any specific abbreviation you don't like.
#
# Collision-safe: skips any alias that's already a real command, function,
# alias, or claimed by an earlier segment in this same run (e.g. the
# "code" segment would otherwise silently shadow an actual `code` CLI).
# Skipped names are reported once at shell start, not silently dropped.
#
# This has to run AFTER every other alias/function in this file is defined,
# so the collision check (`type -t`) actually sees the full set.
# =============================================================================
_generate_segment_aliases() {
    local DATA="$HOME/.termux-backup-state/segments_data.json"
    local LIB="$HOME/termux-backup/lib/seg_alias.py"
    [ ! -f "$DATA" ] && return 0
    [ ! -f "$LIB" ] && return 0

    local skipped=()
    declare -A seen_aliases

    while IFS=$'\t' read -r name alias_name; do
        [ -z "$name" ] && continue

        if [ -z "$alias_name" ]; then
            skipped+=("$name (no usable characters)")
            continue
        fi
        if [ -n "${seen_aliases[$alias_name]:-}" ]; then
            skipped+=("$name (alias '$alias_name' already used by '${seen_aliases[$alias_name]}')")
            continue
        fi
        if type -t "$alias_name" >/dev/null 2>&1; then
            skipped+=("$alias_name")
            continue
        fi

        seen_aliases["$alias_name"]="$name"
        alias "$alias_name"="cd \"\$HOME/storage/shared/$name\""
    done < <(python3 "$LIB" generate 2>/dev/null)

    if [ "${#skipped[@]}" -gt 0 ]; then
        echo "! segment cd-aliases skipped: ${skipped[*]}"
    fi
}
_generate_segment_aliases

# List every segment's current alias (auto-computed or overridden), so you
# can sanity-check the abbreviations without hunting through `alias -p`.
alias segaliases='python3 $HOME/termux-backup/lib/seg_alias.py list'

# Hand-tune any specific abbreviation the algorithm didn't get right.
# Usage: seg-alias-set "book review" bkrw
seg_alias_set() {
    local name="$1" custom="$2"
    if [ -z "$name" ] || [ -z "$custom" ]; then
        echo 'Usage: seg-alias-set "<segment name>" <alias>'
        return 1
    fi
    python3 "$HOME/termux-backup/lib/seg_alias.py" set-override "$name" "$custom"
}
alias segaliasset='seg_alias_set'

# =============================================================================
# LEGACY ALIASES (kept for compatibility)
# =============================================================================
alias e='cd /data/data/com.termux/files/home/storage/shared/Export'
alias s='cd ~/.shortcuts && ls -ltr'
alias cpfile='termux-clipboard-set <'


# =============================================================================
# SHORTCUTS ON PATH -- run the tools as bare commands
# =============================================================================
# ~/.shortcuts holds the tool scripts (also launched from the Termux:Widget).
# On PATH, `tools`, `org-media`, `backup-all`, ... work as plain commands in
# any shell. Guarded so re-sourcing .bashrc never duplicates the entry.
case ":$PATH:" in
    *":$HOME/.shortcuts:"*) ;;
    *) export PATH="$HOME/.shortcuts:$PATH" ;;
esac


# =============================================================================
# TOOLS -- render the tool inventory on demand
# =============================================================================
# `tools` prints the grouped inventory (every script self-describes via
# # SUMMARY: / # GROUP: header lines). No startup banner, no seen-cache:
# the old --banner mode tracked mtimes in .tools_seen, which lived inside
# the mirrored ~/.shortcuts tree, so sync-in/backup-all kept resetting it
# and the banner showed phantom NEW/UPD noise (or nothing at all when the
# script lost its exec bit, since the banner only ran if the script was
# executable). The alias runs the renderer through bash, so it works
# even when the script is not executable. Shell startup shows fastfetch
# only; run `tools` when you want the inventory.
alias tools='bash "$HOME/.shortcuts/tools"'


# =============================================================================
# END
# =============================================================================
