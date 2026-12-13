import unittest
from unittest.mock import patch
import app

class URLTests(unittest.TestCase):
    def test_only_explicit_https_host(self):
        with patch.object(app, "HOSTS", frozenset({"example.org"})):
            self.assertTrue(app.approved_url("https://example.org/"))
            for url in ("http://example.org/", "https://example.org.evil.test/", "https://example.org@evil.test/", "https://example.org:444/", "https://127.0.0.1/", "https://169.254.169.254/", "file:///etc/passwd", "https://example.org\\@evil.test/", "https://example.org/\n"):
                self.assertFalse(app.approved_url(url), url)

if __name__ == "__main__":
    unittest.main()
