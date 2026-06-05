#!/usr/bin/env bash
# gdrive_download.sh — download PUBLIC Google Drive videos/files/folders via gdown
#
# Usage:
#   ./gdrive_download.sh <google_drive_link_or_id> [destination_folder]
#   ./gdrive_download.sh --folder <google_drive_folder_link> [destination_folder]
#
# Examples:
#   ./gdrive_download.sh "https://drive.google.com/file/d/FILE_ID/view" ~/mrblack/content/assets/videos
#   ./gdrive_download.sh --folder "https://drive.google.com/drive/folders/FOLDER_ID" ~/mrblack/content/assets/videos
#
# Notes:
#   - Works only for files shared as "Anyone with the link".
#   - Handles Google's large-file virus-scan confirmation automatically.

set -euo pipefail

DEFAULT_DEST="$HOME/mrblack/content/assets/videos"
GDOWN=(python3 -m gdown)

if [[ "${1:-}" == "--folder" ]]; then
  LINK="${2:?Missing folder link}"
  DEST="${3:-$DEFAULT_DEST}"
  mkdir -p "$DEST"
  echo "📁 Downloading FOLDER → $DEST"
  cd "$DEST" && "${GDOWN[@]}" --folder --remaining-ok "$LINK"
else
  LINK="${1:?Missing file link or ID}"
  DEST="${2:-$DEFAULT_DEST}"
  mkdir -p "$DEST"
  echo "🎬 Downloading FILE → $DEST"
  cd "$DEST" && "${GDOWN[@]}" --fuzzy "$LINK"
fi

echo "✅ Done. Contents of $DEST:"
ls -lh "$DEST"
