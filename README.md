# survey-photo-360

A small web app for 360° photo surveys: projects broken down into building, level and room,
photos pinned on the floor plans with the direction they face, a 360° viewer, and accounts that
only see the projects shared with them.

I wrote the production version of this for site surveys taken with 360 cameras. This is a
leaner rewrite for my portfolio with the same structure and the same security decisions,
seeded with a rendered office instead of real sites.

![Floor plan with photo pins, room numbers and headings](docs/plan.png)

## Run it

```bash
./run.sh           # or, with Python 3.10+: pip install pillow && python3 run.py
```

Opens http://127.0.0.1:4180. On the first visit you create the administrator account; there is
no default password. A demo project (17 photos over two floors) is added on first start.

Python 3.10+ and Pillow. That's the only dependency: the server is the standard library and the
frontend is plain ES modules with no build step.

![The 360° viewer with the mini plan and view cone](docs/viewer.png)

## What it does

- **Survey structure as it's walked.** Project › building › level › room. Rooms are numbered
  in walking order and the numbers appear on the plan pins, the album and the viewer title.
- **Photos on the plan.** Each photo has a position and a heading (where the image centre
  faces). Administrators drag a pin to move it and drag its arrow to turn it, with Shift for 15°
  steps. A moved pin joins the nearest room.
- **360° viewer.** WebGL2, one full-screen triangle. A low-resolution preview shows first, then
  the full image. ← / → step through the level, and the mini plan shows where you are and which
  way you're looking.
- **Uploads.** Several 360° JPEGs at once; they wait in a "not on the plan yet" tray until
  placed. Anything that isn't 2:1 is rejected with a clear message.
- **Users.** Administrators see everything. Everyone else sees only the projects ticked for
  them.

## Security decisions

| | |
|---|---|
| Passwords | PBKDF2-HMAC-SHA256, 600,000 iterations, per-user salt, constant-time compare. Unknown usernames still cost a full hash, so response time doesn't reveal which names exist. Repeated failures for a name back off exponentially. |
| Sessions | The cookie carries a random 256-bit token; the database stores only its SHA-256. Signing out, resetting a password or deleting a user deletes the sessions, effective on the next request. |
| Cookies | `HttpOnly`, `SameSite=Strict`, `Secure` behind HTTPS (`SURVEY_SECURE_COOKIES=1`). |
| CSRF | Every state-changing request must carry an `X-Survey` header, which a cross-site form can't add. This is on top of `SameSite`. |
| Access | Photos and plans are served by the app after a project check, never as public static files. A project you can't see answers 404, the same as one that doesn't exist, so ids can't be probed. |
| Photo metadata | 360 cameras write GPS, serial numbers and owner names into EXIF/XMP. Those segments are removed from the JPEG byte stream on upload, losslessly: the image data is copied, not re-encoded. |

The tests (`python -m unittest discover tests`) cover these: session invalidation, per-project
visibility, the 404-not-403 rule, the CSRF header, EXIF removal with identical pixels, and the
upload path end to end over HTTP.

## Layout

```
survey/auth.py     password hashing, session tokens, login throttling
survey/store.py    SQLite schema and access rules
survey/photos.py   lossless metadata stripping, thumbnails
survey/server.py   HTTP routing, JSON API, protected files
survey/seed.py     the demo project
web/               the app (app.js), the 360 viewer (pano.js), styles
seed/              rendered panoramas and plans for the demo
```

## Why the standard library

It runs from a double-click on a Windows office PC with nothing to compile, and there are no
framework upgrades to chase. At the size of a survey team, a threaded `http.server` and SQLite in
WAL mode are plenty. The production version adds floor plans imported from PDF and DXF,
printable survey reports, a phone app for capture, and runs behind a TLS reverse proxy.

## License

MIT
