#!/usr/bin/env bash
set -euo pipefail

server_image=weather-native-server:check
web_image=weather-native-web:check
server=
web=
scratch=

# remove only the containers and fixture file owned by this invocation
cleanup() {
  local status=$? container running
  trap - EXIT
  set +e
  # drain the isolated web before the isolated api
  for container in "$web" "$server"; do
    # skip a container that was never created
    [[ -n "$container" ]] || continue
    running=$(docker inspect --format '{{.State.Running}}' "$container")
    # attempt cleanup even after startup or probe failure
    if [[ "$running" == true ]]; then
      docker stop --time 8 "$container" >/dev/null || status=1
    fi
    # show the bounded fixture diagnostics on a failed smoke
    if ((status != 0)); then
      docker logs --tail 30 "$container" >&2
    fi
    docker rm "$container" >/dev/null || status=1
  done
  # remove the generated dummy password and its private directory
  if [[ -n "$scratch" ]]; then
    # the fixture may have failed before the password was written
    if [[ -e "$scratch/password" ]]; then
      unlink -- "$scratch/password" || status=1
    fi
    rmdir -- "$scratch" || status=1
  fi
  exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# boot only the exact check or release images already loaded by the workflow
if (($# == 1)) && [[ "$1" == --publication ]]; then
  server_image=weather-server:inspect
  web_image=weather-web:inspect
elif (($# != 0)); then
  printf 'usage: bash scripts/verify-native-runtime-image-startup.sh [--publication]\n' >&2
  exit 2
fi
scratch=$(mktemp -d)
printf '%s\n' isolated-smoke-only > "$scratch/password"
chmod 0444 "$scratch/password"
common=(--pull never --network none --read-only --pids-limit 64 --memory 256m)

# poll the real listener without retrying a process that has already exited
wait_for_probe() {
  local container=$1 deadline=$((SECONDS + 15))
  shift
  # account for native process startup on the hosted runner
  while ((SECONDS < deadline)); do
    # stop on an exact successful probe
    if timeout 5s docker exec "$container" "$@"; then
      return
    fi
    # never restart an exited image
    [[ $(docker inspect --format '{{.State.Running}}' "$container") == true ]] || break
    sleep 0.25
  done
  printf 'native image listener probe failed: %s\n' "$container" >&2
  return 1
}

# require a normal service-manager exit from the actual image command
stop_cleanly() {
  local container=$1
  docker stop --time 8 "$container" >/dev/null
  [[ $(docker inspect --format '{{.State.ExitCode}}' "$container") == 0 ]]
}

# require the installed command's ordinary failure rather than a loader or timeout error
expect_startup_failure() {
  local container=$1 expected=$2 output status=0
  shift 2
  output=$(timeout 5s docker exec "$container" "$@" 2>&1) || status=$?
  # match the owned diagnostic pattern when a driver adds platform detail
  # shellcheck disable=SC2053
  if [[ "$status" != 1 || "$output" != $expected ]]; then
    printf 'unexpected native command result (exit %s): %.512s\n' "$status" "$output" >&2
    return 1
  fi
}

# exercise the image's default api command without requiring a live database
server=$(docker create "${common[@]}" \
  --mount "type=bind,source=$scratch/password,target=/weather-ci-password,readonly" \
  --env WEATHER_API_PORT=3001 --env WEATHER_DATABASE_HOST=127.0.0.1 \
  --env WEATHER_DATABASE_NAME=weather --env WEATHER_DATABASE_USER=weather_api \
  --env WEATHER_DATABASE_PASSWORD_FILE=/weather-ci-password --env WEATHER_DATABASE_SSL=false \
  --env WEATHER_FORECAST_ADJUSTMENT_TEMPERATURE_CANARY_KILL_SWITCH=1 \
  --env WEATHER_FORECAST_ADJUSTMENT_WIND_CANARY_KILL_SWITCH=1 "$server_image")
docker start "$server" >/dev/null
api_probe=$(cat <<'BASH'
  exec 3<>/dev/tcp/127.0.0.1/3001 || exit 1
  printf "GET /api/v1/does-not-exist HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n" >&3
  # wait for eof without requiring another client in the image
  read_status=0
  IFS= read -r -d '' -t 3 reply <&3 || read_status=$?
  [[ "$read_status" == 1 && "$reply" == $'HTTP/1.1 404 Not Found\r\n'*$'\r\n\r\n''{"error":{"code":"not_found","message":"Endpoint not found"}}' ]]
BASH
)
wait_for_probe "$server" /bin/bash -c "$api_probe"
# run the shipped commands as the image's normal uid without introducing a database image
expect_startup_failure "$server" 'worker supports only the optional --once flag' \
  /opt/weather/bin/weather-worker --watch
expect_startup_failure "$server" 'weather-migrate: migration command failed:*ConnectionRefused*' \
  env WEATHER_DATABASE_USER=weather_owner /opt/weather/bin/weather-migrate
expect_startup_failure "$server" 'Readiness: postgres_version_read_failed' \
  env WEATHER_DATABASE_USER=weather_ingest WEATHER_SITE_CONFIG_PATH=/opt/weather/config/sites/ballydidean.json \
  /opt/weather/bin/weather-worker-health
stop_cleanly "$server"

# exercise the default web command and its packaged loopback health client
web=$(docker create "${common[@]}" \
  --tmpfs /weather-ci-state:rw,size=16m,mode=0700,uid=10002,gid=10002 \
  --env PORT=3000 --env WEATHER_RELEASE=development \
  --env WEATHER_ADJUSTMENT_EVIDENCE_ROOT=/weather-ci-state \
  --env WEATHER_ADMIN_AUTH_PATH=/weather-ci-state/admin-auth.json \
  --env WEATHER_PROPERTY_SENSOR_LAYOUT_PATH=/weather-ci-state/layout.json \
  --env WEATHER_XWEATHER_USAGE_PATH=/weather-ci-state/usage.json "$web_image")
docker start "$web" >/dev/null
wait_for_probe "$web" /opt/weather/bin/weather-web-health web
stop_cleanly "$web"
printf 'native server and web images started and drained; migration and worker commands ran\n'
