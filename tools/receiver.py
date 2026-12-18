"""One-off localhost receiver: a signed-in Voicenotes tab POSTs audio here; files land in DATA_DIR/inbox with a sidecar JSON."""
import json, os, re, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
INBOX = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent.parent / "data").expanduser() / "inbox"
INBOX.mkdir(parents=True, exist_ok=True)
ORIGIN = "https://voicenotes.com"
BRIDGE = """<!doctype html><title>voice bridge</title><pre id=log>ready</pre><script>
window.addEventListener('message', async e => {
  if (e.origin !== 'https://voicenotes.com') return;
  const {meta, blob} = e.data;
  const r = await fetch('/', {method: 'POST', headers: {'x-meta': JSON.stringify(meta)}, body: blob});
  document.getElementById('log').textContent += '\\n' + meta.id + ' ' + r.status;
  e.source.postMessage({id: meta.id, status: r.status}, e.origin);
});
</script>"""
class H(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "content-type, x-meta")
        self.send_header("Access-Control-Allow-Private-Network", "true")
    def do_OPTIONS(self):
        self.send_response(204); self._cors(); self.end_headers()
    def do_GET(self):
        body = BRIDGE.encode()
        self.send_response(200); self.send_header("content-type", "text/html"); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        if self.headers.get("Origin") not in (ORIGIN, f"http://127.0.0.1:{self.server.server_port}"):
            self.send_response(403); self.end_headers(); return
        meta = json.loads(self.headers.get("x-meta", "{}"))
        rid = re.sub(r"[^A-Za-z0-9_-]", "", str(meta.get("id", "")))[:40]
        ext = re.sub(r"[^a-z0-9]", "", str(meta.get("ext", "m4a")))[:5] or "m4a"
        n = int(self.headers.get("content-length", "0"))
        if not rid or n <= 0 or n > 300_000_000:
            self.send_response(400); self._cors(); self.end_headers(); return
        (INBOX / f"voicenotes-{rid}.{ext}").write_bytes(self.rfile.read(n))
        (INBOX / f"voicenotes-{rid}.{ext}.json").write_text(json.dumps({"origin": "voicenotes", **{k: meta.get(k) for k in ("id", "title", "recorded_at", "seconds", "type")}}))
        self.send_response(200); self._cors(); self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 8893), H).serve_forever()
