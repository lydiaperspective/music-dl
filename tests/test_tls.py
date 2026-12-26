from pathlib import Path
import subprocess
import tempfile
import unittest

from fastapi import HTTPException

from app import spotify_auth, tls


class TlsTests(unittest.TestCase):
    def test_lan_certificate_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            cert, key = tls.prepare(folder, "music.home.arpa,192.168.1.5")
            original = cert.read_bytes()
            self.assertFalse((folder / "ca.key").exists())
            self.assertEqual(key.stat().st_mode & 0o077, 0)
            for option, name in [("-verify_hostname", "music.home.arpa"),
                                 ("-verify_ip", "192.168.1.5"), ("-verify_ip", "127.0.0.1")]:
                subprocess.run(["openssl", "verify", "-CAfile", folder / "ca.crt",
                                option, name, cert], check=True)
            tls.prepare(folder, "music.home.arpa,192.168.1.5")
            self.assertEqual(cert.read_bytes(), original)

    def test_hosts_only(self):
        for hosts in ["https://myhost", "host:8080", "host\nCA:TRUE"]:
            with self.assertRaises(ValueError):
                tls.alt_names(hosts)

    def test_reject_http_redirect(self):
        with self.assertRaises(HTTPException):
            spotify_auth.login(spotify_auth.Login(client_id="a"*32,
                               redirect="http://127.0.0.1:8080/api/spotify/callback"))
