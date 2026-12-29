#!/usr/bin/env bash
# Administrator-run proof that the lingering timer fires with no login session.
set -euo pipefail

ACCOUNT="${1:-cfi-aqm}"
TARGET_HOME="$(getent passwd "$ACCOUNT" | cut -d: -f6)"
ACCOUNT_UID="$(id -u "$ACCOUNT")"
RUNTIME="/run/user/$ACCOUNT_UID"
DBUS="unix:path=$RUNTIME/bus"
PROJECT="$TARGET_HOME/.local/lib/cfi-aqm/gfo-analytics/cfi-air-quality-monitor"
DATA="$TARGET_HOME/.local/share/cfi-aqm"

as_account() {
  sudo -u "$ACCOUNT" env HOME="$TARGET_HOME" XDG_RUNTIME_DIR="$RUNTIME" DBUS_SESSION_BUS_ADDRESS="$DBUS" "$@"
}

check_no_login_session() {
  while read -r session_id uid name rest; do
    [[ "$name" == "$ACCOUNT" ]] || continue
    class="$(loginctl show-session "$session_id" -p Class --value)"
    if [[ "$class" != "manager" ]]; then
      echo "FAIL: service account has a non-manager login session ($class)" >&2
      return 1
    fi
  done < <(loginctl list-sessions --no-legend)
}

linger="$(loginctl show-user "$ACCOUNT" -p Linger --value)"
[[ "$linger" == "yes" ]] || { echo "FAIL: Linger is not enabled" >&2; exit 1; }
before="$(as_account systemctl --user show cfi-aqm-collect.timer -p LastTriggerUSec --value)"
[[ "$(as_account systemctl --user is-active cfi-aqm-collect.timer)" == "active" ]] || { echo "FAIL: collector timer is not active" >&2; exit 1; }
check_no_login_session
start_epoch="$(date -u +%s)"
start_utc="$(date -u +%FT%TZ)"
sleep 330
check_no_login_session
end_utc="$(date -u +%FT%TZ)"
after="$(as_account systemctl --user show cfi-aqm-collect.timer -p LastTriggerUSec --value)"
[[ -n "$after" && "$after" != "$before" ]] || { echo "FAIL: timer did not trigger during the observation interval" >&2; exit 1; }
status_file="$(mktemp)"
trap 'rm -f "$status_file"' EXIT
as_account "$TARGET_HOME/.local/lib/cfi-aqm/.venv/bin/python" "$PROJECT/src/cfi_aqm.py" --data "$DATA" status > "$status_file"
python3 - "$start_epoch" "$start_utc" "$end_utc" "$status_file" <<'PY'
import datetime as dt, json, sys
start=int(sys.argv[1]); data=json.load(open(sys.argv[4],encoding="utf-8"))
latest=dt.datetime.fromisoformat(data["latest_success_utc"]).timestamp()
if latest<=start:
    raise SystemExit("FAIL: no successful acquisition occurred after the sessionless interval began")
print(json.dumps({"result":"PASS","sessionless_interval_start_utc":sys.argv[2],"sessionless_interval_end_utc":sys.argv[3],"latest_success_utc":data["latest_success_utc"],"warnings":data["warnings"]},indent=2))
PY
check_no_login_session
echo "PASS: timer advanced and a successful acquisition completed with no interactive service-account login session."
