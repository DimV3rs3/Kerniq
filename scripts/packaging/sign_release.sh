#!/usr/bin/env bash
# Checksums for the Kerniq web installers.
# Detach-signs SHA256SUMS when gpg already has a secret key.
# Does not Authenticode-sign the MSI and does not notarize macOS.
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "Usage: sign_release.sh FILE..." >&2
  echo "Writes SHA256SUMS in the current directory, and SHA256SUMS.asc when gpg can sign." >&2
  exit 1
fi

for file in "$@"; do
  [ -f "$file" ] || {
    echo "missing: $file" >&2
    exit 1
  }
done

sha256sum -- "$@" > SHA256SUMS
echo "Wrote SHA256SUMS"
if command -v gpg >/dev/null 2>&1 && gpg --list-secret-keys >/dev/null 2>&1; then
  gpg --detach-sign --armor --yes -o SHA256SUMS.asc SHA256SUMS
  echo "Wrote SHA256SUMS.asc"
else
  echo "No gpg secret key on this machine. On your computer run:"
  echo "  gpg --detach-sign --armor SHA256SUMS"
fi

cat <<'EOF'

Windows, on a computer that has your code-signing certificate:
  signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a Kerniq-Setup-Windows.msi
Until that signature exists, SmartScreen reports an unknown publisher.

macOS signing and notarization only work on a Mac, and only for an app or a .pkg
you build there. The release file Kerniq-Setup-macOS.command is a Terminal script.

GitHub: Releases, Draft a new release, tag v0.2.1, upload the installers,
SHA256SUMS, and SHA256SUMS.asc.
Users check with:
  sha256sum -c SHA256SUMS
  gpg --verify SHA256SUMS.asc SHA256SUMS
EOF
