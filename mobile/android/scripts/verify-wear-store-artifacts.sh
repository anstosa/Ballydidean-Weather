#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=mobile/android/scripts/android-env.sh
source "${ROOT}/scripts/android-env.sh"
APK="${1:-${ROOT}/wear/build/outputs/apk/release/wear-release.apk}"
AAB="${2:-${ROOT}/wear/build/outputs/bundle/release/wear-release.aab}"
: "${VERSION_CODE:?VERSION_CODE is required}"
: "${VERSION_NAME:?VERSION_NAME is required}"
: "${ANDROID_UPLOAD_KEYSTORE_FILE:?upload key is required}"
: "${ANDROID_UPLOAD_KEYSTORE_PASSWORD:?upload key password is required}"
: "${ANDROID_UPLOAD_KEY_ALIAS:?upload alias is required}"

# verify release isolation before trusting artifact identity
"${ROOT}/scripts/verify-wear-release-artifact.sh" "${APK}"
ANALYZER="${ANDROID_HOME}/cmdline-tools/latest/bin/apkanalyzer"
test "$("${ANALYZER}" manifest application-id "${APK}")" = farm.ballydidean.weather
test "$("${ANALYZER}" manifest version-code "${APK}")" = "${VERSION_CODE}"
test "$("${ANALYZER}" manifest version-name "${APK}")" = "${VERSION_NAME}"
test "$("${ANALYZER}" manifest debuggable "${APK}")" = false

# reject unsigned or corrupted installable artifacts
signer_digest="$("${ANDROID_HOME}/build-tools/36.0.0/apksigner" verify --print-certs "${APK}" \
  | sed -n 's/^Signer #[0-9][0-9]* certificate SHA-256 digest: //p')"
expected_digest="$(keytool -exportcert \
  -keystore "${ANDROID_UPLOAD_KEYSTORE_FILE}" \
  -storepass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD \
  -alias "${ANDROID_UPLOAD_KEY_ALIAS}" | sha256sum | cut -d ' ' -f 1)"
# require exactly the configured upload certificate rather than any valid apk signer
if [[ "${signer_digest,,}" != "${expected_digest,,}" ]]; then
  printf 'Wear APK signer does not match the configured upload key\n' >&2
  exit 1
fi
# trust only the supplied upload key and require every bundle entry to verify
jarsigner -verify -strict \
  -keystore "${ANDROID_UPLOAD_KEYSTORE_FILE}" \
  -storepass:env ANDROID_UPLOAD_KEYSTORE_PASSWORD \
  "${AAB}" "${ANDROID_UPLOAD_KEY_ALIAS}"
sha256sum "${APK}" "${AAB}"
printf 'signed Wear release artifacts verified\n'
