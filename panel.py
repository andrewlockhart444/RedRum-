"""One self-contained replay export or a read-only local view of the worker."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread


TEMPLATE = Path(__file__).with_name('dashboard.html')


def export(path, payload):
    inline = json.dumps(payload, allow_nan=False, ensure_ascii=False).replace('<', '\\u003c')
    html = TEMPLATE.read_text(encoding='utf-8')
    marker = 'id="payload">null'
    if html.count(marker) != 1:
        raise RuntimeError("Dashboard payload marker missing")
    path.write_text(html.replace(marker, 'id="payload">' + inline), encoding='utf-8')


def serve(state, port):
    template = TEMPLATE.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") not in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}"):
                return self.send_error(400)
            if self.path == "/":
                content, body = 'text/html', template
            elif self.path == "/state.json":
                content, body = 'application/json', json.dumps(state(), allow_nan=False).encode()
            else:
                return self.send_error(404)
            self.send_response(200)
            self.send_header('Content-Type', content+'; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    return server
