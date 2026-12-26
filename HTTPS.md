# HTTPS setup

## Podman

Set **TLS_HOSTS** before first start. Use comma-separated DNS names or IP
addresses without a protocol or port. Put this example in the repository's
`.env` file, replacing both values with addresses for your own host.

```dotenv
TLS_HOSTS=music.home.arpa,192.168.1.50
```

Run `./setup.sh --quick` or `podman compose up -d --build music-dl`.
For a standalone image pass `-e TLS_HOSTS=music.home.arpa,192.168.1.50`,
publish `8080:8080`, and persist `/config` and `/music`. The setting
controls certificate names. It does not create DNS records or restrict access.
The default certificate covers localhost and 127.0.0.1. The container serves
only TLS on port 8080. Update existing proxies to use a verified HTTPS upstream.

After first startup, copy **only** `config/tls/ca.crt` from the host over a
trusted connection and trust it as a website authority on each client.
In Waterfox, go to Settings → Privacy & Security → Certificates →
View Certificates → Authorities → Import. Then open
`https://music.home.arpa:8080` or `https://192.168.1.50:8080`.
HTTPS encrypts the connection. The app itself has no user login, so restrict
access to trusted clients. The optional separate browser service has its own
network configuration.

### Tailscale Serve

When proxying the container through Tailscale Serve, publish the container
port on a host port bound only to loopback. For example, use
`127.0.0.1:8082:8080` in Compose and set the Serve backend to
`https://127.0.0.1:8082`. The container speaks HTTPS; an `http://` backend
will not work. No firewalld port opening is needed for Tailscale Serve.

Serve must trust the container's private CA. The Compose config directory is
mounted at `/config`; on the host the generated CA is in
`config/tls/ca.crt` (or the corresponding host path if Compose uses an
absolute volume path). Test the backend certificate with:

```sh
curl --cacert /path/to/config/tls/ca.crt \
  https://127.0.0.1:8082/api/config
```

On Arch Linux, add the CA to the system trust store so the Tailscale Serve
proxy can verify the backend:

```sh
sudo install -Dm644 /path/to/config/tls/ca.crt \
  /etc/ca-certificates/trust-source/anchors/music-dl-ca.crt
sudo trust extract-compat
```

Then verify that `curl https://127.0.0.1:8082/api/config` succeeds without
`--cacert`. If it does but Serve still cannot reach the backend, restart
`tailscaled` to reload the trust store. Keep the published host port bound to
`127.0.0.1`; the app does not provide user authentication.

## AppImage

The desktop window connects only to `https://127.0.0.1:18443`. Keep this
port free and run one instance. The AppImage pins its local certificate,
so opening the app requires no changes to system trust. For browser sign-in,
trust `~/.config/music-dl/tls/ca.crt` in your browser first (or under
`$XDG_CONFIG_HOME/music-dl/tls` if set). The AppImage requires OpenSSL 3.

## Sign-in and renewal

Register the exact HTTPS callback addresses shown under Settings → Connected
accounts. Both Google and Spotify may restrict which names can be registered.
Google web clients generally require an owned domain or localhost exception.
For LAN addresses that a provider rejects, use an HTTPS domain you control
pointing to the Podman host and include that domain in TLS_HOSTS. Changing
the registered callback does not invalidate existing refresh tokens.

Keep the TLS directory persistent and private. The generated server
certificate lasts 365 days. Its temporary CA signing key is discarded.
Before expiry or after changing hosts, stop Music DL, move its TLS directory
to a private backup, restart, remove the old CA from clients and trust the
new CA. Existing certificates are never overwritten. To use your own
certificate, supply `server.crt` (PEM chain) and `server.key` (unencrypted
PEM, readable only by the service user) in the TLS directory before startup.
Use `ca.crt` for a custom private CA. Never share the server key.
