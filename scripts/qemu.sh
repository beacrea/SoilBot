#!/usr/bin/env bash
# Boot the real ESP32-S3 firmware in Espressif's QEMU and check it end to end.
# Works in Claude Code cloud sessions (no token, no WebSocket) and in CI.
#
#   scripts/qemu.sh            # or: make qemu
#
# Builds sim/qemu/soilbot-qemu.yaml (device packages; scripted mV instead of the
# ADC, which QEMU doesn't emulate), runs it headless, and asserts from the serial log:
#   - exactly one boot (no panic/watchdog reboot loop), no Guru Meditation/abort
#   - every zone reaches all four bands (DRY, NEED_WATER, GREAT, TOO_WET)
#
# Environment: QEMU_SECONDS (run time, default 60), QEMU_OUT (default build/qemu),
#   QEMU_SKIP_BUILD=1, ESPHOME, PYTHON.   Exit: 0 pass, 1 check failed, 2 setup error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
ESPHOME="${ESPHOME:-esphome}"
SECONDS_TO_RUN="${QEMU_SECONDS:-60}"
OUT="${QEMU_OUT:-build/qemu}"
YAML=sim/qemu/soilbot-qemu.yaml
IMAGE=sim/qemu/.esphome/build/soilbot-qemu/build/firmware.factory.bin
FLASH_SIZE=4M   # must match CONFIG_ESPTOOLPY_FLASHSIZE of the build

# Pinned to the version ESP-IDF 6.1's tools.json ships (idf.py qemu uses the same build).
QEMU_VER=esp_develop_9.2.2_20260417
QEMU_TAG=esp-develop-9.2.2-20260417
QEMU_SHA256=0eecb2a34a5586c0e59110f77b9343b7b336e82fdb0e1a30e1dc1bab8a547e35
QEMU_DIR=.cache/qemu/$QEMU_VER
QEMU_BIN=$QEMU_DIR/qemu/bin/qemu-system-xtensa

die() { echo "qemu: $*" >&2; exit 2; }

if [[ ! -x "$QEMU_BIN" ]]; then
  [[ "$(uname -sm)" == "Linux x86_64" ]] || die "prebuilt QEMU is only fetched for Linux x86_64; install espressif/qemu and edit QEMU_BIN"
  mkdir -p "$QEMU_DIR"
  tarball="$QEMU_DIR/qemu.tar.xz"
  curl -fsSL -o "$tarball" \
    "https://github.com/espressif/qemu/releases/download/$QEMU_TAG/qemu-xtensa-softmmu-${QEMU_VER}-x86_64-linux-gnu.tar.xz"
  echo "$QEMU_SHA256  $tarball" | sha256sum -c --quiet || die "QEMU download checksum mismatch"
  tar -xf "$tarball" -C "$QEMU_DIR" && rm "$tarball"
fi
# Runtime libraries per Espressif's QEMU docs (Debian/Ubuntu package names).
QEMU_DEPS=(libgcrypt20 libglib2.0-0 libpixman-1-0 libsdl2-2.0-0 libslirp0)
missing_libs() { ldd "$QEMU_BIN" | awk '/not found/ {print $1}'; }
if [[ -n "$(missing_libs)" ]]; then
  SUDO=""
  if [[ $EUID -ne 0 ]] && command -v sudo >/dev/null; then SUDO="sudo -n"; fi
  if command -v apt-get >/dev/null && { [[ $EUID -eq 0 ]] || [[ -n "$SUDO" ]]; }; then
    echo "qemu: installing runtime libraries: ${QEMU_DEPS[*]}"
    $SUDO apt-get install -y -qq "${QEMU_DEPS[@]}" >/dev/null 2>&1 \
      || { $SUDO apt-get update -qq >/dev/null && $SUDO apt-get install -y -qq "${QEMU_DEPS[@]}" >/dev/null; }
  fi
  [[ -z "$(missing_libs)" ]] || die "QEMU is missing libraries: $(missing_libs | tr '\n' ' ')(Debian/Ubuntu: apt-get install ${QEMU_DEPS[*]})"
fi

if [[ "${QEMU_SKIP_BUILD:-}" != "1" ]]; then
  "$ESPHOME" compile "$YAML"
fi
[[ -f "$IMAGE" ]] || die "firmware image missing: $IMAGE"

mkdir -p "$OUT"
cp "$IMAGE" "$OUT/flash.bin"
truncate -s "$FLASH_SIZE" "$OUT/flash.bin"
echo "qemu: running firmware for ${SECONDS_TO_RUN}s"
set +e
timeout "$SECONDS_TO_RUN" "$QEMU_BIN" -nographic -machine esp32s3 \
  -drive "file=$OUT/flash.bin,if=mtd,format=raw" -serial mon:stdio </dev/null >"$OUT/serial.raw.log" 2>&1
rc=$?
set -e
[[ $rc -eq 124 ]] || die "QEMU exited early (rc=$rc); see $OUT/serial.raw.log"
sed 's/\x1b\[[0-9;]*m//g' "$OUT/serial.raw.log" | tr -d '\r' >"$OUT/serial.log"
grep -a '\[soilbot\]' "$OUT/serial.log" || true

fails=()
boots=$(grep -ac 'rst:0x' "$OUT/serial.log" || true)
[[ "$boots" -eq 1 ]] || fails+=("expected 1 boot, saw $boots (reboot loop?)")
if grep -aqiE 'Guru Meditation|abort\(\)|panic' "$OUT/serial.log"; then fails+=("crash marker in serial log"); fi
# zone lines look like "[I][soilbot:106]: z1 GREAT Default 1650mV 75%"
zones=$(grep -aoE ': z[0-9]+ (DRY|NEED_WATER|GREAT|TOO_WET) ' "$OUT/serial.log" | awk '{print $2}' | sort -u || true)
[[ -n "$zones" ]] || fails+=("no zone status lines (firmware never reached the zone loop)")
for z in $zones; do
  for band in DRY NEED_WATER GREAT TOO_WET; do
    if ! grep -aq ": $z $band " "$OUT/serial.log"; then fails+=("$z never reported $band"); fi
  done
done

{
  echo '<?xml version="1.0" encoding="UTF-8"?>'
  echo "<testsuite name=\"soilbot-qemu\" tests=\"1\" failures=\"$([[ ${#fails[@]} -eq 0 ]] && echo 0 || echo 1)\">"
  if [[ ${#fails[@]} -eq 0 ]]; then
    echo "  <testcase classname=\"qemu\" name=\"esp32s3-boot-and-bands\" time=\"$SECONDS_TO_RUN\"/>"
  else
    echo "  <testcase classname=\"qemu\" name=\"esp32s3-boot-and-bands\" time=\"$SECONDS_TO_RUN\"><failure message=\"${fails[0]}\">$(printf '%s; ' "${fails[@]}")</failure></testcase>"
  fi
  echo '</testsuite>'
} >"$OUT/junit.xml"

if [[ ${#fails[@]} -gt 0 ]]; then
  printf 'qemu: FAIL: %s\n' "${fails[@]}"
  exit 1
fi
echo "qemu: PASS: 1 boot, zones $(echo $zones | tr '\n' ' ')reached all four bands; log in $OUT/serial.log"
