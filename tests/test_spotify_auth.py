from io import BytesIO
import unittest
from urllib.error import HTTPError

from app.spotify_auth import google_error_detail


class GoogleErrorTests(unittest.TestCase):
    def test_api_error_reason_and_message(self):
        error = HTTPError(
            "https://www.googleapis.com/youtube/v3/channels",
            403,
            "Forbidden",
            {},
            BytesIO(b'{"error":{"message":"Enable the YouTube API","errors":[{"reason":"accessNotConfigured"}]}}'),
        )
        self.assertEqual(
            google_error_detail(error),
            "accessNotConfigured: Enable the YouTube API",
        )

    def test_oauth_error_description(self):
        error = HTTPError(
            "https://oauth2.googleapis.com/token",
            400,
            "Bad Request",
            {},
            BytesIO(b'{"error":"invalid_grant","error_description":"Token expired or revoked"}'),
        )
        self.assertEqual(
            google_error_detail(error),
            "invalid_grant: Token expired or revoked",
        )

    def test_unexpected_error_body_falls_back_to_status(self):
        error = HTTPError(
            "https://www.googleapis.com/youtube/v3/channels",
            503,
            "Unavailable",
            {},
            BytesIO(b"not json"),
        )
        self.assertEqual(google_error_detail(error), "Google returned HTTP 503.")


if __name__ == "__main__":
    unittest.main()
