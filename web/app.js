import { PanoViewer } from "./pano.js";

// ------------------------------------------------------------------ helpers

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const main = $("#main");

async function api(method, url, body) {
  const opts = { method, credentials: "same-origin", headers: { "X-Survey": "1" } };
  if (body instanceof FormData) opts.body = body;
  else if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && url !== "/api/login") {
    state.me = null;
    render();
  }
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(t._h);
  t._h = setTimeout(() => (t.className = "toast"), 2600);
}

const state = { me: null, setup: false, project: null, levelId: null, roomId: null, mode: "plan", placing: null };

// ------------------------------------------------------------------ routing

window.addEventListener("hashchange", render);

async function boot() {
  const r = await api("GET", "/api/me");
  state.me = r.user;
  state.setup = r.setup_needed;
  render();
}

function render() {
  renderTopbar();
  if (!state.me) return state.setup ? renderSetup() : renderLogin();
  const [, page, id] = location.hash.replace(/^#/, "").split("/");
  if (page === "p" && id) return renderProject(Number(id));
  if (page === "users" && state.me.is_admin) return renderUsers();
  if (page === "account") return renderAccount();
  return renderProjects();
}

function renderTopbar() {
  const bar = $("#topbar");
  if (!state.me) return (bar.innerHTML = `<div class="brand"><span class="logo"></span>Survey 360</div>`);
  bar.innerHTML = `
    <a class="brand" href="#/"><span class="logo"></span>Survey 360</a>
    <nav>
      <a href="#/">Projects</a>
      ${state.me.is_admin ? `<a href="#/users">Users</a>` : ""}
    </nav>
    <div class="who"><a href="#/account">${esc(state.me.username)}</a>${state.me.is_admin ? `<span class="badge">admin</span>` : ""}
      <button class="ghost" id="logout">Sign out</button></div>`;
  $("#logout").onclick = async () => {
    await api("POST", "/api/logout");
    state.me = null;
    location.hash = "";
    render();
  };
}

// ------------------------------------------------------------------ sign-in

function authForm(title, intro, button, onSubmit) {
  main.innerHTML = `
    <form class="auth card">
      <h1>${title}</h1><p class="muted">${intro}</p>
      <label>Username<input name="username" autocomplete="username" required></label>
      <label>Password<input name="password" type="password" autocomplete="${button === "Sign in" ? "current-password" : "new-password"}" required minlength="8"></label>
      <button class="primary">${button}</button>
      <p class="error"></p>
    </form>`;
  const form = $("form", main);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = Object.fromEntries(new FormData(form));
    try {
      await onSubmit(fd);
      await boot();
    } catch (err) {
      $(".error", form).textContent = err.message;
    }
  };
  $("input", form).focus();
}

const renderSetup = () =>
  authForm("Create the administrator", "This is the first start. Choose the administrator's name and password; there is no default account.",
    "Create and sign in", (fd) => api("POST", "/api/setup", fd));

const renderLogin = () =>
  authForm("Sign in", "Photos are visible only to the people a project is shared with.", "Sign in",
    (fd) => api("POST", "/api/login", fd));

// ------------------------------------------------------------------ projects

async function renderProjects() {
  main.innerHTML = `<div class="page"><h1>Projects</h1><div class="grid" id="projects"><p class="muted">Loading…</p></div></div>`;
  const { projects } = await api("GET", "/api/projects");
  $("#projects").innerHTML = projects.length
    ? projects.map((p) => `
        <a class="project card" href="#/p/${p.id}">
          ${p.cover ? `<img src="/files/photos/${p.cover}/thumb" alt="" loading="lazy">` : `<div class="noimg"></div>`}
          <div><b>${esc(p.name)}</b><span class="muted">${p.photos} photos</span><p class="muted">${esc(p.description)}</p></div>
        </a>`).join("")
    : `<p class="muted">No projects are shared with you yet. Ask an administrator.</p>`;
}

// ------------------------------------------------------------------ one project

async function renderProject(id) {
  if (!state.project || state.project.id !== id) {
    main.innerHTML = `<p class="muted pad">Loading…</p>`;
    state.project = await api("GET", `/api/projects/${id}`);
    const firstLevel = state.project.buildings[0]?.levels.at(-1);
    state.levelId = firstLevel?.id ?? null;
    state.roomId = null;
  }
  const p = state.project;
  const levels = p.buildings.flatMap((b) => b.levels.map((l) => ({ ...l, building: b.name })));
  const level = levels.find((l) => l.id === state.levelId) ?? levels[0];
  const photos = p.photos.filter((ph) => ph.level_id === level?.id && (!state.roomId || ph.room_id === state.roomId));
  const unplaced = p.photos.filter((ph) => ph.level_id === level?.id && ph.x == null);
  const count = (roomId) => p.photos.filter((ph) => ph.room_id === roomId).length;

  main.innerHTML = `
    <div class="project-layout">
      <aside class="side">
        <h2>${esc(p.name)}</h2>
        ${p.buildings.map((b) => `
          <div class="tree"><div class="building">${esc(b.name)}</div>
            ${b.levels.map((l) => `
              <button class="level ${l.id === level?.id ? "active" : ""}" data-level="${l.id}">${esc(l.name)}
                <span>${p.photos.filter((ph) => ph.level_id === l.id).length}</span></button>
              ${l.id === level?.id ? `<div class="rooms">${l.rooms.map((r) => `
                <button class="room ${r.id === state.roomId ? "active" : ""}" data-room="${r.id}">
                  <i>${r.number}</i>${esc(r.name)}<span>${count(r.id)}</span></button>`).join("")}</div>` : ""}`).join("")}
          </div>`).join("")}
        ${state.me.is_admin ? `<label class="upload ghost">Upload 360° photos<input type="file" accept="image/jpeg" multiple hidden></label>` : ""}
        ${unplaced.length && state.me.is_admin ? `<div class="tray"><b>Not on the plan yet</b><p class="muted">Pick one, then click the plan where it was taken.</p>
          ${unplaced.map((ph) => `<button class="${state.placing === ph.id ? "active" : ""}" data-place="${ph.id}">${esc(ph.name)}</button>`).join("")}</div>` : ""}
      </aside>
      <section class="content">
        <div class="toolbar">
          <div class="seg"><button data-mode="plan" class="${state.mode === "plan" ? "on" : ""}">Plan</button>
            <button data-mode="album" class="${state.mode === "album" ? "on" : ""}">Album</button></div>
          <span class="muted">${esc(level?.building ?? "")} › ${esc(level?.name ?? "")}${state.roomId ? " › " + esc(level.rooms.find((r) => r.id === state.roomId)?.name) : ""} · ${photos.length} photos</span>
          ${state.me.is_admin && state.mode === "plan" ? `<span class="muted hint">Drag a pin to move it, drag its arrow to turn it (Shift: 15° steps).</span>` : ""}
        </div>
        <div id="view"></div>
      </section>
    </div>`;

  main.querySelectorAll("[data-level]").forEach((b) => (b.onclick = () => ((state.levelId = Number(b.dataset.level)), (state.roomId = null), renderProject(id))));
  main.querySelectorAll("[data-room]").forEach((b) => (b.onclick = () => {
    const r = Number(b.dataset.room);
    state.roomId = state.roomId === r ? null : r;
    renderProject(id);
  }));
  main.querySelectorAll("[data-mode]").forEach((b) => (b.onclick = () => ((state.mode = b.dataset.mode), renderProject(id))));
  main.querySelectorAll("[data-place]").forEach((b) => (b.onclick = () => {
    state.placing = state.placing === Number(b.dataset.place) ? null : Number(b.dataset.place);
    state.mode = "plan";
    renderProject(id);
  }));
  const up = $(".upload input", main);
  if (up) up.onchange = () => uploadPhotos(id, level, [...up.files]);

  const view = $("#view");
  if (!level) return (view.innerHTML = `<p class="muted pad">This project has no levels yet.</p>`);
  if (state.mode === "album") return renderAlbum(view, photos, level);
  renderPlan(view, level, photos);
}

function renderAlbum(view, photos, level) {
  view.innerHTML = `<div class="album">${photos.map((ph) => {
    const room = level.rooms.find((r) => r.id === ph.room_id);
    return `<button class="thumb" data-photo="${ph.id}"><img src="/files/photos/${ph.id}/thumb" alt="" loading="lazy">
      <span>${room ? `<i>${room.number}</i>${esc(room.name)}` : "No room"}${ph.x == null ? ` · <em>not placed</em>` : ""}</span></button>`;
  }).join("") || `<p class="muted pad">No photos here.</p>`}</div>`;
  view.querySelectorAll("[data-photo]").forEach((b) => (b.onclick = () => openViewer(Number(b.dataset.photo), level)));
}

function renderPlan(view, level, photos) {
  if (!level.has_plan) return (view.innerHTML = `<p class="muted pad">No floor plan for this level.</p>`);
  const W = level.plan_width, H = level.plan_height;
  const admin = state.me.is_admin;
  view.innerHTML = `
    <div class="plan ${state.placing ? "placing" : ""}">
      <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid meet">
        <image href="/files/plans/${level.id}" width="${W}" height="${H}"/>
        ${level.rooms.map((r) => `<text class="roomlabel" x="${r.x}" y="${r.y + 44}">${r.number} · ${esc(r.name)}</text>`).join("")}
        ${photos.filter((ph) => ph.x != null).map((ph) => {
          const room = level.rooms.find((r) => r.id === ph.room_id);
          const a = ((ph.heading - 90) * Math.PI) / 180;
          return `<g class="pin" data-photo="${ph.id}" transform="translate(${ph.x} ${ph.y})">
            <path class="cone" d="M0 0 L${Math.cos(a - 0.5) * 34} ${Math.sin(a - 0.5) * 34} A34 34 0 0 1 ${Math.cos(a + 0.5) * 34} ${Math.sin(a + 0.5) * 34} Z"/>
            <line class="arrow" x1="0" y1="0" x2="${Math.cos(a) * 26}" y2="${Math.sin(a) * 26}"/>
            ${admin ? `<circle class="handle" data-turn="${ph.id}" cx="${Math.cos(a) * 26}" cy="${Math.sin(a) * 26}" r="6"/>` : ""}
            <circle class="dot" r="11"/><text class="num" dy="4">${room ? room.number : "–"}</text></g>`;
        }).join("")}
      </svg>
    </div>`;
  const svg = $("svg", view);
  const toSvg = (e) => {
    const pt = svg.createSVGPoint();
    pt.x = e.clientX;
    pt.y = e.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  };
  const photoById = (pid) => state.project.photos.find((p) => p.id === pid);

  svg.addEventListener("click", async (e) => {
    if (!state.placing) return;
    const p = toSvg(e);
    const room = nearestRoom(level, p);
    await api("PATCH", `/api/photos/${state.placing}`, { x: p.x, y: p.y, room_id: room?.id ?? null });
    Object.assign(photoById(state.placing), { x: p.x, y: p.y, room_id: room?.id ?? null });
    state.placing = null;
    renderProject(state.project.id);
  });

  view.querySelectorAll(".pin").forEach((g) => {
    const pid = Number(g.dataset.photo);
    let drag = null;
    g.addEventListener("pointerdown", (e) => {
      if (!admin) return;
      drag = { turn: !!e.target.dataset.turn, moved: false };
      g.setPointerCapture(e.pointerId);
      e.stopPropagation();
    });
    g.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const p = toSvg(e);
      const ph = photoById(pid);
      drag.moved = true;
      if (drag.turn) {
        let deg = (Math.atan2(p.y - ph.y, p.x - ph.x) * 180) / Math.PI + 90;
        if (e.shiftKey) deg = Math.round(deg / 15) * 15;
        ph.heading = (deg + 360) % 360;
      } else {
        ph.x = p.x;
        ph.y = p.y;
      }
      const a = ((ph.heading - 90) * Math.PI) / 180;
      g.setAttribute("transform", `translate(${ph.x} ${ph.y})`);
      $(".arrow", g).setAttribute("x2", Math.cos(a) * 26);
      $(".arrow", g).setAttribute("y2", Math.sin(a) * 26);
      $(".handle", g)?.setAttribute("cx", Math.cos(a) * 26);
      $(".handle", g)?.setAttribute("cy", Math.sin(a) * 26);
      $(".cone", g).setAttribute("d", `M0 0 L${Math.cos(a - 0.5) * 34} ${Math.sin(a - 0.5) * 34} A34 34 0 0 1 ${Math.cos(a + 0.5) * 34} ${Math.sin(a + 0.5) * 34} Z`);
    });
    g.addEventListener("pointerup", async () => {
      const d = drag;
      drag = null;
      if (!d || !d.moved) return openViewer(pid, level);
      const ph = photoById(pid);
      const room = d.turn ? undefined : nearestRoom(level, ph);
      await api("PATCH", `/api/photos/${pid}`, d.turn ? { heading: ph.heading } : { x: ph.x, y: ph.y, room_id: room?.id ?? ph.room_id });
      if (room) ph.room_id = room.id;
      toast(d.turn ? `Heading ${Math.round(ph.heading)}°` : "Moved");
      if (room) renderProject(state.project.id);
    });
    if (!admin) g.addEventListener("click", () => openViewer(pid, level));
  });
}

function nearestRoom(level, p) {
  let best = null, bd = Infinity;
  for (const r of level.rooms) {
    const d = Math.hypot(r.x - p.x, r.y - p.y);
    if (d < bd) ((bd = d), (best = r));
  }
  return best;
}

async function uploadPhotos(projectId, level, files) {
  let ok = 0;
  for (const f of files) {
    const fd = new FormData();
    fd.append("file", f);
    if (level) fd.append("level_id", level.id);
    try {
      await api("POST", `/api/projects/${projectId}/photos`, fd);
      ok++;
    } catch (err) {
      toast(`${f.name}: ${err.message}`, true);
    }
  }
  if (ok) toast(`${ok} photo${ok > 1 ? "s" : ""} uploaded. Place them on the plan.`);
  state.project = null;
  renderProject(projectId);
}

// ------------------------------------------------------------------ 360 viewer

function openViewer(photoId, level) {
  const list = state.project.photos.filter((p) => p.level_id === level.id && (!state.roomId || p.room_id === state.roomId));
  let i = Math.max(0, list.findIndex((p) => p.id === photoId));
  const ov = document.createElement("div");
  ov.className = "viewer";
  ov.innerHTML = `
    <canvas></canvas>
    <header><div><b class="title"></b><span class="muted sub"></span></div>
      <div><button class="ghost prev" title="Previous (←)">‹</button><button class="ghost next" title="Next (→)">›</button>
      <button class="ghost close" title="Close (Esc)">✕</button></div></header>
    ${level.has_plan ? `<div class="mini"><svg viewBox="0 0 ${level.plan_width} ${level.plan_height}"><image href="/files/plans/${level.id}" width="${level.plan_width}" height="${level.plan_height}"/>
      <path class="cone"/><circle class="me" r="10"/></svg></div>` : ""}`;
  document.body.appendChild(ov);
  const viewer = new PanoViewer($("canvas", ov), (view, hfov) => {
    const ph = list[i];
    if (!ph || ph.x == null || !$(".cone", ov)) return;
    // plan angle: heading is clockwise from plan north; yaw adds to it
    const a = ((ph.heading + (view.yaw * 180) / Math.PI - 90) * Math.PI) / 180;
    const R = 70;
    $(".me", ov).setAttribute("cx", ph.x);
    $(".me", ov).setAttribute("cy", ph.y);
    $(".cone", ov).setAttribute("d", `M${ph.x} ${ph.y} L${ph.x + Math.cos(a - hfov / 2) * R} ${ph.y + Math.sin(a - hfov / 2) * R} A${R} ${R} 0 0 1 ${ph.x + Math.cos(a + hfov / 2) * R} ${ph.y + Math.sin(a + hfov / 2) * R} Z`);
  });
  const show = () => {
    const ph = list[i];
    const room = level.rooms.find((r) => r.id === ph.room_id);
    $(".title", ov).textContent = room ? `${room.number} · ${room.name}` : ph.name;
    $(".sub", ov).textContent = ` ${level.name} · ${i + 1} / ${list.length}${ph.taken ? " · " + ph.taken : ""}`;
    viewer.load(`/files/photos/${ph.id}/full`, `/files/photos/${ph.id}/thumb`).catch((e) => toast(e.message, true));
  };
  const close = () => {
    ov.remove();
    removeEventListener("keydown", keys);
  };
  const step = (d) => ((i = (i + d + list.length) % list.length), show());
  const keys = (e) => {
    if (e.key === "Escape") close();
    if (e.key === "ArrowRight") step(1);
    if (e.key === "ArrowLeft") step(-1);
  };
  addEventListener("keydown", keys);
  $(".close", ov).onclick = close;
  $(".next", ov).onclick = () => step(1);
  $(".prev", ov).onclick = () => step(-1);
  show();
}

// ------------------------------------------------------------------ users (admin)

async function renderUsers() {
  const { users, projects } = await api("GET", "/api/users");
  const boxes = (ids = []) => projects.map((p) => `<label class="check"><input type="checkbox" value="${p.id}" ${ids.includes(p.id) ? "checked" : ""}>${esc(p.name)}</label>`).join("");
  main.innerHTML = `
    <div class="page narrow">
      <h1>Users</h1>
      <p class="muted">Administrators see every project. Everyone else sees only the projects ticked here. Resetting a password signs that person out everywhere.</p>
      <table class="card users"><thead><tr><th>User</th><th>Projects</th><th></th></tr></thead><tbody>
      ${users.map((u) => `<tr data-user="${u.id}"><td><b>${esc(u.username)}</b>${u.is_admin ? ` <span class="badge">admin</span>` : ""}</td>
        <td>${u.is_admin ? `<span class="muted">all</span>` : `<div class="checks">${boxes(u.project_ids)}</div>`}</td>
        <td class="actions"><button class="ghost reset">Reset password</button>${u.id !== state.me.id ? `<button class="ghost danger del">Delete</button>` : ""}</td></tr>`).join("")}
      </tbody></table>
      <form class="card newuser"><h2>Add a user</h2>
        <div class="row"><label>Username<input name="username" required></label><label>Password<input name="password" type="password" minlength="8" required></label></div>
        <label class="check"><input type="checkbox" name="is_admin"> Administrator</label>
        <div class="checks">${boxes()}</div>
        <button class="primary">Add user</button></form>
    </div>`;
  main.querySelectorAll("tr[data-user]").forEach((tr) => {
    const uid = Number(tr.dataset.user);
    tr.querySelectorAll(".checks input").forEach((cb) => (cb.onchange = async () => {
      const ids = [...tr.querySelectorAll(".checks input:checked")].map((c) => Number(c.value));
      await api("PATCH", `/api/users/${uid}`, { project_ids: ids });
      toast("Access updated");
    }));
    $(".reset", tr).onclick = async () => {
      const pw = prompt("New password (at least 8 characters):");
      if (!pw) return;
      try {
        await api("PATCH", `/api/users/${uid}`, { password: pw });
        toast("Password reset; that user is signed out everywhere");
      } catch (e) { toast(e.message, true); }
    };
    const del = $(".del", tr);
    if (del) del.onclick = async () => {
      if (!confirm("Delete this user? Their sessions end immediately.")) return;
      try { await api("DELETE", `/api/users/${uid}`); renderUsers(); } catch (e) { toast(e.message, true); }
    };
  });
  const form = $(".newuser", main);
  form.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(form);
    try {
      await api("POST", "/api/users", {
        username: fd.get("username"), password: fd.get("password"), is_admin: fd.get("is_admin") === "on",
        project_ids: [...form.querySelectorAll(".checks input:checked")].map((c) => Number(c.value)),
      });
      toast("User added");
      renderUsers();
    } catch (err) { toast(err.message, true); }
  };
}

function renderAccount() {
  main.innerHTML = `
    <form class="auth card"><h1>Your password</h1>
      <label>Current password<input name="current" type="password" autocomplete="current-password" required></label>
      <label>New password<input name="new" type="password" autocomplete="new-password" minlength="8" required></label>
      <button class="primary">Change password</button><p class="error"></p></form>`;
  const form = $("form", main);
  form.onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("POST", "/api/me/password", Object.fromEntries(new FormData(form)));
      toast("Password changed. Other sessions were signed out.");
      location.hash = "#/";
    } catch (err) { $(".error", form).textContent = err.message; }
  };
}

boot().catch((e) => (main.innerHTML = `<p class="pad">${esc(e.message)}</p>`));
