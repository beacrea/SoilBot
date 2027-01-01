#!/usr/bin/env bash
# Run SoilBot's hardware-sim scenarios (Wokwi) against the real ESP32-S3 firmware.
# Build-system agnostic: call it from any CI, or `make hwsim`.
#
#   scripts/hwsim.sh                  # all scenarios in sim/hw/scenarios/
#   scripts/hwsim.sh bands zones      # selected scenarios (by file stem)
#
# Environment:
#   WOKWI_CLI_TOKEN     required: create at https://wokwi.com/dashboard/ci (keep it in your CI's secret store)
#   HWSIM_ALLOW_SKIP=1  exit 0 with a notice when the token is missing (e.g. untrusted/fork builds)
#   HWSIM_SKIP_BUILD=1  reuse an existing firmware image (e.g. built by an earlier pipeline stage)
#   HWSIM_TIMEOUT_MS    per-scenario simulated-time budget (default 120000)
#   HWSIM_OUT           results dir: logs, screenshots, junit.xml (default build/hwsim)
#   ESPHOME, WOKWI_CLI, PYTHON   override tool paths
#
# Exit codes: 0 all passed (or skipped), 1 a scenario failed, 2 setup error.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PROJECT=sim/hw
FIRMWARE="$PROJECT/.esphome/build/soilbot-hwsim/build/firmware.factory.bin"
ESPHOME="${ESPHOME:-esphome}"
WOKWI_CLI="${WOKWI_CLI:-wokwi-cli}"
PYTHON="${PYTHON:-python3}"
TIMEOUT_MS="${HWSIM_TIMEOUT_MS:-120000}"
OUT="${HWSIM_OUT:-build/hwsim}"

die() { echo "hwsim: $*" >&2; exit 2; }

command -v "$WOKWI_CLI" >/dev/null || die "'$WOKWI_CLI' not found: see docker/hwsim.Dockerfile or README 'Hardware-sim in your builds'"

# Token-free checks first, so even skipped builds catch broken wiring or scenarios.
"$PYTHON" tools/check_sim_portability.py
"$WOKWI_CLI" lint "$PROJECT"   # validates part types and every pin name in diagram.json

if [[ -z "${WOKWI_CLI_TOKEN:-}" ]]; then
  if [[ "${HWSIM_ALLOW_SKIP:-}" == "1" ]]; then
    echo "hwsim: WOKWI_CLI_TOKEN not set; diagram checks passed, simulation skipped (HWSIM_ALLOW_SKIP=1)"
    exit 0
  fi
  die "WOKWI_CLI_TOKEN not set (create one at https://wokwi.com/dashboard/ci; or HWSIM_ALLOW_SKIP=1)"
fi

if [[ "${HWSIM_SKIP_BUILD:-}" != "1" ]]; then
  "$ESPHOME" compile "$PROJECT/soilbot-hwsim.yaml"
fi
[[ -f "$FIRMWARE" ]] || die "firmware image missing: $FIRMWARE"

if [[ $# -gt 0 ]]; then
  scenarios=("$@")
else
  scenarios=()
  for f in "$PROJECT"/scenarios/*.scenario.yaml; do
    b="$(basename "$f")"; scenarios+=("${b%.scenario.yaml}")
  done
fi
[[ ${#scenarios[@]} -gt 0 ]] || die "no scenarios found"

mkdir -p "$OUT"
OUT_ABS="$(cd "$OUT" && pwd)"
failed=0
cases=""
for name in "${scenarios[@]}"; do
  file="scenarios/$name.scenario.yaml"   # wokwi-cli resolves it against the project dir
  [[ -f "$PROJECT/$file" ]] || die "no such scenario: $PROJECT/$file"
  echo "::: hwsim $name"
  start=$(date +%s)
  set +e
  "$WOKWI_CLI" "$PROJECT" --scenario "$file" --timeout "$TIMEOUT_MS" \
    --fail-text "Guru Meditation" --serial-log-file "$OUT_ABS/$name.serial.log" \
    2>&1 | tee "$OUT_ABS/$name.log"
  rc=${PIPESTATUS[0]}
  set -e
  secs=$(( $(date +%s) - start ))
  # screenshots from `take-screenshot: save-to:` land next to the project or the cwd
  for png in "$PROJECT"/*.png ./*.png; do [[ -f "$png" ]] && mv "$png" "$OUT_ABS/${name}-$(basename "$png")"; done
  if [[ $rc -eq 0 ]]; then
    echo "::: hwsim $name PASSED (${secs}s)"
    cases+="  <testcase classname=\"hwsim\" name=\"$name\" time=\"$secs\"/>"$'\n'
  else
    why=$([[ $rc -eq 42 ]] && echo "timed out" || echo "exit $rc")
    echo "::: hwsim $name FAILED ($why)"
    failed=$((failed + 1))
    cases+="  <testcase classname=\"hwsim\" name=\"$name\" time=\"$secs\"><failure message=\"$why\">see $name.log</failure></testcase>"$'\n'
  fi
done

cat > "$OUT_ABS/junit.xml" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="soilbot-hwsim" tests="${#scenarios[@]}" failures="$failed">
$cases</testsuite>
EOF
echo "hwsim: ${#scenarios[@]} scenario(s), $failed failed; results in $OUT"
[[ $failed -eq 0 ]] || exit 1
