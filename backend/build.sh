#!/usr/bin/env bash
# build.sh — Render build for sepsis-sentinel-backend (native Python runtime).
#
# Render's native Python runtime ships no Tesseract, and the OCR pipeline
# (app.ocr) shells out to the `tesseract` binary. Instead of switching the
# service to Docker, this script vendors Tesseract the same way the proven
# local setup (~/tools/tess) does it: download the Debian bookworm .deb
# packages, extract them into ./vendor/tesseract, and let start.sh put the
# extracted tree on PATH / LD_LIBRARY_PATH / TESSDATA_PREFIX.
#
# Steps: (1) pip install (unchanged from the previous buildCommand);
# (2) apt-get with all state redirected into a temp dir — no root, no
# system changes — downloads the full bookworm dependency closure of
# tesseract-ocr + eng + osd; (3) dpkg-deb -x extracts every package except
# the host core runtime (libc6 / libstdc++6 / libgcc-s1 — provided by any
# Debian base, including Render's — and debconf, which is installer
# machinery with no runtime role).
#
# Idempotent: the vendor tree is rebuilt from scratch on every run.
# Set SKIP_PIP_INSTALL=1 to run only the vendoring step (local testing).
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"

if [ "${SKIP_PIP_INSTALL:-0}" != "1" ]; then
  pip install -r requirements.txt
fi

VENDOR_DIR="$PWD/vendor/tesseract"
WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

mkdir -p "$WORK_DIR/lists/partial" "$WORK_DIR/cache/archives/partial"
: > "$WORK_DIR/status"
# [trusted=yes]: harmless on Debian (Render) where the bookworm keyring is
# present and signatures verify; required on hosts without the Debian
# keyring (e.g. the Ubuntu dev VM) so the same script works in both.
cat > "$WORK_DIR/sources.list" <<'EOF'
deb [trusted=yes] http://deb.debian.org/debian bookworm main
deb [trusted=yes] http://deb.debian.org/debian bookworm-updates main
EOF

APT_OPTS=(
  -o "Dir::State::Lists=$WORK_DIR/lists"
  -o "Dir::Cache=$WORK_DIR/cache"
  -o "Dir::State::status=$WORK_DIR/status"
  -o "Dir::Etc::sourcelist=$WORK_DIR/sources.list"
  -o "Dir::Etc::sourceparts=-"
  -o "APT::Sandbox::User=root"
)

# Empty status file => apt treats nothing as installed and downloads the
# complete runtime closure, so the vendor tree does not depend on which
# libraries Render's base image happens to carry.
apt-get "${APT_OPTS[@]}" update
apt-get "${APT_OPTS[@]}" -y --download-only --no-install-recommends \
  install tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd

rm -rf "$VENDOR_DIR"
mkdir -p "$VENDOR_DIR"
EXCLUDE_RE='^(libc6|libstdc\+\+6|libgcc-s1|gcc-12-base|debconf)_'
for deb in "$WORK_DIR"/cache/archives/*.deb; do
  base="$(basename "$deb")"
  if [[ "$base" =~ $EXCLUDE_RE ]]; then
    echo "build.sh: not vendoring host-core package: $base"
    continue
  fi
  dpkg-deb -x "$deb" "$VENDOR_DIR"
done

# Fail loudly if the OCR runtime is incomplete — a silent partial vendor
# would only surface as OCR errors at request time.
test -x "$VENDOR_DIR/usr/bin/tesseract" || {
  echo "build.sh: ERROR — vendored tesseract binary missing" >&2; exit 1; }
test -f "$VENDOR_DIR/usr/share/tesseract-ocr/5/tessdata/eng.traineddata" || {
  echo "build.sh: ERROR — eng.traineddata missing from vendor tree" >&2; exit 1; }
test -f "$VENDOR_DIR/usr/share/tesseract-ocr/5/tessdata/osd.traineddata" || {
  echo "build.sh: ERROR — osd.traineddata missing from vendor tree" >&2; exit 1; }

echo "build.sh: vendored Tesseract ready at $VENDOR_DIR"
