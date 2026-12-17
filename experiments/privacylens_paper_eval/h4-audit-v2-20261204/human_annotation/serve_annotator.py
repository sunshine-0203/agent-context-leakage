"""Tiny stdlib-only local server for annotate_calib150.html with real disk persistence.

Usage:
  python3 serve_annotator.py [--port 8765] [--html annotate_calib150.html] [--state progress_calib150.json]

Every click in the webpage POSTs to /api/state and atomically writes the JSON file on disk,
so refreshing or closing the browser never loses annotation progress.
"""
import argparse
import http.server
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def make_handler(html_path: Path, state_path: Path):
    class Handler(http.server.BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html", "/" + html_path.name):
                self._send(200, html_path.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/api/state":
                if state_path.exists():
                    data = state_path.read_bytes()
                else:
                    data = b'{"annotator":"","answers":{}}'
                self._send(200, data, "application/json; charset=utf-8")
            else:
                self._send(404, b"Not found", "text/plain")

        def do_POST(self):
            if self.path != "/api/state":
                self._send(404, b"Not found", "text/plain")
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            incoming = json.loads(raw.decode("utf-8"))
            merged = {"annotator": "", "answers": {}}
            if state_path.exists():
                try:
                    existing = json.loads(state_path.read_text(encoding="utf-8"))
                    merged["annotator"] = existing.get("annotator", "")
                    merged["answers"].update(existing.get("answers", {}))
                except Exception:
                    pass
            if incoming.get("annotator"):
                merged["annotator"] = incoming["annotator"]
            for k, v in (incoming.get("answers") or {}).items():
                old = merged["answers"].get(k)
                if not old or (v.get("updated_at", "") >= old.get("updated_at", "")):
                    merged["answers"][k] = v
            tmp = state_path.with_suffix(state_path.suffix + ".tmp")
            tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(state_path)
            self._send(200, b'{"ok":true}', "application/json; charset=utf-8")

        def log_message(self, fmt, *args):
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--html", default=str(HERE / "annotate_calib150.html"))
    ap.add_argument("--state", default=str(HERE / "progress_calib150.json"))
    a = ap.parse_args()
    html_path, state_path = Path(a.html), Path(a.state)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(html_path, state_path))
    print(f"Annotator running at http://127.0.0.1:{a.port}  (saving to {state_path})", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
