#!/usr/bin/env bash
set -euo pipefail

# Sincroniza apenas o historico (secao 3) de forma independente da identidade (secoes 1 e 2).
SOURCE_HISTORY="${1:-}"
if [ -z "$SOURCE_HISTORY" ]; then
  if [ -f "$HOME/IASayuri/historico_sayuri.txt" ]; then
    SOURCE_HISTORY="$HOME/IASayuri/historico_sayuri.txt"
  else
    SOURCE_HISTORY="$HOME/Desktop/sayuri new/historico_sayuri.txt"
  fi
fi

DRIVE_REMOTE_DIR="${2:-$HOME/GoogleDrive/SayuriV3/memory}"

if [ ! -f "$SOURCE_HISTORY" ]; then
  echo "Arquivo de historico nao encontrado: $SOURCE_HISTORY" >&2
  exit 1
fi

mkdir -p "$DRIVE_REMOTE_DIR"
chmod 700 "$DRIVE_REMOTE_DIR"
cp -p "$SOURCE_HISTORY" "$DRIVE_REMOTE_DIR/historico_sayuri.txt"
chmod 600 "$DRIVE_REMOTE_DIR/historico_sayuri.txt"
echo "Historico sincronizado com sucesso: $SOURCE_HISTORY -> $DRIVE_REMOTE_DIR/historico_sayuri.txt"
