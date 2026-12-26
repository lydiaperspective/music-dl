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

1. Open **Playlists**, choose **New** or an existing playlist and expand
   **Playlist settings**. Paste a Spotify playlist link and turn on **Sync this playlist**.
   This replaces playlist membership and order. Duplicate first to keep a copy.
2. On first use, create a Web API app in the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
   Register the exact redirect URI displayed in Music DL. The AppImage uses
   a loopback URI without a registered port so Spotify can return to its
   temporary local port. For a container, open the app on the host at
   http://127.0.0.1:8080 or through an HTTPS reverse proxy. Plain HTTP LAN
   addresses are unsupported by Spotify. Add both URIs if using both versions.
3. Enter the client ID, choose **Connect Spotify**, and approve playlist
   read access in your browser. Leave the playlist open until sign-in completes.
   Music DL saves a private refresh credential in the config folder and starts
   syncing. No client secret or terminal command is needed. Use **Reconnect
   Spotify** if the account authorization expires. Development mode can require
   Premium and restrict access to your own or collaborative playlists.
4. Each list defaults to five hours. Change **Check every** and press Enter
   or click **Save settings**. You can save the URL and schedule with sync off. Use decimal hours from
   0.25 to 8760. Turn off **Sync this playlist** to keep a local editable copy.

Checks only run while Music DL is open or the container is running.
Overdue checks resume at startup. The app checks snapshot IDs before fetching
pages, respects rate-limit cooldowns and preserves the prior list on errors.
Refresh in the UI reloads local data without requesting a Spotify check.

Spotify is the source for track membership and order. The playlist title,
description and cover are yours to edit locally. The app matches titles and
primary artists against local library tags, ignoring case. Different versions
can match, and inconsistent tags can cause misses. Missing songs are labeled
and skipped during playback. Add your own files under Music/Artist/Album and
refresh to match again. No audio is retrieved from Spotify. Podcasts and
unavailable entries are skipped.
