"""SQLite storage and the rules about who may see and change what.

Survey structure follows how a site is walked: project > building > level > room, and a photo
belongs to a level (with a position and heading on its plan) and optionally a room. Rooms are
numbered in walking order on each level, which is what the printed plans show.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from . import auth

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
  password TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS projects (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS project_access (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, project_id));
CREATE TABLE IF NOT EXISTS buildings (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS levels (
  id INTEGER PRIMARY KEY, building_id INTEGER NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
  name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
  plan_file TEXT, plan_width INTEGER, plan_height INTEGER);
CREATE TABLE IF NOT EXISTS rooms (
  id INTEGER PRIMARY KEY, level_id INTEGER NOT NULL REFERENCES levels(id) ON DELETE CASCADE,
  number INTEGER NOT NULL, name TEXT NOT NULL, x REAL, y REAL);
CREATE TABLE IF NOT EXISTS photos (
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  level_id INTEGER REFERENCES levels(id) ON DELETE SET NULL,
  room_id INTEGER REFERENCES rooms(id) ON DELETE SET NULL,
  name TEXT NOT NULL, x REAL, y REAL, heading REAL NOT NULL DEFAULT 0,
  width INTEGER, height INTEGER, taken TEXT, uploaded REAL NOT NULL, uploaded_by INTEGER REFERENCES users(id));
"""


class Forbidden(Exception):
    pass


class NotFound(Exception):
    pass


class Store:
    def __init__(self, path: Path | str):
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        self.db.execute("PRAGMA journal_mode = WAL")

    def q(self, sql: str, *args) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self.db.execute(sql, args).fetchone()

    def run(self, sql: str, *args) -> int:
        return self.db.execute(sql, args).lastrowid

    # ------------------------------------------------------------------ users and sessions

    def setup_needed(self) -> bool:
        return self.one("SELECT 1 FROM users LIMIT 1") is None

    def create_user(self, username: str, password: str, is_admin: bool = False, project_ids=()) -> int:
        username = username.strip()
        if not (2 <= len(username) <= 64):
            raise ValueError("Usernames are 2 to 64 characters.")
        if self.one("SELECT 1 FROM users WHERE username = ?", username):
            raise ValueError("That username is taken.")
        uid = self.run("INSERT INTO users (username, password, is_admin, created) VALUES (?, ?, ?, ?)",
                       username, auth.hash_password(password), int(is_admin), time.time())
        self.set_access(uid, project_ids)
        return uid

    def set_access(self, user_id: int, project_ids) -> None:
        self.run("DELETE FROM project_access WHERE user_id = ?", user_id)
        for pid in project_ids:
            self.run("INSERT OR IGNORE INTO project_access VALUES (?, ?)", user_id, int(pid))

    def set_password(self, user_id: int, password: str) -> None:
        self.run("UPDATE users SET password = ? WHERE id = ?", auth.hash_password(password), user_id)
        # every existing session of that user stops working
        self.run("DELETE FROM sessions WHERE user_id = ?", user_id)

    def delete_user(self, user_id: int) -> None:
        if self.one("SELECT is_admin FROM users WHERE id = ?", user_id)["is_admin"]:
            if self.one("SELECT COUNT(*) AS n FROM users WHERE is_admin = 1")["n"] <= 1:
                raise ValueError("The last administrator cannot be deleted.")
        self.run("DELETE FROM users WHERE id = ?", user_id)

    def login(self, username: str, password: str) -> str | None:
        row = self.one("SELECT id, password FROM users WHERE username = ?", username.strip())
        # hash anyway when the user does not exist, so timing does not reveal valid names
        stored = row["password"] if row else "pbkdf2_sha256$600000$00$00"
        ok = auth.verify_password(password, stored)
        if not (row and ok):
            return None
        token, th = auth.new_session_token()
        self.run("INSERT INTO sessions VALUES (?, ?, ?)", th, row["id"], auth.session_expiry())
        return token

    def logout(self, token: str) -> None:
        self.run("DELETE FROM sessions WHERE token_hash = ?", auth.token_hash(token))

    def user_for_token(self, token: str | None) -> sqlite3.Row | None:
        if not token:
            return None
        return self.one(
            "SELECT u.id, u.username, u.is_admin FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token_hash = ? AND s.expires > ?", auth.token_hash(token), int(time.time()))

    # ------------------------------------------------------------------ access control

    def can_see(self, user, project_id: int) -> bool:
        if user["is_admin"]:
            return self.one("SELECT 1 FROM projects WHERE id = ?", project_id) is not None
        return self.one("SELECT 1 FROM project_access WHERE user_id = ? AND project_id = ?",
                        user["id"], project_id) is not None

    def require_project(self, user, project_id: int) -> None:
        if not self.can_see(user, project_id):
            # the same answer for "missing" and "not yours": no probing for project ids
            raise NotFound()

    def project_of_photo(self, photo_id: int) -> int:
        row = self.one("SELECT project_id FROM photos WHERE id = ?", photo_id)
        if not row:
            raise NotFound()
        return row["project_id"]

    def project_of_level(self, level_id: int) -> int:
        row = self.one("SELECT b.project_id FROM levels l JOIN buildings b ON b.id = l.building_id WHERE l.id = ?", level_id)
        if not row:
            raise NotFound()
        return row["project_id"]

    # ------------------------------------------------------------------ reads

    def projects_for(self, user) -> list[dict]:
        sql = ("SELECT p.*, (SELECT COUNT(*) FROM photos WHERE project_id = p.id) AS photos, "
               "(SELECT id FROM photos WHERE project_id = p.id ORDER BY id LIMIT 1) AS cover FROM projects p")
        if user["is_admin"]:
            rows = self.q(sql + " ORDER BY p.created DESC")
        else:
            rows = self.q(sql + " JOIN project_access a ON a.project_id = p.id AND a.user_id = ? ORDER BY p.created DESC",
                          user["id"])
        return [dict(r) for r in rows]

    def project_tree(self, project_id: int) -> dict:
        p = self.one("SELECT * FROM projects WHERE id = ?", project_id)
        if not p:
            raise NotFound()
        buildings = []
        for b in self.q("SELECT * FROM buildings WHERE project_id = ? ORDER BY position, id", project_id):
            levels = []
            for lv in self.q("SELECT * FROM levels WHERE building_id = ? ORDER BY position DESC, id", b["id"]):
                rooms = [dict(r) for r in self.q("SELECT * FROM rooms WHERE level_id = ? ORDER BY number", lv["id"])]
                levels.append(dict(lv) | {"rooms": rooms, "has_plan": bool(lv["plan_file"])})
            buildings.append(dict(b) | {"levels": levels})
        photos = [dict(r) for r in self.q(
            "SELECT id, level_id, room_id, name, x, y, heading, width, height, taken FROM photos "
            "WHERE project_id = ? ORDER BY level_id, room_id, id", project_id)]
        return dict(p) | {"buildings": buildings, "photos": photos}
