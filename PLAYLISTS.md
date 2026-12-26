# Playlists

Use the [Linux release](https://github.com/lydiaperspective/music-dl/releases/latest)
or check out the same version tag and run `podman compose up -d --build`.
Keep the config folder persistent. Use one app process per config folder.
The app has no user authentication. Keep it on a trusted private network and
protect the config folder, which contains credentials and private playlist data.

**Playlists** shows your lists as cards, like the library. Choose **New playlist**,
enter a title and description, optionally choose a photo and click **Save**.
Open a playlist and choose **Settings** to change these later. Search your local library by track
or artist. Use the arrows to move tracks. Duplicate creates an independent
local copy. Deleting a list or removing a song never deletes music files.

**Shuffle** starts a randomized queue. The player’s repeat button cycles
through off, repeat all and repeat one. Recommendations show other local
tracks by the same artists. No listening history or YouTube cookies are used.

## Export

Open a playlist and choose **Export** to copy its downloaded songs, numbered in
playlist order, with an `.m3u8` file into `Playlists/<name>` in your music folder
(on a server, that is the server’s music folder). Missing songs are left out.
Exporting again replaces that folder’s contents, so don’t keep other files there.
These are real copies and don’t appear in the app’s library.

## Optional Spotify connection

1. Open **Playlists**, choose **New playlist**, or open a playlist and choose
   **Settings**. Paste a Spotify playlist link and turn on **Sync this playlist**.
   This replaces playlist membership and order. Duplicate first to keep a copy.
2. On first use, create a Web API app in the [Spotify developer dashboard](https://developer.spotify.com/dashboard).
   Register the exact HTTPS redirect URI displayed in Music DL. See
   [HTTPS setup](HTTPS.md) for certificate trust and LAN configuration.
3. Enter the client ID, choose **Connect Spotify**, and approve playlist
   read access in your browser. Leave the playlist open until sign-in completes.
   Music DL saves a private refresh credential in the config folder and starts
   syncing. No client secret or terminal command is needed. Use **Reconnect
   Spotify** if the account authorization expires. Development mode can require
   Premium and restrict access to your own or collaborative playlists.
4. Each list defaults to five hours. Change **Check every** and press Enter
   or click **Save**. You can save the URL and schedule with sync off. Use decimal hours from
   0.25 to 8760. Turn off **Sync this playlist** to keep a local editable copy.

Checks only run while Music DL is open or the container is running.
Overdue checks resume at startup. The app checks snapshot IDs before fetching
pages, respects rate-limit cooldowns and preserves the prior list on errors.
After saving a Spotify URL, open the playlist and use **Sync now** to check that
playlist immediately. A manual check works with automatic sync off and
leaves it off. Confirm before replacing manually arranged tracks. When
automatic sync is enabled, the next check is scheduled from this one.
**Show missing** filters the list to entries without matching local files.

Refresh in the UI reloads local data without requesting a Spotify check.

Spotify is the source for track membership and order. The playlist title,
description and cover are yours to edit locally. The app matches titles and
primary artists against local library tags, ignoring case. Different versions
can match, and inconsistent tags can cause misses. Missing songs are labeled
and skipped during playback. No audio is retrieved from Spotify.
Podcasts and unavailable entries are skipped.

## Downloading missing songs

After each successful Spotify check, including **Sync now**, missing songs are
queued as one **Playlist sync** job. Each is found on YouTube Music and saved
on its own to `Artist/Album/NN - Title`, the same place a full album request
uses. Full albums are preferred over singles. Songs already in the library are
reused. Requesting the album later only downloads the remaining tracks, and
moves in a copy saved as a single or playlist import. Songs that fail, or that
you cancel, are tried again at the next check.

## Settings → Connected accounts

You can connect both services before creating playlists. Each Music DL
installation saves authorizations in its own persistent config folder.
A shared Podman server has one set of accounts for all users. Keep it on a
trusted network and protect access with HTTPS and authentication. The local
AppImage uses your default browser for consent. Don't enter account passwords
in Music DL.

- **Sign in with Spotify** uses the Spotify client ID and redirect URI
  described above. Existing connections work without signing in again.
- **Sign in with YouTube** uses Google's read-only YouTube Data API to
  display your connected channel. In Google Cloud, enable YouTube Data
  API v3, configure OAuth consent and create a Web application client
  for the AppImage or Podman. In both cases
  register the exact callback displayed in Settings. Download the OAuth
  client JSON, select it in Settings and continue to Google. The app sends
  the client ID and secret to your Music DL backend, which saves them with
  the refresh token. Only do this on a server you trust. A Google app in
  external testing mode may require adding your account as a test user and
  reauthorizing after seven days.

Music DL requests fresh access tokens as needed. A revoked or expired grant
requires reconnecting. Use provider account permissions to revoke access.
Google OAuth does not provide YouTube browser cookies or authenticate the
downloader. Cookie management remains separate.

## Queue one local track

In **Playlists**, click **Show missing** and choose **Queue file** on a
track. Pick an MP3, M4A, FLAC, Ogg Vorbis or Opus file up to 512 MB. In
Podman the browser uploads the file to the server. Each track has its own
entry in Queue and can be cancelled independently. Track imports run
separately from whole albums. Keep the app running until imports finish.

Music DL copies the file to the artist’s **Playlist imports** folder, sets
the copy’s artist and title from the playlist, and leaves the original
untouched. A matching import with the same artist and title is reused.
The track becomes playable without changing Spotify’s track order.
