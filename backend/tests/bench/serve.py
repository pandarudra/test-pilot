import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class H(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/faq-meta"):
            self.send_response(500); self.end_headers(); self.wfile.write(b"boom"); return
        if self.path in ("", "/"): self.path = "/index.html"
        super().do_GET()
    def log_message(self,*a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), partial(H, directory=str(__import__("pathlib").Path(__file__).parent / "site"))).serve_forever()
