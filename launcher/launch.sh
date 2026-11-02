#!/bin/bash
# Started by systemd for each connection to port 8099 (socket-activated, as your user).
# Its only job: start the music-dl-browser container, then answer with a tiny HTTP reply.
while IFS= read -r line; do   # discard the request headers
  line=${line%$'\r'}
  [ -z "$line" ] && break
done

if podman start music-dl-browser >/dev/null 2>&1; then
  code="200 OK"; body="started"
else
  code="500 Internal Server Error"
  body="could not start music-dl-browser - create it once with: podman compose --profile browser up -d"
fi
printf 'HTTP/1.0 %s\r\nContent-Type: text/plain\r\nContent-Length: %d\r\nConnection: close\r\n\r\n%s' \
  "$code" "${#body}" "$body"
