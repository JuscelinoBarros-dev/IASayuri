#!/usr/bin/env bash
set -euo pipefail

SRC_FILE="/home/juscelino-barros/IASayuri/memory/historico_sayuri.txt"
DEST_FILE="gdrive:IASayuri/memory/historico_sayuri.txt"

if [ ! -f "$SRC_FILE" ]; then
  echo "Arquivo de histórico não encontrado: $SRC_FILE" >&2
  exit 0
fi

rclone copyto "$SRC_FILE" "$DEST_FILE" --create-empty-src-dirs
