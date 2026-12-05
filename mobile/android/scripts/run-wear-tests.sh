#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=mobile/android/scripts/android-env.sh
source "${ROOT}/scripts/android-env.sh"

: "${WEATHER_HTTPS_FIXTURE_CA_PEM:?missing trusted fixture ca}"
: "${WEATHER_HTTPS_FIXTURE_ANDROID_ORIGIN:?missing trusted android fixture origin}"
: "${WEATHER_HTTPS_FIXTURE_ANDROID_UNTRUSTED_ORIGIN:?missing untrusted android fixture origin}"

EVIDENCE_DIR="${1:?usage: run-wear-tests.sh EVIDENCE_DIR}"
GENERATED_RES="$(mktemp -d "${TMPDIR:-/tmp}/weather-wear-fixture-res.XXXXXX")"
mkdir -p "${EVIDENCE_DIR}" "${GENERATED_RES}/raw" "${GENERATED_RES}/xml"
EVIDENCE_DIR="$(cd "${EVIDENCE_DIR}" && pwd)"

# remove only this run's ephemeral trust material
# shellcheck disable=SC2329
cleanup() {
  # guard deletion by the script-owned prefix
  if [[ "${GENERATED_RES}" == "${TMPDIR:-/tmp}"/weather-wear-fixture-res.* ]]; then
    rm -rf -- "${GENERATED_RES}"
  fi
}
trap cleanup EXIT

cp "${WEATHER_HTTPS_FIXTURE_CA_PEM}" "${GENERATED_RES}/raw/native_fixture_ca.pem"
cat >"${GENERATED_RES}/xml/network_security_config.xml" <<'XML'
<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <base-config cleartextTrafficPermitted="false">
        <trust-anchors>
            <certificates src="system" />
        </trust-anchors>
    </base-config>
    <domain-config cleartextTrafficPermitted="false">
        <domain includeSubdomains="false">10.0.2.2</domain>
        <trust-anchors>
            <certificates src="system" />
            <certificates src="@raw/native_fixture_ca" />
        </trust-anchors>
    </domain-config>
</network-security-config>
XML

export GRADLE_USER_HOME="${GRADLE_USER_HOME:-${HOME}/.gradle}"
STATUS=0
# isolate each task graph and preserve its output before another task can reuse it
for device in wearSmall wearLarge; do
  marker="${EVIDENCE_DIR}/output-directory-${device}.txt"
  rm -f -- "${marker}"
  set +e
  WEATHER_WEAR_GMD_TASK="${device}DebugAndroidTest" WEATHER_WEAR_OUTPUT_MARKER="${marker}" \
    "${ROOT}/gradlew" -p "${ROOT}" --no-daemon --no-configuration-cache \
    --init-script "${ROOT}/scripts/wear-test-output.init.gradle" \
    -PweatherLiveWidgetRefresh=false \
    -PweatherFixtureResDir="${GENERATED_RES}" \
    -Pandroid.experimental.testOptions.managedDevices.maxConcurrentDevices=1 \
    -Pandroid.testInstrumentationRunnerArguments.fixtureOrigin="${WEATHER_HTTPS_FIXTURE_ANDROID_ORIGIN}" \
    -Pandroid.testInstrumentationRunnerArguments.untrustedFixtureOrigin="${WEATHER_HTTPS_FIXTURE_ANDROID_UNTRUSTED_ORIGIN}" \
    ":wear:${device}DebugAndroidTest" 2>&1 | tee "${EVIDENCE_DIR}/gradle-${device}.txt"
  device_status="${PIPESTATUS[0]}"
  set -e
  # preserve failure status while still exercising the other required watch size
  if [[ "${device_status}" -ne 0 ]]; then
    STATUS="${device_status}"
  fi
  result_xml="${ROOT}/wear/build/outputs/androidTest-results/managedDevice/debug/${device}/TEST-${device}.xml"
  # retain available failure evidence as well as successful receipts
  if [[ -f "${result_xml}" ]]; then
    cp "${result_xml}" "${EVIDENCE_DIR}/TEST-${device}.xml"
  fi
  # accept only the exact task-declared directory within generated watch build output
  if ! python3 - "${marker}" "${ROOT}/wear/build" "${EVIDENCE_DIR}/additional-output/${device}" <<'PY'
import pathlib
import shutil
import sys

marker, build_root, destination = map(pathlib.Path, sys.argv[1:])
# reject missing discovery rather than guessing agp's internal artifact layout
if not marker.is_file():
    raise SystemExit("missing Wear collector directory marker")
source = pathlib.Path(marker.read_text().strip()).resolve()
# constrain the copy to this module's generated output tree
if not source.is_relative_to(build_root.resolve()) or not source.is_dir():
    raise SystemExit("invalid or missing Wear collector directory")
shutil.copytree(source, destination, dirs_exist_ok=True)
PY
  then
    STATUS=1
  fi
done

# require complete device receipts and collected visual evidence
if [[ "${STATUS}" -eq 0 ]]; then
  python3 - "${EVIDENCE_DIR}" <<'PY'
import pathlib
import sys
import xml.etree.ElementTree as element_tree

evidence_root = pathlib.Path(sys.argv[1])
additional_root = evidence_root / "additional-output"
# validate every required managed-device receipt
for device in ("wearSmall", "wearLarge"):
    receipt_path = evidence_root / f"TEST-{device}.xml"
    if not receipt_path.is_file():
        raise SystemExit(f"missing Wear managed-device receipt: {receipt_path}")
    receipt = element_tree.parse(receipt_path).getroot()
    # require all journeys rather than accepting a partial successful subset
    if receipt.attrib.get("tests") != "8":
        raise SystemExit(f"incomplete Wear managed-device receipt: {receipt_path}")
    if any(receipt.attrib.get(name, "0") != "0" for name in ("errors", "failures", "skipped")):
        raise SystemExit(f"unsuccessful Wear managed-device receipt: {receipt.attrib}")
    output = additional_root / device
    # retain each required forecast screen and production tile rendering
    for pattern in ("normal.png", "overnight.png", "unavailable.png", "tile-current-*.png", "tile-unavailable-*.png", "tile-enlarged-font-*.png"):
        matches = list(output.rglob(pattern))
        if len(matches) != 1 or matches[0].stat().st_size == 0:
            raise SystemExit(f"missing or ambiguous Wear screenshot {device}/{pattern}")
PY
fi
exit "${STATUS}"
