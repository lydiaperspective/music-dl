#!/usr/bin/with-contenv bash
# Runs as a supervised service inside the browser sidecar.
# Shuts the container down once the downloader has saved fresh cookies,
# or after AUTOSTOP_MINUTES of the browser being up (safety net).
START=$(date +%s)
LIMIT=$(( ${AUTOSTOP_MINUTES:-30} * 60 ))
COOKIES=${COOKIES_FILE:-/downloader-config/cookies.txt}
HALT=${HALT_CMD:-/run/s6/basedir/bin/halt}

while true; do
  sleep "${POLL_SECONDS:-5}"
  now=$(date +%s)
  if [ -f "$COOKIES" ] && [ "$(stat -c %Y "$COOKIES")" -gt "$START" ]; then
    echo "[autostop] cookies saved, stopping browser in ${GRACE_SECONDS:-10}s"
    sleep "${GRACE_SECONDS:-10}"
    exec $HALT
  fi
  if [ $(( now - START )) -ge "$LIMIT" ]; then
    echo "[autostop] ${AUTOSTOP_MINUTES:-30} minutes elapsed, stopping browser"
    exec $HALT
  fi
done
