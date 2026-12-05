#!/data/data/com.termux/files/usr/bin/bash
# SUMMARY: Move Camera + Edits files into a segment folder and burn sequential thumbnails
# GROUP: media
# =============================================================================
# ORG-CAMERA-ALBUM-BURN
# =============================================================================
# Same "move everything out of the camera album" pattern as
# org-camera-album, but targeted at an existing content segment instead
# of an arbitrary new folder name: sweeps DCIM/Camera plus the Edits
# export folder (same resolution order as org-media: Movies/Edits
# first), moves the files into <segment>/, then burns a sequential
# thumbnail onto each clip using segments_data.json's LIVE counter,
# updating that counter in place as it goes.
#
# STATUS: actively in use. _burn_thumb_core now fails loud (prints ffmpeg's
# real error + checks font availability up front) instead of silently
# swallowing failures -- if burns stop working again, the trace/output will
# say why instead of just going quiet.
#
# Matches org-camera-album's actual style: set -x tracing, jq-parsed
# termux-dialog, xargs mv, termux-media-scan -r on both dirs. Difference:
# the segment name has to already exist in segments_data.json (it needs a
# counter to burn against), so this uses a text prompt + jq lookup rather
# than letting you type any new folder name.
#
# DEPENDENCY: sources burn_thumb.sh for _burn_thumb_core. Adjust the path
# below if it doesn't live next to this script on your device.
# =============================================================================
set -x

# --- Configuration & Path Setup ---
SHARED_STORAGE_ROOT="$HOME/storage/shared"
# Sources: DCIM/Camera plus the Edits export folder -- same resolution
# order as org-media (Movies/Edits first). A source is swept only if it
# exists, so a phone without an Edits folder behaves exactly as before.
SOURCES=()
[ -d "$SHARED_STORAGE_ROOT/DCIM/Camera" ] && SOURCES+=("$SHARED_STORAGE_ROOT/DCIM/Camera")
for _edits in "$SHARED_STORAGE_ROOT/Movies/Edits" "$SHARED_STORAGE_ROOT/Edits" "$SHARED_STORAGE_ROOT/edits" "$SHARED_STORAGE_ROOT/DCIM/Edits"; do
  if [ -d "$_edits" ]; then SOURCES+=("$_edits"); break; fi
done
unset _edits
DATA_FILE="$HOME/.termux-backup-state/segments_data.json"
DUR=3
# Overridable via environment since this script takes no CLI args (it's
# typically launched from a Termux widget, not a terminal): run as
# `TIMEOUT_SECS=900 bash org-camera-album-burn.sh` for longer clips.
TIMEOUT_SECS="${TIMEOUT_SECS:-600}"

BURN_THUMB_SCRIPT="$(dirname "$0")/burn_thumb.sh"
if [ -f "$BURN_THUMB_SCRIPT" ]; then
    # shellcheck source=/dev/null
    source "$BURN_THUMB_SCRIPT"
else
    echo "CRITICAL ERROR: burn_thumb.sh not found at $BURN_THUMB_SCRIPT (need _burn_thumb_core)"
    set +x
    exit 1
fi

# --- Prerequisites Check ---
if [ "${#SOURCES[@]}" -eq 0 ]; then
  echo "Error: No source directory found (looked for DCIM/Camera and an Edits folder)."
  echo "ACTION REQUIRED: Please run 'termux-setup-storage' and grant permissions."
  set +x
  exit 1
fi

if [ ! -f "$DATA_FILE" ]; then
  echo "Error: segments_data.json not found: $DATA_FILE"
  set +x
  exit 1
fi

# --- User Input ---
# Segment must already exist -- burning needs a counter to increment against.
SEGMENT_JSON=$(termux-dialog text -t "Segment name (must exist in segments_data.json)")
SEGMENT_NAME=$(echo "$SEGMENT_JSON" | jq -r '.text // ""' | tr '[:upper:]' '[:lower:]')

if [ -z "$SEGMENT_NAME" ]; then
  echo "No segment entered. Exiting gracefully."
  set +x
  exit 0
fi

COUNTER=$(jq -r --arg name "$SEGMENT_NAME" \
  '.segments[] | select(.name == $name) | .counter' "$DATA_FILE")

if [ -z "$COUNTER" ]; then
  echo "CRITICAL ERROR: Segment '$SEGMENT_NAME' not found in $DATA_FILE"
  echo "ACTION REQUIRED: add it with segment_manager.py first, or check spelling."
  set +x
  exit 1
fi

# Copy hashtags to clipboard, same as segment_manager's hashtags-only
# option -- but inline, no dependency on calling segment_manager.py.
# Reads straight from segments_data.json (must have valid JSON hashtags
# array for this segment).
HASHTAGS=$(jq -r --arg name "$SEGMENT_NAME" '.segments[] | select(.name == $name) | .hashtags | join(" ")' "$DATA_FILE")
if [ -n "$HASHTAGS" ]; then
    echo -n "$HASHTAGS" | termux-clipboard-set
    echo "Copied hashtags to clipboard: $HASHTAGS"
else
    echo "! No hashtags found for '$SEGMENT_NAME' -- clipboard untouched"
fi

# 1. Define the full path for the segment directory inside shared storage.
TARGET_PATH="$SHARED_STORAGE_ROOT/$SEGMENT_NAME"
echo "Attempting to create directory at: $TARGET_PATH"

# --- Execution: Directory Creation ---
mkdir -p "$TARGET_PATH"

if [ $? -ne 0 ]; then
    echo "CRITICAL ERROR: Failed to create target directory: $TARGET_PATH"
    set +x
    exit 1
fi

echo "SUCCESS: Directory '$TARGET_PATH' created."

# 2. Move video files from each source, one file at a time. (Stills
#    excluded here on purpose -- burn_thumb_core is a video-only ffmpeg
#    pass. If you want photos routed into the segment folder too without
#    labeling, tell me and I'll split this into a move-all +
#    burn-videos-only two-pass instead.) Never overwrites: a file whose
#    name already exists in the target is skipped and reported (same rule
#    as org-media) -- two sources can hold the same basename, and a bulk
#    mv would silently overwrite one with the other.
moved=0; skipped=0
for SOURCE_PATH in "${SOURCES[@]}"; do
  echo "Searching for files in: $SOURCE_PATH"
  while IFS= read -r -d '' f; do
    if [ -e "$TARGET_PATH/$(basename "$f")" ]; then
      echo "! skipping $(basename "$f") (already in $TARGET_PATH)"
      skipped=$((skipped + 1))
      continue
    fi
    mv "$f" "$TARGET_PATH/" && moved=$((moved + 1))
  done < <(find "$SOURCE_PATH" -maxdepth 1 -type f ! -name '.*' \( -iname "*.mp4" -o -iname "*.mov" -o -iname "*.3gp" -o -iname "*.webm" -o -iname "*.mkv" \) -print0)
done
echo "Moved $moved file(s), skipped $skipped (already in target)."

# --- Gallery Refresh Step ---
echo "Moving files complete. Now refreshing the Android Media Gallery..."
termux-media-scan -r "$TARGET_PATH"
for SOURCE_PATH in "${SOURCES[@]}"; do
  termux-media-scan -r "$SOURCE_PATH"
done

# --- Burn stage ---
LABEL_PREFIX="$(echo "${SEGMENT_NAME:0:1}" | tr '[:lower:]' '[:upper:]')${SEGMENT_NAME:1}"
PROCESSED=0

# FIFO burn order: oldest clip first, dated from inside the file
# (ffprobe creation_time -- the same probe week-recap uses), falling back
# to the file's mtime when a clip carries no creation_time. This replaces
# the old alphabetical sort -z, which only matched chronology for
# camera-style timestamp filenames and scrambled everything else (e.g.
# rendered clips with descriptive names). creation_time is stored in UTC,
# but the sort compares epoch seconds to epoch seconds, so the timezone
# never affects the order.
SORTED_FILES=()
while IFS= read -r -d '' rec; do
    SORTED_FILES+=("${rec#*$'\t'}")
done < <(
  while IFS= read -r -d '' f; do
      ct=$(ffprobe -v quiet -show_entries format_tags=creation_time -of csv=p=0 "$f" 2>/dev/null | head -n 1)
      secs=""
      [ -n "$ct" ] && secs=$(date -d "$ct" +%s 2>/dev/null)
      [ -z "$secs" ] && secs=$(stat -c %Y "$f" 2>/dev/null || echo 0)
      printf '%s\t%s\0' "$secs" "$f"
  done < <(find "$TARGET_PATH" -maxdepth 1 -type f ! -name '.*' ! -iname '*_labeled.*' \( -iname '*.mp4' -o -iname '*.mov' -o -iname '*.3gp' -o -iname '*.webm' -o -iname '*.mkv' \) -print0) | sort -z -n
)

# THE ACCUMULATION FIX: this loop rescans the whole TARGET_PATH folder
# every run (needed, since new files can be added between runs). Without
# relocating successfully-burned originals afterward, every re-run would
# rediscover EVERY original ever moved into this folder -- not just new
# ones -- since ! -iname '*_labeled.*' only excludes a file from matching
# itself, it does nothing to stop the file's own unlabeled ORIGINAL from
# being re-matched indefinitely. That's what caused "can only run once or
# things get overwritten": every re-run re-burned every old clip too,
# re-incrementing the counter and overwriting each _labeled output with a
# new (wrong) label number, every single time.
for f in "${SORTED_FILES[@]}"; do
    COUNTER=$((COUNTER + 1))
    LABEL="${LABEL_PREFIX} ${COUNTER}"
    base=$(basename "$f" | sed 's/\.[^.]*$//')
    ext="${f##*.}"
    # Numbered filename: <segment>_<NNNN>_<original base>_labeled.<ext>
    # week-recap parses the episode number (and the date in the base) back
    # out of the folder, so the folder itself is the recap's source of truth.
    output="${TARGET_PATH}/${SEGMENT_NAME}_$(printf '%04d' "$COUNTER")_${base}_labeled.${ext}"

    echo "[$LABEL] $(basename "$f")"
    if _burn_thumb_core "$f" "$output" "$LABEL" "$DUR" "$TIMEOUT_SECS"; then
        termux-media-scan "$output"
        PROCESSED=$((PROCESSED + 1))
        mkdir -p "$TARGET_PATH/.burned_originals"
        mv "$f" "$TARGET_PATH/.burned_originals/" 2>/dev/null
        
    else
        echo "burn failed on $(basename "$f") -- skipping this one, counter rolled back, continuing"
        COUNTER=$((COUNTER - 1))
    fi
done

# Update segments_data.json counter in place -- write to temp then mv,
# so a failed jq run can't leave the schema half-written.
jq --arg name "$SEGMENT_NAME" --argjson counter "$COUNTER" \
  '(.segments[] | select(.name == $name) | .counter) = $counter' \
  "$DATA_FILE" > "${DATA_FILE}.tmp" && mv "${DATA_FILE}.tmp" "$DATA_FILE"

# --- Final Confirmation ---
echo "--------------------------------------------------------"
echo "OK $SEGMENT_NAME: $PROCESSED clips labeled, counter -> $COUNTER"
echo "Files are in: $TARGET_PATH"
echo "--------------------------------------------------------"

set +x
