"""Draws the mountain road at the moment somebody looks at the profile, so it is never old."""
import os
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import generate_mountain_road as road  # noqa: E402

LAST_GOOD = f"https://raw.githubusercontent.com/{road.USER}/{road.USER}/main/assets/mountain-road.svg"


def picture():
    try:
        weeks, total = road.load_page()
        return road.build(weeks, total, road.load_sky(), road.karachi_now()), 300
    except Exception as error:      # show the saved picture instead of a broken one
        print("drawing failed:", error, file=sys.stderr)
        with urllib.request.urlopen(LAST_GOOD, timeout=8) as r:
            return r.read().decode("utf-8"), 60


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        svg, seconds = picture()
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.send_header("Cache-Control", f"public, max-age={seconds}, s-maxage={seconds}")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'")
        self.end_headers()
        self.wfile.write(svg.encode("utf-8"))
