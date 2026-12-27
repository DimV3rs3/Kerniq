#!/usr/bin/env bash
# Kerniq installer for Linux and macOS.
# Finds Python 3.11+ and hands off to scripts/install_core.py.
# Does not use sudo. Does not install into the system site-packages.
# A project .venv is created by install_core.py.

ROOT="$(cd "$(dirname "$0")/.." && pwd)" || exit 1
cd "$ROOT" || exit 1

die() {
  printf 'kerniq install: %s\n' "$*" >&2
  exit 1
}

py_ok() {
  [ -n "${1:-}" ] || return 1
  "$1" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1
}

find_python() {
  local candidate exe
  if [ -n "${KERNIQ_PYTHON:-}" ]; then
    if py_ok "$KERNIQ_PYTHON"; then
      printf '%s' "$KERNIQ_PYTHON"
      return 0
    fi
    echo "KERNIQ_PYTHON is set but is not Python 3.11+: $KERNIQ_PYTHON" >&2
    return 1
  fi
  for candidate in \
    "$ROOT/.venv/bin/python" \
    "$ROOT/.kerniq/runtime/python/bin/python3" \
    "$ROOT/.kerniq/runtime/python/bin/python"
  do
    if py_ok "$candidate"; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  # Any python3.X on PATH. Highest version first. 3.10 and older fail py_ok.
  # This is not a list of allowed minors: 3.14, 3.15 and later are included.
  while IFS= read -r candidate; do
    [ -n "$candidate" ] || continue
    exe="$(command -v "$candidate" 2>/dev/null)" || continue
    if py_ok "$exe"; then
      printf '%s' "$exe"
      return 0
    fi
  done < <(compgen -c | grep -E '^(python3(\.[0-9]+)?|python)$' | sort -uVr)
  return 1
}

download_private_python() {
  local trip url archive dest
  command -v curl >/dev/null 2>&1 || {
    echo "curl is not installed, so a private Python cannot be downloaded." >&2
    return 1
  }
  command -v tar >/dev/null 2>&1 || {
    echo "tar is not installed, so a private Python cannot be unpacked." >&2
    return 1
  }
  case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) trip="x86_64-unknown-linux-gnu" ;;
    Linux-aarch64|Linux-arm64) trip="aarch64-unknown-linux-gnu" ;;
    Darwin-arm64) trip="aarch64-apple-darwin" ;;
    Darwin-x86_64) trip="x86_64-apple-darwin" ;;
    *)
      echo "No private Python build for $(uname -s) $(uname -m)." >&2
      return 1
      ;;
  esac
  echo "Python 3.11+ was not found. Downloading a private copy into .kerniq/runtime (no sudo)..." >&2
  url="$(
    curl -fsSL --retry 3 -A "Kerniq-installer" \
      "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest" \
      | grep -oE "https://[^\"]+cpython-[0-9]+\.[0-9]+\.[0-9]+\+[^\"]+${trip}-install_only[^\"]*\\.tar\\.gz" \
      | grep -vE 'freethreaded|debug|stripped' \
      | while IFS= read -r one; do
          [ -n "$one" ] || continue
          ver="$(printf '%s\n' "$one" | grep -oE 'cpython-[0-9]+\.[0-9]+\.[0-9]+' | head -n 1 | sed 's/^cpython-//')"
          major="${ver%%.*}"
          rest="${ver#*.}"
          minor="${rest%%.*}"
          case "${major}${minor}" in
            ''|*[!0-9]*) continue ;;
          esac
          if [ "$major" -lt 3 ]; then
            continue
          fi
          if [ "$major" -eq 3 ] && [ "$minor" -lt 11 ]; then
            continue
          fi
          printf '%s %s\n' "$ver" "$one"
        done \
      | sort -V \
      | tail -n 1 \
      | cut -d' ' -f2-
  )"
  if [ -z "$url" ]; then
    echo "Could not find a Python build for ${trip}." >&2
    return 1
  fi
  mkdir -p "$ROOT/.kerniq" || return 1
  archive="$ROOT/.kerniq/python.tar.gz"
  echo "Downloading ${url}" >&2
  if ! curl -fL --retry 3 -A "Kerniq-installer" -o "$archive" "$url"; then
    rm -f "$archive"
    echo "Download failed." >&2
    return 1
  fi
  dest="$ROOT/.kerniq/runtime"
  rm -rf "$dest"
  mkdir -p "$dest" || return 1
  if ! tar -xzf "$archive" -C "$dest"; then
    echo "Could not unpack the downloaded Python." >&2
    return 1
  fi
  rm -f "$archive"
  if [ -x "$dest/python/bin/python3" ]; then
    printf '%s' "$dest/python/bin/python3"
    return 0
  fi
  echo "The archive unpacked, but python/bin/python3 is missing." >&2
  return 1
}

PY=""
if ! PY="$(find_python)"; then
  if [ "${KERNIQ_NO_DOWNLOAD:-}" = "1" ]; then
    die "Python 3.11+ was not found, and KERNIQ_NO_DOWNLOAD=1. Install Python 3.11+ and run this script again. sudo is not used."
  fi
  if ! PY="$(download_private_python)"; then
    die "Python 3.11+ was not found and a private copy could not be downloaded. Install Python 3.11+ from your distribution or from https://www.python.org/downloads/ and run: bash scripts/install.sh"
  fi
  export KERNIQ_CREATED_RUNTIME=1
fi

if [ ! -f "$ROOT/scripts/install_core.py" ]; then
  die "scripts/install_core.py is missing. This tree is incomplete."
fi

exec "$PY" "$ROOT/scripts/install_core.py" "$@"
