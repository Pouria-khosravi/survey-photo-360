"""HTTP server: JSON API, protected files and the web app. Standard library only.

Every request that changes something must be a JSON (or multipart) POST/PATCH/DELETE carrying
the X-Survey header. The session cookie is SameSite=Strict and HttpOnly; the header check is a
second, independent guard against cross-site requests.
"""
from __future__ import annotations

import json
import mimetypes
import re
import time
import traceback
from email.parser import BytesParser
from email.policy import HTTP
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .auth import LoginThrottle
from .photos import save_photo
from .store import Forbidden, NotFound, Store

COOKIE = "survey_session"
MAX_UPLOAD = 80 * 1024 * 1024
ROUTES: list[tuple[str, re.Pattern, callable, bool]] = []


def route(method: str, pattern: str, public: bool = False):
    def deco(fn):
        ROUTES.append((method, re.compile(f"^{pattern}$"), fn, public))
        return fn
    return deco


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class App:
    def __init__(self, data_dir: Path, web_dir: Path, secure_cookies: bool = False):
        self.data = data_dir
        self.web = web_dir
        self.secure = secure_cookies
        data_dir.mkdir(parents=True, exist_ok=True)
        self.store = Store(data_dir / "survey.db")
        self.throttle = LoginThrottle()

    def photo_path(self, project_id: int, photo_id: int, thumb=False) -> Path:
        return self.data / "photos" / str(project_id) / (f"{photo_id}.thumb.jpg" if thumb else f"{photo_id}.jpg")


class Handler(BaseHTTPRequestHandler):
    app: App
    server_version = "survey/1.0"

    # ------------------------------------------------------------------ plumbing

    def log_message(self, fmt, *args):  # quieter than the default
        if "/api/" in self.path:
            super().log_message(fmt, *args)

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PATCH(self):
        self.dispatch("PATCH")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def dispatch(self, method: str):
        path = urlparse(self.path).path
        try:
            for m, rx, fn, public in ROUTES:
                match = rx.match(path)
                if m != method or not match:
                    continue
                if method != "GET" and self.headers.get("X-Survey") != "1":
                    raise HttpError(403, "Missing request header.")
                user = self.app.store.user_for_token(self.cookie())
                if not public and not user:
                    raise HttpError(401, "Please sign in.")
                result = fn(self, user, *match.groups())
                if result is not None:
                    self.send_json(result)
                return
            if method == "GET":
                return self.static(path)
            raise HttpError(404, "Not found.")
        except HttpError as e:
            self.send_json({"error": str(e)}, e.status)
        except NotFound:
            self.send_json({"error": "Not found."}, 404)
        except Forbidden:
            self.send_json({"error": "Administrators only."}, 403)
        except ValueError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception:
            traceback.print_exc()
            self.send_json({"error": "Something went wrong on the server."}, 500)

    def cookie(self) -> str | None:
        c = SimpleCookie(self.headers.get("Cookie", ""))
        return c[COOKIE].value if COOKIE in c else None

    def body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            raise HttpError(413, "Request too large.")
        try:
            return json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            raise HttpError(400, "Invalid JSON.")

    def body_multipart(self) -> dict[str, bytes | str]:
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise HttpError(413, "Files up to 80 MB.")
        raw = self.rfile.read(n)
        msg = BytesParser(policy=HTTP).parsebytes(
            b"Content-Type: " + self.headers.get("Content-Type", "").encode() + b"\r\n\r\n" + raw)
        if not msg.is_multipart():
            raise HttpError(400, "Expected a multipart form.")
        out: dict[str, bytes | str] = {}
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if part.get_filename() is not None:
                out[name] = part.get_payload(decode=True)
                out[name + ".filename"] = part.get_filename()
            else:
                out[name] = part.get_content().strip()
        return out

    def send_json(self, obj, status: int = 200, cookie: str | None = None):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path: Path, cache: str = "private, max-age=3600"):
        if not path.is_file():
            raise HttpError(404, "Not found.")
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def static(self, path: str):
        rel = path.lstrip("/") or "index.html"
        target = (self.app.web / rel).resolve()
        if not str(target).startswith(str(self.app.web.resolve())) or not target.is_file():
            target = self.app.web / "index.html"  # client-side routes
        self.send_file(target, cache="no-cache")

    def session_cookie(self, token: str, max_age: int) -> str:
        flags = f"{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={max_age}"
        return flags + ("; Secure" if self.app.secure else "")


def need_admin(user):
    if not user or not user["is_admin"]:
        raise Forbidden()


# ---------------------------------------------------------------------- session routes

@route("GET", "/api/me", public=True)
def me(h: Handler, user):
    return {"user": dict(user) if user else None, "setup_needed": h.app.store.setup_needed()}


@route("POST", "/api/setup", public=True)
def setup(h: Handler, user):
    s = h.app.store
    if not s.setup_needed():
        raise HttpError(409, "Already set up.")
    b = h.body_json()
    uid = s.create_user(b.get("username", ""), b.get("password", ""), is_admin=True)
    token = s.login(b["username"], b["password"])
    h.send_json({"ok": True, "user_id": uid}, cookie=h.session_cookie(token, 14 * 86400))


@route("POST", "/api/login", public=True)
def login(h: Handler, user):
    b = h.body_json()
    key = f"{h.client_address[0]}:{b.get('username', '').lower()}"
    wait = h.app.throttle.wait_seconds(key)
    if wait > 0:
        raise HttpError(429, f"Too many attempts. Try again in {int(wait) + 1} s.")
    token = h.app.store.login(b.get("username", ""), b.get("password", ""))
    if not token:
        h.app.throttle.failed(key)
        raise HttpError(401, "Wrong username or password.")
    h.app.throttle.succeeded(key)
    h.send_json({"ok": True}, cookie=h.session_cookie(token, 14 * 86400))


@route("POST", "/api/logout")
def logout(h: Handler, user):
    h.app.store.logout(h.cookie())
    h.send_json({"ok": True}, cookie=h.session_cookie("", 0))


@route("POST", "/api/me/password")
def change_own_password(h: Handler, user):
    b = h.body_json()
    row = h.app.store.one("SELECT password FROM users WHERE id = ?", user["id"])
    from .auth import verify_password
    if not verify_password(b.get("current", ""), row["password"]):
        raise HttpError(400, "The current password is wrong.")
    h.app.store.set_password(user["id"], b.get("new", ""))
    token = h.app.store.login(user["username"], b["new"])
    h.send_json({"ok": True}, cookie=h.session_cookie(token, 14 * 86400))


# ---------------------------------------------------------------------- users (admin)

@route("GET", "/api/users")
def list_users(h: Handler, user):
    need_admin(user)
    s = h.app.store
    users = []
    for u in s.q("SELECT id, username, is_admin, created FROM users ORDER BY username"):
        pids = [r["project_id"] for r in s.q("SELECT project_id FROM project_access WHERE user_id = ?", u["id"])]
        users.append(dict(u) | {"project_ids": pids})
    return {"users": users, "projects": [{"id": p["id"], "name": p["name"]} for p in s.q("SELECT id, name FROM projects")]}


@route("POST", "/api/users")
def create_user(h: Handler, user):
    need_admin(user)
    b = h.body_json()
    uid = h.app.store.create_user(b.get("username", ""), b.get("password", ""), bool(b.get("is_admin")), b.get("project_ids", []))
    return {"id": uid}


@route("PATCH", r"/api/users/(\d+)")
def update_user(h: Handler, user, uid):
    need_admin(user)
    b = h.body_json()
    if "project_ids" in b:
        h.app.store.set_access(int(uid), b["project_ids"])
    if b.get("password"):
        h.app.store.set_password(int(uid), b["password"])
    return {"ok": True}


@route("DELETE", r"/api/users/(\d+)")
def delete_user(h: Handler, user, uid):
    need_admin(user)
    if int(uid) == user["id"]:
        raise HttpError(400, "You cannot delete yourself.")
    h.app.store.delete_user(int(uid))
    return {"ok": True}


# ---------------------------------------------------------------------- projects and photos

@route("GET", "/api/projects")
def projects(h: Handler, user):
    return {"projects": h.app.store.projects_for(user)}


@route("GET", r"/api/projects/(\d+)")
def project(h: Handler, user, pid):
    h.app.store.require_project(user, int(pid))
    return h.app.store.project_tree(int(pid))


@route("POST", r"/api/projects/(\d+)/photos")
def upload_photo(h: Handler, user, pid):
    need_admin(user)
    pid = int(pid)
    h.app.store.require_project(user, pid)
    form = h.body_multipart()
    data = form.get("file")
    if not isinstance(data, bytes):
        raise HttpError(400, "No file.")
    level_id = int(form["level_id"]) if form.get("level_id") else None
    if level_id and h.app.store.project_of_level(level_id) != pid:
        raise NotFound()
    s = h.app.store
    photo_id = s.run(
        "INSERT INTO photos (project_id, level_id, room_id, name, x, y, heading, uploaded, uploaded_by) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        pid, level_id, int(form["room_id"]) if form.get("room_id") else None,
        str(form.get("file.filename") or "photo.jpg")[:120],
        float(form["x"]) if form.get("x") else None, float(form["y"]) if form.get("y") else None,
        float(form.get("heading") or 0), time.time(), user["id"])
    try:
        w, hgt = save_photo(data, h.app.photo_path(pid, photo_id), h.app.photo_path(pid, photo_id, thumb=True))
    except Exception:
        s.run("DELETE FROM photos WHERE id = ?", photo_id)
        raise
    s.run("UPDATE photos SET width = ?, height = ? WHERE id = ?", w, hgt, photo_id)
    return {"id": photo_id}


@route("PATCH", r"/api/photos/(\d+)")
def update_photo(h: Handler, user, photo_id):
    need_admin(user)
    s = h.app.store
    pid = s.project_of_photo(int(photo_id))
    s.require_project(user, pid)
    b = h.body_json()
    for field, cast in (("x", float), ("y", float), ("heading", float), ("room_id", int), ("level_id", int)):
        if field in b:
            value = None if b[field] is None else cast(b[field])
            if field == "level_id" and value is not None and s.project_of_level(value) != pid:
                raise NotFound()
            s.run(f"UPDATE photos SET {field} = ? WHERE id = ?", value, int(photo_id))
    return {"ok": True}


@route("DELETE", r"/api/photos/(\d+)")
def delete_photo(h: Handler, user, photo_id):
    need_admin(user)
    s = h.app.store
    pid = s.project_of_photo(int(photo_id))
    s.run("DELETE FROM photos WHERE id = ?", int(photo_id))
    for thumb in (False, True):
        h.app.photo_path(pid, int(photo_id), thumb).unlink(missing_ok=True)
    return {"ok": True}


@route("GET", r"/files/photos/(\d+)/(full|thumb)")
def photo_file(h: Handler, user, photo_id, kind):
    pid = h.app.store.project_of_photo(int(photo_id))
    h.app.store.require_project(user, pid)
    h.send_file(h.app.photo_path(pid, int(photo_id), thumb=kind == "thumb"))


@route("GET", r"/files/plans/(\d+)")
def plan_file(h: Handler, user, level_id):
    pid = h.app.store.project_of_level(int(level_id))
    h.app.store.require_project(user, pid)
    row = h.app.store.one("SELECT plan_file FROM levels WHERE id = ?", int(level_id))
    if not row or not row["plan_file"]:
        raise NotFound()
    h.send_file(h.app.data / "plans" / row["plan_file"])


def serve(app: App, host: str, port: int):
    Handler.app = app
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd
