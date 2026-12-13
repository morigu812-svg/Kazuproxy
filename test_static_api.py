import http.client
import http.server
import json
import threading
import unittest
from unittest.mock import Mock, patch
import app
import static_api

class StaticTests(unittest.TestCase):
    def setUp(self):
        app.SESSION.clear()
        app.AUTH_FAILURES.clear()
        self.pool = Mock()
        self.pool.sessions = {}
        self.pool.acquire.return_value.perform.return_value = {"title": "example"}
        self.patches = [
            patch.object(static_api, "STATIC_ORIGIN", "https://kazuproxy.onrender.com"),
            patch.object(static_api, "PASSWORD", "test-password-123456"),
            patch.object(static_api, "pool", self.pool),
            patch.object(app, "MAX_SESSIONS", 5),
            patch.object(app, "HOSTS", frozenset({"example.org"})),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.server = http.server.HTTPServer(("127.0.0.1", 0), static_api.StaticHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        app.SESSION.clear()
        app.AUTH_FAILURES.clear()

    def request(self, path, data=None, token=None, origin="https://kazuproxy.onrender.com", method="POST", extra=None):
        headers = {"Origin": origin, "Content-Type": "application/json", "X-Browser-Request": "1"}
        if token:
            headers["Authorization"] = "Bearer " + token
        if extra:
            headers.update(extra)
        with_connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            with_connection.request(method, path, json.dumps(data or {}), headers)
            r = with_connection.getresponse()
            body = r.read()
            return r.status, r.getheader("Access-Control-Allow-Origin"), json.loads(body) if body else {}
        finally:
            with_connection.close()

    def login(self):
        status, origin, data = self.request("/api/login", {"password": "test-password-123456"})
        self.assertEqual(status, 200)
        self.assertEqual(origin, "https://kazuproxy.onrender.com")
        return data["session"]

    def test_origin_and_preflight(self):
        self.assertEqual(self.request("/api/login", origin="https://wrong.test")[:2], (403, None))
        status, origin, _ = self.request("/api/action", method="OPTIONS", extra={
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-browser-request"})
        self.assertEqual((status, origin), (204, "https://kazuproxy.onrender.com"))

    def test_five_sessions_and_logout(self):
        tokens = [self.login() for _ in range(5)]
        self.assertEqual(len(set(tokens)), 5)
        self.assertEqual(self.request("/api/login", {"password": "test-password-123456"})[0], 429)
        self.assertEqual(self.request("/api/logout", token=tokens[0])[0], 200)
        self.assertEqual(self.request("/api/session", token=tokens[0])[0], 401)
        self.assertEqual(self.request("/api/session", token=tokens[1])[0], 200)
        self.login()

    def test_auth_and_approved_host(self):
        self.assertEqual(self.request("/api/action", {"action": "navigate", "url": "https://example.org"})[0], 401)
        token = self.login()
        self.assertEqual(self.request("/api/action", {"action": "navigate", "url": "https://not-approved.test"}, token)[0], 400)
        self.pool.acquire.assert_not_called()
        self.assertEqual(self.request("/api/action", {"action": "navigate", "url": "https://example.org", "session": "fake"}, token)[0], 200)
        self.pool.acquire.assert_called_once_with(token)

class OriginTests(unittest.TestCase):
    def test_origin(self):
        self.assertEqual(static_api.https_origin("https://example.org:443"), "https://example.org")
        for bad in ("http://example.org", "https://example.org/x", "https://user@example.org", "https://example.org?x", "https://example.org:0"):
            with self.assertRaises(ValueError):
                static_api.https_origin(bad)

if __name__ == "__main__":
    unittest.main()
