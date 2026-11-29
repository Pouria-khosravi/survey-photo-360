"""The demo project: the synthetic office survey (rendered, no real building)."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from PIL import Image

from .photos import save_photo

SEED = Path(__file__).resolve().parents[1] / "seed"
# plan pixels per metre and the pixel of world (0, 0) in the generated plans
PX_PER_M = 40.0
ORIGIN = (40.0, 520.0)


def to_plan(x: float, y: float) -> tuple[float, float]:
    return ORIGIN[0] + x * PX_PER_M, ORIGIN[1] - y * PX_PER_M


def seed_demo(app) -> int | None:
    s = app.store
    if s.one("SELECT 1 FROM projects LIMIT 1"):
        return None
    scene = json.loads((SEED / "scene.json").read_text())
    pid = s.run("INSERT INTO projects (name, description, created) VALUES (?, ?, ?)",
                "Demo office survey", "Synthetic two-storey office rendered for this demo.", time.time())
    bid = s.run("INSERT INTO buildings (project_id, name, position) VALUES (?, ?, 0)", pid, "Main building")
    plans = app.data / "plans"
    plans.mkdir(parents=True, exist_ok=True)
    level_ids, room_ids = {}, {}
    for lvl, name in ((0, "Ground floor"), (1, "First floor")):
        src = SEED / "plans" / f"level-{lvl}.png"
        fname = f"{pid}-level-{lvl}.png"
        shutil.copy(src, plans / fname)
        w, h = Image.open(src).size
        lid = s.run("INSERT INTO levels (building_id, name, position, plan_file, plan_width, plan_height) "
                    "VALUES (?, ?, ?, ?, ?, ?)", bid, name, lvl, fname, w, h)
        level_ids[lvl] = lid
        # rooms in walking order: south side west to east, then north side
        rooms = [r for r in scene["rooms"] if r["level"] == lvl]
        rooms.sort(key=lambda r: (min(p[1] for p in r["poly"]), min(p[0] for p in r["poly"])))
        for n, r in enumerate(rooms, start=1):
            cx = sum(p[0] for p in r["poly"]) / len(r["poly"])
            cy = sum(p[1] for p in r["poly"]) / len(r["poly"])
            px, py = to_plan(cx, cy)
            room_ids[(lvl, r["name"])] = s.run("INSERT INTO rooms (level_id, number, name, x, y) VALUES (?, ?, ?, ?, ?)",
                                               lid, n, r["name"], px, py)
    for st in scene["stations"]:
        name = f"{st['id']:05d}-pano.jpg"
        px, py = to_plan(st["x"], st["y"])
        photo_id = s.run(
            "INSERT INTO photos (project_id, level_id, room_id, name, x, y, heading, taken, uploaded) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            pid, level_ids[st["level"]], room_ids.get((st["level"], st["room"])), name, px, py,
            90.0,  # the renderer's image centre looks east (+X), i.e. 90 degrees from plan north
            "2026-03-12", time.time())
        w, h = save_photo((SEED / "photos" / name).read_bytes(), app.photo_path(pid, photo_id),
                          app.photo_path(pid, photo_id, thumb=True))
        s.run("UPDATE photos SET width = ?, height = ? WHERE id = ?", w, h, photo_id)
    return pid
