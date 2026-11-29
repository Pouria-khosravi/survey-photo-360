"""python -m unittest discover tests"""
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from survey import auth  # noqa: E402
from survey.photos import strip_jpeg_metadata  # noqa: E402
from survey.server import App, serve  # noqa: E402
from survey.store import NotFound, Store  # noqa: E402



def jpeg(w=400, h=200, exif=True) -> bytes:
    img = Image.new("RGB", (w, h), (90, 120, 160))
    buf = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "SomeCamera"      # Make
        ex[0x0131] = "owner-name"      # Software / personal string
        img.save(buf, "JPEG", exif=ex.tobytes())
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


class AuthTests(unittest.TestCase):
    def test_hash_roundtrip_and_salt(self):
        h1 = auth.hash_password("correct horse", iterations=1000)
        h2 = auth.hash_password("correct horse", iterations=1000)
        self.assertNotEqual(h1, h2)
        self.assertTrue(auth.verify_password("correct horse", h1))
        self.assertFalse(auth.verify_password("wrong horse", h1))
        self.assertFalse(auth.verify_password("x", "garbage"))

    def test_short_passwords_rejected(self):
        with self.assertRaises(ValueError):
            auth.hash_password("short")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.admin = self.s.create_user("ada", "password-1", is_admin=True)
        self.p1 = self.s.run("INSERT INTO projects (name, created) VALUES ('A', 0)")
        self.p2 = self.s.run("INSERT INTO projects (name, created) VALUES ('B', 0)")
        self.bob = self.s.create_user("bob", "password-2", project_ids=[self.p1])

    def test_session_ends_when_password_is_reset(self):
        token = self.s.login("bob", "password-2")
        self.assertIsNotNone(self.s.user_for_token(token))
        self.s.set_password(self.bob, "password-3")
        self.assertIsNone(self.s.user_for_token(token))
        self.assertIsNone(self.s.login("bob", "password-2"))
        self.assertIsNotNone(self.s.login("bob", "password-3"))

    def test_users_only_see_their_projects(self):
        bob = self.s.user_for_token(self.s.login("bob", "password-2"))
        self.assertEqual([p["name"] for p in self.s.projects_for(bob)], ["A"])
        with self.assertRaises(NotFound):
            self.s.require_project(bob, self.p2)
        admin = self.s.user_for_token(self.s.login("ada", "password-1"))
        self.assertEqual(len(self.s.projects_for(admin)), 2)

    def test_last_admin_cannot_be_deleted(self):
        with self.assertRaises(ValueError):
            self.s.delete_user(self.admin)


class PhotoTests(unittest.TestCase):
    def test_exif_is_removed_losslessly(self):
        raw = jpeg()
        self.assertIn(b"SomeCamera", raw)
        clean = strip_jpeg_metadata(raw)
        self.assertNotIn(b"SomeCamera", clean)
        self.assertNotIn(b"owner-name", clean)
        a = Image.open(io.BytesIO(raw)).tobytes()
        b = Image.open(io.BytesIO(clean)).tobytes()
        self.assertEqual(a, b)  # pixel data untouched


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.app = App(cls.tmp, ROOT / "web")
        cls.httpd = serve(cls.app, "127.0.0.1", 0)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def call(self, method, path, body=None, cookie=None, header=True, ctype="application/json"):
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if header:
            req.add_header("X-Survey", "1")
        if data is not None:
            req.add_header("Content-Type", ctype)
        if cookie:
            req.add_header("Cookie", cookie)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read(), r.headers.get("Set-Cookie")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), None

    def test_flow(self):
        status, body, _ = self.call("GET", "/api/me")
        self.assertTrue(json.loads(body)["setup_needed"])
        status, _, cookie = self.call("POST", "/api/setup", {"username": "root", "password": "password-9"})
        self.assertEqual(status, 200)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        session = cookie.split(";")[0]
        # a second setup is refused
        self.assertEqual(self.call("POST", "/api/setup", {"username": "x", "password": "password-9"})[0], 409)
        # state changes need the header even with a valid session
        self.assertEqual(self.call("POST", "/api/logout", cookie=session, header=False)[0], 403)

        pid = self.app.store.run("INSERT INTO projects (name, created) VALUES ('P', 0)")
        boundary = "XyZ"
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"p.jpg\"\r\n"
                   f"Content-Type: image/jpeg\r\n\r\n").encode() + jpeg() + f"\r\n--{boundary}--\r\n".encode()
        status, body, _ = self.call("POST", f"/api/projects/{pid}/photos", payload, cookie=session,
                                    ctype=f"multipart/form-data; boundary={boundary}")
        self.assertEqual(status, 200, body)
        photo = json.loads(body)["id"]
        stored = (self.tmp / "photos" / str(pid) / f"{photo}.jpg").read_bytes()
        self.assertNotIn(b"SomeCamera", stored)

        # a user without access gets 404, not 403: project ids cannot be probed
        self.call("POST", "/api/users", {"username": "guest", "password": "password-8"}, cookie=session)
        _, _, gcookie = self.call("POST", "/api/login", {"username": "guest", "password": "password-8"})
        guest = gcookie.split(";")[0]
        self.assertEqual(self.call("GET", f"/api/projects/{pid}", cookie=guest)[0], 404)
        self.assertEqual(self.call("GET", f"/files/photos/{photo}/full", cookie=guest)[0], 404)
        self.assertEqual(self.call("GET", f"/files/photos/{photo}/full")[0], 401)
        self.assertEqual(self.call("GET", f"/files/photos/{photo}/full", cookie=session)[0], 200)

    def test_rejects_non_360_images(self):
        s = self.app.store
        if s.setup_needed():
            s.create_user("root2", "password-9", is_admin=True)
        token = s.login("root2", "password-9") or s.login("root", "password-9")
        pid = s.run("INSERT INTO projects (name, created) VALUES ('Q', 0)")
        boundary = "B1"
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"x.jpg\"\r\n\r\n").encode() + \
            jpeg(300, 300, exif=False) + f"\r\n--{boundary}--\r\n".encode()
        status, body, _ = self.call("POST", f"/api/projects/{pid}/photos", payload, cookie=f"survey_session={token}",
                                    ctype=f"multipart/form-data; boundary={boundary}")
        self.assertEqual(status, 400)
        self.assertIn("twice as wide", json.loads(body)["error"])


if __name__ == "__main__":
    unittest.main()
