# Playlists

Use the [Linux release](https://github.com/lydiaperspective/music-dl/releases/latest)
or check out the same version tag and run `podman compose up -d --build`.
Keep the config folder persistent. Use one app process per config folder.
The app has no user authentication. Keep it on a trusted private network and
protect the config folder, which contains credentials and private playlist data.

In **Playlists**, choose **New**, edit the title and description, optionally
choose a photo and click **Save details**. Search your local library by track
or artist. Use the arrows to move tracks. Duplicate creates an independent
local copy. Deleting a list or removing a song never deletes music files.

**Shuffle** starts a randomized queue. The player’s repeat button cycles
through off, repeat all and repeat one. Recommendations show other local
tracks by the same artists. No listening history or YouTube cookies are used.

## Optional Spotify connection

1. Create a Web API app in the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
   Register exactly `http://127.0.0.1:8888/callback` as a redirect URI.
   Copy the client ID. No client secret is needed. Spotify development mode
   can require Premium and restrict access to owned or collaborative lists.
2. On a machine with a browser run one of the following, replacing CLIENT_ID
   and adjusting the destination to your actual config directory.

   **AppImage**

   ```sh
   chmod +x MusicDL-x86_64.AppImage
   ./MusicDL-x86_64.AppImage --spotify-login CLIENT_ID ~/.config/music-dl
   ```

   **Podman** from the repo on the host with Python 3

   ```sh
   python3 spotify_login.py CLIENT_ID ./config
   ```

   For a headless host, authorize locally and securely transfer only
   `spotify.json` into the host config folder. Keep it private and writable
   by the service user. Reauthorize if the refresh token expires.
3. Approve read access in Spotify. Refresh Playlists, create a new list,
   expand **Spotify sync**, paste the playlist URL, check **Sync**, and
   click **Apply**. Refresh after the first check to see the results.
   Uncheck **Sync** and apply to stop and keep a local editable copy.

While running, the app checks each enabled playlist every five hours.
Overdue checks resume at startup. It checks snapshot IDs before fetching
pages, respects rate-limit cooldowns and preserves the prior list on errors.
Refresh in the UI reloads local data without requesting a Spotify check.

Spotify is the source for track membership and order. The playlist title,
description and cover are yours to edit locally. The app matches titles and
primary artists against local library tags, ignoring case. Different versions
can match, and inconsistent tags can cause misses. Missing songs are labeled
and skipped during playback. Add your own files under Music/Artist/Album and
refresh to match again. No audio is retrieved from Spotify. Podcasts and
unavailable entries are skipped.
