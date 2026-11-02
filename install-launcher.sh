#!/bin/bash
# One-time setup: lets the downloader's "Open browser" button start the browser sidecar.
# Installs a systemd *user* socket on port 8099 that can do exactly one thing:
# run `podman start music-dl-browser`.
set -e
cd "$(dirname "$0")"
mkdir -p ~/.local/bin ~/.config/systemd/user
install -m755 launcher/launch.sh ~/.local/bin/music-dl-browser-launch
cp launcher/music-dl-browser.socket ~/.config/systemd/user/
sed "s|@LAUNCH@|$HOME/.local/bin/music-dl-browser-launch|" launcher/music-dl-browser@.service \
  > ~/.config/systemd/user/music-dl-browser@.service
systemctl --user daemon-reload
systemctl --user enable --now music-dl-browser.socket
echo "Done. Listening on port 8099. Make sure the sidecar container exists:"
echo "  podman compose --profile browser up -d"
