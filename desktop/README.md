# Music DL for Linux x86-64

Download the AppImage from [GitHub Releases](https://github.com/lydiaperspective/music-dl/releases/latest). See [playlist setup](../PLAYLISTS.md).
On a desktop with X11 or XWayland and
a default web browser, run

```sh
chmod +x MusicDL-x86_64.AppImage
./MusicDL-x86_64.AppImage
```

If FUSE is unavailable, add `--appimage-extract-and-run`.

Choose your music folder and audio settings, then click **Save and open Music DL**.
The launcher starts a loopback server and opens your default browser. Keep the
launcher running while downloading. Quit and relaunch to change settings.
Use one instance at a time. Other local users may access the unauthenticated
server on shared machines.

Settings live in `$XDG_CONFIG_HOME/music-dl/settings.json` (normally
`~/.config/music-dl/settings.json`). The eight app environment variables
supply initial values. Saved choices take precedence. The defaults follow
Compose for audio and use ~/Music for files. Changing folders does not move
old tracks, cookies or updates. Keep the config directory private because
the app loads executable yt-dlp updates from it.

The optional remote Firefox service and host launcher are separate. Configure
their profile and URLs under Advanced only if already set up. Container user
IDs, sidecar credentials and container-only cache paths are not needed.

## Build locally

From the repository root on Linux x86-64 with Bash, uv, npm, curl, tar,
xz and desktop-file-utils installed, run `bash desktop/build.sh`. The
build fetches standalone Python, the app requirements, Deno, BtbN GPL
FFmpeg and FFprobe, appimagetool and the Type 2 runtime. Some downloads
track upstream releases, so builds can differ. The workflow tests the
packaged launcher, settings and HTTP endpoints in Xvfb before upload.
