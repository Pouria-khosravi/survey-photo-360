"""Start the survey viewer:  python3 run.py   (then open http://127.0.0.1:4180)

On the first visit you create the administrator account; there is no default password.
A demo project (a synthetic office) is added the first time the database is created.
"""
import argparse
import os
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

try:
    import PIL  # noqa: F401
except ImportError:
    sys.exit("Pillow is missing: python3 -m pip install -r requirements.txt  (or use ./run.sh)")

from survey.seed import seed_demo  # noqa: E402
from survey.server import App, serve  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4180)
    ap.add_argument("--data", type=Path, default=ROOT / "data")
    ap.add_argument("--no-demo", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    app = App(a.data, ROOT / "web", secure_cookies=os.environ.get("SURVEY_SECURE_COOKIES") == "1")
    if not a.no_demo and seed_demo(app):
        print("Added the demo project.")
    httpd = serve(app, a.host, a.port)
    url = f"http://{a.host}:{a.port}/"
    print(f"Survey viewer on {url}  (Ctrl+C to stop)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
