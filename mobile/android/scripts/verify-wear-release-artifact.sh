#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=mobile/android/scripts/android-env.sh
source "${ROOT}/scripts/android-env.sh"
APK="${1:-${ROOT}/wear/build/outputs/apk/release/wear-release-unsigned.apk}"

# require the unsigned or signed wear release output
if [[ ! -f "${APK}" ]]; then
  printf 'missing Wear release apk: %s\n' "${APK}" >&2
  exit 1
fi

TEMP_DIR="$(mktemp -d)"
STRINGS_FILE="$(mktemp)"
# remove only this scan's extracted release material
trap 'rm -rf "${TEMP_DIR}"; rm -f "${STRINGS_FILE}"' EXIT
unzip -q "${APK}" -d "${TEMP_DIR}"
find "${TEMP_DIR}" -type f -exec strings {} + >"${STRINGS_FILE}"

# reject debug preview, clock, fixture controls, and non-production origins
if grep -E -q \
  'TilePreviewActivity|weather-wear-debug|Fixture|SET_FIXTURE|SEED_PERSISTENCE|VERIFY_PERSISTENCE|127\.0\.0\.1|10\.0\.2\.2|localhost|Weather Native (Fixture|HTTPS)|native_fixture_ca|untrustedFixture|fixtureOrigin|fixtureUsername|fixturePassword|onReceivedSslError.*proceed' \
  "${STRINGS_FILE}"; then
  printf 'Wear release artifact contains a forbidden debug control, fixture control, origin, or tls bypass\n' >&2
  exit 1
fi

# require direct access to the one fixed public forecast endpoint
if ! grep -F -q \
  'https://weather.ballydidean.farm/api/v3/sites/ballydidean/widget-forecast' \
  "${STRINGS_FILE}"; then
  printf 'Wear release artifact is missing the fixed widget endpoint\n' >&2
  exit 1
fi

# reject common embedded credential forms
if grep -E -q \
  'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|AIza[0-9A-Za-z_-]{30,}|aws_secret_access_key' \
  "${STRINGS_FILE}"; then
  printf 'Wear release artifact contains a credential-shaped value\n' >&2
  exit 1
fi

ANALYZER="${ANDROID_HOME}/cmdline-tools/latest/bin/apkanalyzer"
MANIFEST_FILE="${TEMP_DIR}/AndroidManifest.xml"
"${ANALYZER}" manifest print "${APK}" >"${MANIFEST_FILE}"
MANIFEST="$(cat "${MANIFEST_FILE}")"

# require an independently networked watch-only manifest
for required in \
  'android.permission.INTERNET' \
  'android.hardware.type.watch' \
  'com.google.android.wearable.standalone' \
  'androidx.wear.tiles.action.BIND_TILE_PROVIDER' \
  'com.google.android.wearable.permission.BIND_TILE_PROVIDER' \
  'ForecastActivity' \
  'WeatherTileService'; do
  # fail on every absent required watch contract
  if ! grep -F -q "${required}" <<<"${MANIFEST}"; then
    printf 'Wear release manifest is missing %s\n' "${required}" >&2
    exit 1
  fi
done

# parse multiline analyzer xml without depending on attribute order or whitespace
python3 - "${MANIFEST_FILE}" <<'PY'
import sys
import xml.etree.ElementTree as ET

android = "{http://schemas.android.com/apk/res/android}"
root = ET.parse(sys.argv[1]).getroot()
application = root.find("application")

watch = root.find(f"uses-feature[@{android}name='android.hardware.type.watch']")
# require the watch feature rather than an optional phone surface
if watch is None or watch.get(f"{android}required") != "true":
    raise SystemExit("Wear release does not require watch hardware")

standalone = application.find(f"meta-data[@{android}name='com.google.android.wearable.standalone']") if application is not None else None
# require standalone install metadata rather than phone pairing
if standalone is None or standalone.get(f"{android}value") != "true":
    raise SystemExit("Wear release is not marked standalone")

# retain the explicit cleartext denial
if application is None or application.get(f"{android}usesCleartextTraffic") != "false":
    raise SystemExit("Wear release manifest does not explicitly deny cleartext traffic")
PY

# keep preview, phone UI, app widgets, location, and data-layer dependencies out of wear
if grep -E -q 'TilePreviewActivity|MainActivity|WidgetConfigurationActivity|WeatherWidgetProvider|APPWIDGET|BIND_APPWIDGET|ACCESS_(FINE|COARSE|BACKGROUND)_LOCATION|com\.google\.android\.gms\.wearable' <<<"${MANIFEST}"; then
  printf 'Wear release manifest contains a preview, phone, app-widget, location, or data-layer capability\n' >&2
  exit 1
fi

sha256sum "${APK}"
printf 'Wear release isolation scan passed\n'
