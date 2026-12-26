"""Serve the Podman app over TLS, keeping certificates in persistent storage."""
import ipaddress
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory


def alt_names(hosts):
    names = []
    for host in hosts.replace(",", " ").split():
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if len(host) > 253 or not all(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", part)
                for part in host.split(".")
            ):
                raise ValueError("TLS_HOSTS requires hostnames or IPs without a scheme or port")
            names.append("DNS:" + host.lower())
        else:
            names.append("IP:" + str(address))
    if not names:
        raise ValueError("Set TLS_HOSTS to the LAN hostname or IP.")
    return ",".join(dict.fromkeys(names))


def prepare(directory, hosts):
    cert, key = directory / "server.crt", directory / "server.key"
    if cert.is_file() and key.is_file():
        return cert, key
    if cert.exists() or key.exists() or (directory / "ca.crt").exists():
        raise RuntimeError("Incomplete TLS folder. Restore the certificate and key before starting.")
    names = alt_names(hosts + ",localhost,127.0.0.1")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Only the leaf key persists. Never distribute a CA signing key.
    with TemporaryDirectory() as tmp:
        def openssl(*args):
            subprocess.run(["openssl", *args], cwd=tmp, check=True)

        openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-noenc", "-keyout", "ca.key", "-out", "ca.crt", "-days", "400",
                "-subj", "/CN=Music DL local CA",
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                "-noenc", "-keyout", "server.key", "-out", "server.csr",
                "-subj", "/CN=Music DL")
        folder = Path(tmp)
        (folder / "ext").write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
            "extendedKeyUsage=serverAuth\nsubjectAltName=" + names + "\n")
        openssl("x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-days", "365", "-extfile", "ext", "-out", "server.crt")
        for filename in ("server.key", "server.crt", "ca.crt"):
            with (directory / filename).open("xb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write((folder / filename).read_bytes())
    print(f"Created TLS certificate for {names}. Trust only {directory}/ca.crt on clients.")
    return cert, key


if __name__ == "__main__":
    import uvicorn
    previous = os.umask(0o077)
    cert, key = prepare(Path(os.environ["CONFIG_DIR"]) / "tls",
                        os.getenv("TLS_HOSTS", "localhost,127.0.0.1"))
    os.umask(previous)
    uvicorn.run("app.main:app", host="0.0.0.0", port=8080, ssl_certfile=str(cert),
                ssl_keyfile=str(key), access_log=False)
