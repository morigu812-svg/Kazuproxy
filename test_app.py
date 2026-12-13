import unittest
from unittest.mock import patch
import app

class URLTests(unittest.TestCase):
    def test_only_explicit_https_host(self):
        with patch.object(app, "HOSTS", frozenset({"example.org"})):
            self.assertTrue(app.approved_url("https://example.org/"))
            for url in ("http://example.org/", "https://example.org.evil.test/", "https://example.org@evil.test/", "https://example.org:444/", "https://127.0.0.1/", "https://169.254.169.254/", "file:///etc/passwd", "https://example.org\\@evil.test/", "https://example.org/\n"):
                self.assertFalse(app.approved_url(url), url)

class SessionTests(unittest.TestCase):
    def setUp(self):
        app.SESSION.clear()
        self.addCleanup(app.SESSION.clear)

    def test_five_sessions_and_cap(self):
        with patch.object(app, "MAX_SESSIONS", 5):
            ids = [app.new_session(None, 10) for _ in range(5)]
            self.assertEqual(len(set(ids)), 5)
            self.assertNotIn(None, ids)
            self.assertIsNone(app.new_session(None, 10))
            self.assertEqual(app.new_session(ids[0], 11), ids[0])
            app.SESSION.pop(ids[0])
            self.assertEqual(app.lookup_session(ids[1], 12), ids[1])
            self.assertIsNotNone(app.new_session(None, 12))

    def test_idle_expiry(self):
        sid = app.new_session(None, 1)
        self.assertIsNone(app.lookup_session(sid, 1 + app.IDLE_SECONDS))

    def test_pool_isolation_and_release(self):
        from unittest.mock import Mock
        a, b = Mock(), Mock()
        a.last = b.last = 10
        with patch("app.time.monotonic", return_value=10), patch.object(app, "MAX_SESSIONS", 2):
            pool = app.BrowserPool(factory=Mock(side_effect=[a, b]))
            self.assertIs(pool.acquire("one"), a)
            self.assertIs(pool.acquire("two"), b)
            self.assertIs(pool.acquire("one"), a)
            with self.assertRaises(ValueError):
                pool.acquire("three")
            pool.release("one")
            a.close.assert_called_once()
            b.close.assert_not_called()
            self.assertIs(pool.acquire("two"), b)

if __name__ == "__main__":
    unittest.main()
