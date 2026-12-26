#!/usr/bin/env bash
# One-shot setup for music-dl (rootless podman):
#   - installs the browser launcher (systemd user socket)
#   - rebuilds the downloader image from scratch and (re)starts it
#   - makes sure the browser sidecar exists (it starts on demand from the UI)
#
# Usage: ./setup.sh [--browser] [--quick] [--no-launcher]
#   --browser      also start the browser sidecar right now
#   --quick        reuse the build cache instead of building from scratch
#   --no-launcher  skip installing the launcher (the Open browser button then won't auto-start the sidecar)
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

START_BROWSER=0; CACHE="--no-cache"; LAUNCHER=1
for a in "$@"; do
  case "$a" in
    --browser) START_BROWSER=1 ;;
    --quick) CACHE="" ;;
    --no-launcher) LAUNCHER=0 ;;
    -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $a (try --help)"; exit 1 ;;
  esac
done

say() { printf '\n==> %s\n' "$*"; }

command -v podman >/dev/null || { echo "podman not found"; exit 1; }
podman compose version >/dev/null 2>&1 || { echo "no compose provider found - install one: sudo dnf install podman-compose"; exit 1; }

say "Preparing folders and permissions"
mkdir -p music config browser
chmod +x setup.sh install-launcher.sh browser-autostop.sh launcher/launch.sh
touch .env
sed -i '/^HOST_UID=/d;/^HOST_GID=/d' .env
printf 'HOST_UID=%s\nHOST_GID=%s\n' "$(id -u)" "$(id -g)" >> .env

if grep -q 'PASSWORD: change-me' compose.yaml; then
  echo "WARNING: the browser sidecar still uses PASSWORD: change-me in compose.yaml - change it before signing in to Google there."
fi

if (( LAUNCHER )); then
  say "Installing the browser launcher"
  if command -v systemctl >/dev/null; then ./install-launcher.sh; else echo "systemctl not found, skipping launcher"; fi
fi

say "Building the downloader image ${CACHE:+(no cache)}"
podman compose build $CACHE music-dl

say "Starting the downloader"
podman compose up -d --force-recreate music-dl

say "Setting up the browser sidecar"
if [ "$(podman inspect -f '{{.State.Running}}' music-dl-browser 2>/dev/null || true)" = "true" ]; then
  echo "Sidecar is running right now; leaving it alone."
else
  podman rm -f music-dl-browser >/dev/null 2>&1 || true   # recreate so compose.yaml changes apply; the profile in ./browser is kept
  if (( START_BROWSER )); then
    podman compose --profile browser up -d browser
  else
    podman compose --profile browser up --no-start browser \
      || { podman compose --profile browser up -d browser && podman stop music-dl-browser >/dev/null; }
    echo "Sidecar created (stopped). The Open browser button starts it when needed."
  fi
fi

say "Waiting for the downloader"
hosts=$(podman inspect -f '{{range .Config.Env}}{{println .}}{{end}}' music-dl | sed -n 's/^TLS_HOSTS=//p')
host=${hosts%%[ ,]*}
host=${host:-127.0.0.1}
if [[ "$host" == *:* ]]; then host="[$host]"; fi
url="https://$host:8080"
ok=0
for _ in $(seq 1 40); do
  trust=()
  if [[ -f config/tls/ca.crt ]]; then trust=(--cacert config/tls/ca.crt); fi
  if curl --noproxy '*' --connect-to "$host:8080:127.0.0.1:8080" "${trust[@]}" -fsS "$url/api/config" >/dev/null 2>&1; then ok=1; break; fi
  sleep 1
done
if (( ok )); then
  echo "Up!  $url"
  if [[ -f config/tls/ca.crt ]]; then echo "Trust config/tls/ca.crt on your clients. See HTTPS.md."; fi
  (( START_BROWSER )) && echo "Browser: http://localhost:3000"
else
  echo "The downloader didn't answer on port 8080. Last log lines:"
  podman logs --tail 30 music-dl || true
  exit 1
fi
