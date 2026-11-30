#!/usr/bin/env bash
set -euo pipefail

readonly native_publication_owner=0
readonly native_publication_group=0
readonly native_publication_root=/opt/weather/operators/native-publications
readonly schema_operator_root=/opt/weather/operators/schema-preserving-release

# install one prepared ordinary descendant for the fixed native release controller
(($# == 3)) || {
  printf 'usage: install-native-descendant-publication.sh PUBLICATION_JSON PUBLICATION_SHA256 OPERATOR_BUNDLE_SHA256\n' >&2
  exit 2
}
[[ "$EUID" == "$native_publication_owner" ]] || {
  printf 'error: native descendant publication installation requires root\n' >&2
  exit 1
}
publication=$1
expected_sha=$2
bundle_sha=$3

# report a bounded installation failure
fail() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

# hash one exact regular file
file_sha() {
  sha256sum -- "$1" | awk '{print $1}'
}

# require one canonical owner-controlled directory
require_directory() {
  local path=$1 mode=$2
  [[ -d "$path" && ! -L "$path" && "$(realpath -e -- "$path")" == "$path" &&
    "$(stat -c '%u:%g:%a' -- "$path")" == "$native_publication_owner:$native_publication_group:$mode" ]] ||
    fail "native descendant publication directory differs: $path"
}

# require one canonical owner-controlled regular file
require_file() {
  local path=$1 mode=$2 maximum=${3:-1048576}
  [[ -f "$path" && ! -L "$path" && "$(realpath -e -- "$path")" == "$path" &&
    "$(stat -c '%u:%g:%a:%h' -- "$path")" == "$native_publication_owner:$native_publication_group:$mode:1" &&
    "$(stat -c '%s' -- "$path")" -gt 0 && "$(stat -c '%s' -- "$path")" -le "$maximum" ]] ||
    fail "native descendant publication file differs: $path"
}

[[ "$publication" == /* && "$expected_sha" =~ ^[a-f0-9]{64}$ &&
  "$bundle_sha" =~ ^[a-f0-9]{64}$ ]] || fail "native descendant publication arguments differ"
require_file "$publication" 600
[[ "$(file_sha "$publication")" == "$expected_sha" ]] || fail "native descendant publication checksum differs"

# bind validation to one already installed content-addressed operator bundle
bundle="$schema_operator_root/$bundle_sha"
validator="$bundle/schema-preserving-release.mjs"
operator="$bundle/schema-preserving-release.sh"
require_directory "$schema_operator_root" 755
# match the bound operator's installed bundle requirement
require_directory "$bundle" 755
[[ "$(find -P "$bundle" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort)" == \
  $'schema-preserving-release.mjs\nschema-preserving-release.sh' ]] ||
  fail "schema-preserving operator bundle members differ"
require_file "$validator" 644
require_file "$operator" 755
manifest="$(file_sha "$validator")  schema-preserving-release.mjs"$'\n'
manifest+="$(file_sha "$operator")  schema-preserving-release.sh"$'\n'
[[ "$(printf '%s' "$manifest" | sha256sum | awk '{print $1}')" == "$bundle_sha" ]] ||
  fail "schema-preserving operator bundle checksum differs"

# derive the target only through the installed validator and admit its complete contract
release=$(node --max-old-space-size=64 "$validator" field "$publication" targetRelease) ||
  fail "native descendant publication target differs"
[[ "$release" =~ ^[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[1-9][0-9]?$ ]] ||
  fail "native descendant publication target differs"
node --max-old-space-size=64 "$validator" validate-publication "$publication" "$release" >/dev/null ||
  fail "native descendant publication contract differs"
[[ "$(node --max-old-space-size=64 "$validator" field "$publication" contractVersion)" == \
    weather-schema-preserving-native-descendant-publication/v1 &&
  "$(node --max-old-space-size=64 "$validator" field "$publication" validatorSha256)" == "$(file_sha "$validator")" &&
  "$(node --max-old-space-size=64 "$validator" field "$publication" operatorSha256)" == "$(file_sha "$operator")" ]] ||
  fail "native descendant publication operator identity differs"

# create only the fixed private publication roots beneath the existing operator root
require_directory "$(dirname "$native_publication_root")" 755
for directory in "$native_publication_root" "$native_publication_root/by-release"; do
  if [[ ! -e "$directory" && ! -L "$directory" ]]; then
    install -d -m 0700 -o "$native_publication_owner" -g "$native_publication_group" -- "$directory"
  fi
  require_directory "$directory" 700
done

# serialize create-once publication without entering the release lifecycle
exec 9>"$native_publication_root/.install.lock"
chmod 0600 "$native_publication_root/.install.lock"
flock -x 9
target="$native_publication_root/by-release/$release"

# verify one complete immutable publication directory
verify_target() {
  require_directory "$target" 700
  [[ "$(find -P "$target" -mindepth 1 -maxdepth 1 -printf '%f\n' | LC_ALL=C sort)" == \
    $'publication.json\npublication.sha256' ]] || fail "installed native descendant publication members differ"
  require_file "$target/publication.json" 600
  require_file "$target/publication.sha256" 600 83
  [[ "$(file_sha "$target/publication.json")" == "$expected_sha" &&
    "$(cat -- "$target/publication.sha256")" == "$expected_sha  publication.json" &&
    "$(wc -c <"$target/publication.sha256")" == 83 ]] ||
    fail "installed native descendant publication differs"
  cmp -s -- "$publication" "$target/publication.json" ||
    fail "installed native descendant publication bytes differ"
  node --max-old-space-size=64 "$validator" validate-publication "$target/publication.json" "$release" >/dev/null ||
    fail "installed native descendant publication contract differs"
}

# admit an exact retry or publish both files by one same-filesystem directory rename
if [[ -e "$target" || -L "$target" ]]; then
  verify_target
else
  temporary=$(mktemp -d "$native_publication_root/by-release/.install.XXXXXX")
  trap 'rm -rf -- "$temporary"' EXIT
  install -m 0600 -o "$native_publication_owner" -g "$native_publication_group" -- \
    "$publication" "$temporary/publication.json"
  printf '%s  publication.json\n' "$expected_sha" >"$temporary/publication.sha256"
  chown "$native_publication_owner:$native_publication_group" "$temporary/publication.sha256"
  chmod 0600 "$temporary/publication.sha256"
  chmod 0700 "$temporary"
  [[ "$(file_sha "$temporary/publication.json")" == "$expected_sha" ]] &&
    cmp -s -- "$publication" "$temporary/publication.json" ||
    fail "copied native descendant publication bytes differ"
  node --max-old-space-size=64 "$validator" validate-publication "$temporary/publication.json" "$release" >/dev/null ||
    fail "copied native descendant publication contract differs"
  sync -f "$temporary/publication.json" "$temporary/publication.sha256" "$temporary"
  mv -T -- "$temporary" "$target"
  trap - EXIT
  sync -f "$native_publication_root/by-release"
  verify_target
fi

printf 'Installed native descendant publication %s for %s.\n' "$expected_sha" "$release"
