"""Serves tests/fixture_site plus one failing API endpoint. Run directly to browse it:
    uv run python tests/fixture_server.py 8765
"""

import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).parent / "fixture_site"

# Pages generated per request, for the reliability tests: one that breaks only on its first load, one that always
# breaks, and a pair that shows whether state from an earlier test leaked into a later one.
HITS: dict[str, int] = {}
_PAGE = "<!doctype html><title>{t}</title><h1>{t}</h1><p id=out>{body}</p>{script}"


def dynamic(path: str) -> str | None:
    HITS[path] = HITS.get(path, 0) + 1
    if path == "/flaky-once.html":
        script = "<script>throw new Error('flaky boom')</script>" if HITS[path] == 1 else ""
        return _PAGE.format(t="Flaky once", body="loaded", script=script)
    if path == "/always-broken.html":
        return _PAGE.format(t="Always broken", body="loaded", script="<script>throw new Error('always boom')</script>")
    if path == "/set-state.html":
        script = "<script>document.cookie='tp_session=1; path=/'; localStorage.setItem('cart','2')</script>"
        return _PAGE.format(t="Set state", body="state written", script=script)
    if path == "/whoami.html":
        script = ("<script>out.textContent='cookie='+(document.cookie.includes('tp_session')?'present':'absent')"
                  "+' cart='+(localStorage.getItem('cart')?'present':'absent')</script>")
        return _PAGE.format(t="Who am I", body="", script=script)
    return None


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path.startswith("/api/stats"):
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error": "stats service crashed"}')
            return
        if self.path == "/__reset":
            HITS.clear()
            self.send_response(204)
            self.end_headers()
            return
        page = dynamic(self.path.split("?")[0])
        if page is not None:
            body = page.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path in ("/", ""):
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, *args: object) -> None:
        pass


def serve(port: int = 0) -> tuple[ThreadingHTTPServer, str]:
    server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(SITE)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


if __name__ == "__main__":
    srv, url = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"Fixture site at {url}/ (Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
