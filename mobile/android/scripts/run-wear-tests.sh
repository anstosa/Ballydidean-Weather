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
set +e
"${ROOT}/gradlew" -p "${ROOT}" --no-daemon \
  -PweatherLiveWidgetRefresh=false \
  -PweatherFixtureResDir="${GENERATED_RES}" \
  -Pandroid.experimental.testOptions.managedDevices.maxConcurrentDevices=1 \
  -Pandroid.testInstrumentationRunnerArguments.fixtureOrigin="${WEATHER_HTTPS_FIXTURE_ANDROID_ORIGIN}" \
  -Pandroid.testInstrumentationRunnerArguments.untrustedFixtureOrigin="${WEATHER_HTTPS_FIXTURE_ANDROID_UNTRUSTED_ORIGIN}" \
  :wear:wearSmallDebugAndroidTest \
  :wear:wearLargeDebugAndroidTest 2>&1 | tee "${EVIDENCE_DIR}/gradle-managed-device.txt"
STATUS="${PIPESTATUS[0]}"
set -e

# retain both exact structured managed-device receipts
for device in wearSmall wearLarge; do
  result_xml="${ROOT}/wear/build/outputs/androidTest-results/managedDevice/debug/${device}/TEST-${device}.xml"
  # retain available failure evidence as well as successful receipts
  if [[ -f "${result_xml}" ]]; then
    cp "${result_xml}" "${EVIDENCE_DIR}/TEST-${device}.xml"
  fi
done

# retain screenshots and additional output without assuming test class names
ADDITIONAL="${ROOT}/wear/build/outputs/managed_device_android_test_additional_output"
if [[ -d "${ADDITIONAL}" ]]; then
  mkdir -p "${EVIDENCE_DIR}/additional-output"
  cp -R "${ADDITIONAL}/." "${EVIDENCE_DIR}/additional-output/"
fi

# require both device receipts to report zero test failures
if [[ "${STATUS}" -eq 0 ]]; then
  python3 - "${EVIDENCE_DIR}/TEST-wearSmall.xml" "${EVIDENCE_DIR}/TEST-wearLarge.xml" <<'PY'
import pathlib
import sys
import xml.etree.ElementTree as element_tree

# validate every required managed-device receipt
for receipt_path in map(pathlib.Path, sys.argv[1:]):
    if not receipt_path.is_file():
        raise SystemExit(f"missing Wear managed-device receipt: {receipt_path}")
    receipt = element_tree.parse(receipt_path).getroot()
    # reject empty suites and every unsuccessful outcome
    if int(receipt.attrib.get("tests", "0")) < 1:
        raise SystemExit(f"empty Wear managed-device receipt: {receipt_path}")
    if any(receipt.attrib.get(name, "0") != "0" for name in ("errors", "failures", "skipped")):
        raise SystemExit(f"unsuccessful Wear managed-device receipt: {receipt.attrib}")
PY
fi
exit "${STATUS}"
