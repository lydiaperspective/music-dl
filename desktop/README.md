# Music DL for Linux x86-64

Download the AppImage from [GitHub Releases](https://github.com/lydiaperspective/music-dl/releases/latest). See [playlist setup](../PLAYLISTS.md).
On a Linux desktop with GTK 3, NSS, OpenSSL 3, ALSA and X11 or XWayland, run

```sh
chmod +x MusicDL-x86_64.AppImage
./MusicDL-x86_64.AppImage
```

If FUSE is unavailable, add `--appimage-extract-and-run`.

Music DL opens directly in its own window. Use **Settings → Folders and audio settings**
to choose the music folder, audio preferences, update interval, private
config directory and optional local Firefox or Waterfox profile. Click
**Save and restart** when the queue is empty. The app restarts automatically.
Closing the window stops the local service and playlist checks.

The profile picker accepts the root directory from Waterfox's
`about:profiles`. Use **Cookies → Import cookies** for the selected local
profile. The desktop app does not require a remote browser or its URLs.
Spotify and YouTube sign-in use your browser. See [HTTPS setup](../HTTPS.md) and [account setup](../PLAYLISTS.md).

The embedded Electron window authenticates to a loopback server with a
temporary session key. Normal launches use Chromium's user namespace
sandbox. Your distribution must permit unprivileged user namespaces.

Settings live in `$XDG_CONFIG_HOME/music-dl/settings.json` (normally
`~/.config/music-dl/settings.json`). The six desktop environment variables
supply initial values. Saved choices take precedence. The defaults follow
Compose for audio and use ~/Music for files. Changing folders does not move
old tracks, cookies or updates. Keep the config directory private because
the app loads executable yt-dlp updates from it.

## Build locally

From the repository root on Linux x86-64 with Bash, uv, npm, curl, tar,
xz, unzip and desktop-file-utils installed, run `bash desktop/build.sh`. The
build fetches Electron, standalone Python, the app requirements, Deno, BtbN GPL
FFmpeg and FFprobe, appimagetool and the Type 2 runtime. Some downloads
track upstream releases, so builds can differ. The workflow tests the
packaged window, settings restart and HTTP access controls in Xvfb before upload.
