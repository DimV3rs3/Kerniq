#!/usr/bin/env bash
# Web installer for Linux and macOS.
# Clones DimV3rs3/Kerniq into a folder the user names, then runs scripts/install.sh.
# Base plugins and a settings database are asked there. Both can be skipped.
# On Linux, server mode is asked too. The default is no.
set -euo pipefail

REPO="${KERNIQ_REPO:-https://github.com/DimV3rs3/Kerniq.git}"

say() { printf '%s\n' "$*"; }
die() { printf 'kerniq setup: %s\n' "$*" >&2; exit 1; }

if ! command -v git >/dev/null 2>&1; then
  die "git is not installed. Install git, then run this setup again."
fi

say "Kerniq setup"
say "This downloads the repository into a folder you choose."
say "The installer then asks about the four base plugins. You can refuse them."
say "A settings database is optional. Pressing Enter keeps JSON files."
if [ "$(uname -s)" = "Linux" ]; then
  say "On Linux it also asks whether to install server mode. Pressing Enter means no."
fi
say ""

default="${KERNIQ_DEST:-$HOME/Kerniq}"
if [ -t 0 ]; then
  printf 'Install folder [%s]: ' "$default"
  IFS= read -r dest || dest=""
  dest="${dest:-$default}"
else
  dest="$default"
  say "No terminal. Using $dest"
fi

case "$dest" in
  "~") dest="$HOME" ;;
  "~/"*) dest="$HOME/${dest#~/}" ;;
esac
dest="$(cd "$(dirname "$dest")" 2>/dev/null && pwd)/$(basename "$dest")" || dest="$dest"

if [ -d "$dest/.git" ]; then
  say "Updating the existing clone in $dest"
  git -C "$dest" pull --ff-only
elif [ -e "$dest" ]; then
  if [ ! -d "$dest" ]; then
    die "$dest is not a folder."
  fi
  if [ -n "$(find "$dest" -mindepth 1 -maxdepth 1 -print -quit)" ]; then
    die "$dest is not empty. Choose another folder."
  fi
  rmdir "$dest"
  git clone --depth 1 "$REPO" "$dest"
else
  mkdir -p "$(dirname "$dest")"
  git clone --depth 1 "$REPO" "$dest"
fi

if [ ! -f "$dest/scripts/install.sh" ]; then
  die "The clone has no scripts/install.sh. The repository layout changed."
fi

exec bash "$dest/scripts/install.sh"
