#!/usr/bin/env bash
set -euo pipefail

# select the release generation without falling back after a native refusal
operation=${1:-}
shift
case "${WEATHER_RUNTIME_GENERATION:-node-v1}" in
  rust-v1)
    case "$operation" in
      evaluate) verb=evaluate-local ;;
      evaluate-retained) verb=evaluate-retained ;;
      bundle) verb=stage-retained-bundle ;;
      performance) verb=performance ;;
      evidence)
        # preserve the original two evidence subcommands and their operands
        case "${1:-}" in
          verify) verb=verify-retained ;;
          promote) verb=promote-retained ;;
          *) printf '%s\n' 'forecast-adjustment evidence command must be promote or verify' >&2; exit 1 ;;
        esac
        shift
        ;;
      *) exit 1 ;;
    esac
    # support an explicitly selected immutable operator package or local executable
    if [[ -n ${WEATHER_EVIDENCE_OPERATOR_BIN:-} ]]; then
      [[ $WEATHER_EVIDENCE_OPERATOR_BIN == /* ]] || { printf '%s\n' 'weather evidence operator path must be absolute' >&2; exit 1; }
      exec "$WEATHER_EVIDENCE_OPERATOR_BIN" "$verb" "$@"
    fi
    exec /opt/weather/bin/weather-evidence "$verb" "$@"
    ;;
  node-v1)
    # retain the predecessor exactly for rollback and the unset legacy environment
    npm run build --workspace @weather/worker
    case "$operation" in
      evaluate) exec node apps/worker/dist/forecast-adjustment-evaluate-cli.js "$@" ;;
      evaluate-retained) exec node apps/worker/dist/forecast-adjustment-evaluate-retained-cli.js "$@" ;;
      evidence) exec node apps/worker/dist/forecast-adjustment-evidence-cli.js "$@" ;;
      bundle) exec node apps/worker/dist/forecast-adjustment-bundle-cli.js "$@" ;;
      performance) exec node apps/worker/dist/forecast-adjustment-performance-cli.js "$@" ;;
      *) exit 1 ;;
    esac
    ;;
  *) printf '%s\n' 'unsupported weather runtime generation' >&2; exit 1 ;;
esac
