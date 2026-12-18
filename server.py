"""Voice clone: add recordings, build a clean clone of your voice, type text and hear it.

Settings (environment variables):
  HOST, PORT      where to listen (default 127.0.0.1:8892)
  DATA_DIR        recordings, builds and models (default ./data)
  ACCESS_KEY      or KEY_FILE: a 24+ character key. Required when HOST is not localhost.
                  Open /?k=<key> once; it is then kept as a cookie.
  SKIP_BEFORE     "HH:MM": offer to skip recordings made earlier in the day
  POCKET_MODEL    Pocket TTS variant (default english_drifting_26-09)
"""
from __future__ import annotations

import datetime as dt
import hmac
import io
import json
import os
import re
import secrets
import shutil
import threading
import time
import zipfile
from pathlib import Path

import numpy as np
import torch
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse

import pipeline
from pipeline import DATA, SR

HERE = Path(__file__).parent
WEB = HERE / "web"
HOST = os.environ.get("HOST", "127.0.0.1")
KEY = os.environ.get("ACCESS_KEY", "").strip()
if not KEY and os.environ.get("KEY_FILE"):
    KEY = Path(os.environ["KEY_FILE"]).expanduser().read_text().strip()
if KEY and len(KEY) < 24:
    raise SystemExit("The access key must be at least 24 characters.")
if not KEY and HOST not in ("127.0.0.1", "localhost", "::1"):
    raise SystemExit("Set ACCESS_KEY (or KEY_FILE) before listening beyond localhost: anyone who reaches it could use your voice.")
HF_TOKEN = Path(os.path.expanduser("~/.cache/huggingface/token"))
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".webm", ".ogg", ".opus", ".aac", ".flac", ".mp4", ".mov", ".caf", ".amr", ".3gp"}
torch.set_num_threads(4)
for d in ("sources", "inbox", "builds"):
    (DATA / d).mkdir(parents=True, exist_ok=True)

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


# ---------- auth: key once in the link (?k=...), then an HttpOnly cookie ----------
@app.middleware("http")
async def auth(request: Request, call_next):
    if not KEY:   # localhost only, no key needed
        return await call_next(request)
    k = request.query_params.get("k")
    if k is not None:
        if not hmac.compare_digest(k, KEY):
            return Response("Wrong key", 403)
        r = RedirectResponse("/", 302)
        r.set_cookie("vc", KEY, max_age=31536000, httponly=True, secure=request.url.scheme == "https"
                     or request.headers.get("x-forwarded-proto") == "https", samesite="lax")
        return r
    if request.url.path in ("/health", "/manifest.webmanifest", "/icon.svg"):
        return await call_next(request)
    if not hmac.compare_digest(request.cookies.get("vc", ""), KEY):
        return Response("Open the link with the key.", 401, media_type="text/plain")
    return await call_next(request)


# ---------- engine (Pocket TTS) ----------
class Engine:
    def __init__(self):
        self.model = None
        self.cloning = False
        self.error = ""
        self.loading = False
        self.states: dict[str, dict] = {}
        self.lock = threading.Lock()   # one generation at a time; the CPU is the limit

    def load(self):
        self.loading = True
        try:
            from pocket_tts import TTSModel
            m = TTSModel.load_model(language=pipeline.POCKET_MODEL)
            self.model, self.cloning, self.error = m, bool(m.has_voice_cloning), ""
            self.states = {}
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:200]}"
        finally:
            self.loading = False

    def state(self, style: str):
        if style in self.states:
            return self.states[style]
        cur = DATA / "builds" / "current"
        sf, ref = cur / f"voice_{style}.safetensors", cur / f"ref_{style}.wav"
        if style == STOCK:
            self.states[style] = self.model.get_state_for_audio_prompt(STOCK_VOICE)
            return self.states[style]
        if not self.cloning:
            raise HTTPException(409, "Voice cloning is locked. Unlock it first.")
        if not ref.exists():
            raise HTTPException(404, "No voice yet. Build it first.")
        mark = cur / "voice_model.txt"
        made_for = mark.read_text().strip() if mark.exists() else "english"
        if made_for != pipeline.POCKET_MODEL:   # voice files only work with the model that made them
            for f in cur.glob("voice_*.safetensors"):
                f.unlink()
            mark.write_text(pipeline.POCKET_MODEL + "\n")
        if sf.exists():
            st = self.model.get_state_for_audio_prompt(str(sf))
        elif ref.exists():
            from pocket_tts import export_model_state
            st = self.model.get_state_for_audio_prompt(str(ref))
            export_model_state(st, str(sf))
        else:
            raise HTTPException(404, "No clone yet. Build it first.")
        self.states[style] = st
        return st


STOCK, STOCK_VOICE = "stock", os.environ.get("STOCK_VOICE", "alba")   # a built-in voice to try the app with
engine = Engine()
threading.Thread(target=engine.load, daemon=True).start()


# ---------- build job ----------
class Job:
    def __init__(self):
        self.running = False
        self.log: list[str] = []
        self.error = ""
        self.stop = False

    def say(self, msg):
        self.log.append(f"{time.strftime('%H:%M:%S')} {msg}")
        self.log = self.log[-60:]

    def run(self, after_only: bool):
        self.running, self.error, self.stop, self.log = True, "", False, []
        try:
            pipeline.build(model_getter=lambda: engine.model if engine.cloning else None, after_only=after_only,
                           log=self.say, should_stop=lambda: self.stop)
            engine.states = {}
        except Exception as e:
            self.error = str(e)[:300]
            self.say(f"Stopped: {self.error}")
        finally:
            self.running = False


job = Job()


# ---------- sources ----------
def recorded_time(path: Path, hint: str | None) -> str | None:
    """Best guess at when a recording was made: sidecar/browser hint, file tag, then the name."""
    if hint:
        return hint
    ct = pipeline.probe(path).get("creation_time")
    if ct:
        return ct
    m = re.search(r"(20\d\d)[-_.]?(\d\d)[-_.]?(\d\d)[ T_-]?(\d\d)[-_.:h]?(\d\d)", path.name)
    if m:
        y, mo, d, h, mi = map(int, m.groups())
        try:
            return dt.datetime(y, mo, d, h, mi).astimezone().isoformat()
        except ValueError:
            return None
    return None


def add_source(tmp: Path, name: str, origin: str, recorded_at: str | None, extra: dict | None = None) -> dict:
    sid = secrets.token_hex(6)
    ext = Path(name).suffix.lower() or ".bin"
    dest = DATA / "sources" / f"{sid}{ext}"
    shutil.move(str(tmp), dest)
    info = pipeline.probe(dest)
    meta = {"id": sid, "file": dest.name, "name": Path(name).stem[:120], "origin": origin,
            "recorded_at": recorded_time(dest, recorded_at), "seconds": round(info["duration"], 1),
            "added": dt.datetime.now().astimezone().isoformat(timespec="seconds"), **(extra or {})}
    (DATA / "sources" / f"{sid}.json").write_text(json.dumps(meta))
    return meta


def pub_source(m: dict) -> dict:
    return {k: m.get(k) for k in ("id", "name", "origin", "recorded_at", "seconds", "added")} | {"late": pipeline.late_enough(m)}


def current_report() -> dict | None:
    cur = DATA / "builds" / "current"
    try:
        r = json.loads((cur / "report.json").read_text())
    except Exception:
        return None
    r["build"] = os.readlink(cur) if cur.is_symlink() else ""
    r["voices"] = {s: (cur / f"voice_{s}.safetensors").exists() for s in r.get("styles", {})}
    return r


# ---------- routes ----------
@app.get("/health")
def health():
    return {"ok": True, "engine": bool(engine.model), "cloning": engine.cloning}


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"cache-control": "no-cache"})


@app.get("/{name}.{ext}")
def static(name: str, ext: str):
    p = WEB / f"{name}.{ext}"
    if ext not in ("js", "css", "svg", "webmanifest", "png", "m4a") or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"cache-control": "no-cache"})


@app.get("/api/state")
def state():
    inbox = [p for p in (DATA / "inbox").iterdir() if p.suffix.lower() in AUDIO_EXT]
    return {
        "sources": [pub_source(m) for m in pipeline.list_sources()],
        "inbox": len(inbox),
        "build": {"running": job.running, "log": job.log[-12:], "error": job.error},
        "clone": current_report(),
        "engine": {"ready": bool(engine.model), "loading": engine.loading, "cloning": engine.cloning,
                   "error": engine.error, "has_token": HF_TOKEN.exists()},
        "styles": pipeline.STYLES,
        "skip_before": pipeline.SKIP_BEFORE,
        "model": pipeline.POCKET_MODEL,
    }


@app.post("/api/sources")
async def upload(files: list[UploadFile] = File(...), times: str = Form("[]"), origin: str = Form("upload")):
    hints = json.loads(times or "[]")
    added = []
    for i, f in enumerate(files):
        ext = Path(f.filename or "").suffix.lower()
        if ext not in AUDIO_EXT and not (f.content_type or "").startswith(("audio/", "video/")):
            continue
        tmp = DATA / "sources" / f".up-{secrets.token_hex(4)}"
        with tmp.open("wb") as out:
            while chunk := await f.read(1 << 20):
                out.write(chunk)
        hint = hints[i] if i < len(hints) else None
        added.append(pub_source(add_source(tmp, f.filename or f"recording{ext or '.webm'}", origin, hint)))
    if not added:
        raise HTTPException(400, "No audio files in that.")
    return {"added": added}


@app.post("/api/inbox/import")
def import_inbox():
    added = []
    for p in sorted((DATA / "inbox").iterdir()):
        if p.suffix.lower() not in AUDIO_EXT:
            continue
        side = p.with_name(p.name + ".json")
        meta = {}
        if side.exists():
            try:
                meta = json.loads(side.read_text())
            except Exception:
                pass
            side.unlink()
        name = meta.get("title") or p.stem
        extra = {"external_id": meta["id"]} if meta.get("id") else {}
        if extra and any(meta["id"] in (m.get("external_id"), m.get("voicenotes_id")) for m in pipeline.list_sources()):
            p.unlink()
            continue
        added.append(pub_source(add_source(p, f"{name}{p.suffix}", meta.get("origin") or "inbox", meta.get("recorded_at"), extra)))
    return {"added": added}


@app.delete("/api/sources/{sid}")
def delete_source(sid: str):
    if not re.fullmatch(r"[0-9a-f]{12}", sid):
        raise HTTPException(400)
    meta = DATA / "sources" / f"{sid}.json"
    if not meta.exists():
        raise HTTPException(404)
    m = json.loads(meta.read_text())
    trash = DATA / "trash"
    trash.mkdir(exist_ok=True)
    for p in (DATA / "sources" / m["file"], meta):
        if p.exists():
            shutil.move(str(p), trash / p.name)   # undo = move back
    return {"ok": True}


@app.post("/api/sources/{sid}/restore")
def restore_source(sid: str):
    trash = DATA / "trash"
    meta = trash / f"{sid}.json"
    if not re.fullmatch(r"[0-9a-f]{12}", sid) or not meta.exists():
        raise HTTPException(404)
    m = json.loads(meta.read_text())
    for p in (trash / m["file"], meta):
        if p.exists():
            shutil.move(str(p), DATA / "sources" / p.name)
    return {"ok": True}


@app.get("/api/sources/{sid}/audio")
def source_audio(sid: str):
    meta = DATA / "sources" / f"{sid}.json"
    if not re.fullmatch(r"[0-9a-f]{12}", sid) or not meta.exists():
        raise HTTPException(404)
    return FileResponse(DATA / "sources" / json.loads(meta.read_text())["file"])


@app.post("/api/build")
async def start_build(request: Request):
    body = await request.json() if request.headers.get("content-type", "").startswith("application/json") else {}
    if job.running:
        raise HTTPException(409, "Already building.")
    threading.Thread(target=job.run, args=(bool(body.get("after_only")) and bool(pipeline.SKIP_BEFORE),), daemon=True).start()
    return {"ok": True}


@app.post("/api/build/stop")
def stop_build():
    job.stop = True
    return {"ok": True}


@app.get("/api/clone/{name}")
def clone_file(name: str):
    if not re.fullmatch(r"ref_[a-z]+\.wav", name):
        raise HTTPException(404)
    p = DATA / "builds" / "current" / name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav")


@app.get("/api/clone/clips/{n}.wav")
def clip_file(n: str):
    p = DATA / "builds" / "current" / "clips" / f"{n}.wav"
    if not re.fullmatch(r"\d{3}", n) or not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav")


@app.get("/api/clips")
def clips():
    p = DATA / "builds" / "current" / "clips.json"
    return json.loads(p.read_text()) if p.exists() else []


@app.get("/api/clone.zip")
def clone_zip():
    cur = DATA / "builds" / "current"
    if not (cur / "report.json").exists():
        raise HTTPException(404, "No clone yet.")
    # make missing Pocket voice files first if cloning got unlocked after the build
    if engine.cloning:
        for s in json.loads((cur / "report.json").read_text()).get("styles", {}):
            try:
                with engine.lock:
                    engine.state(s)
            except HTTPException:
                pass
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(cur.resolve().rglob("*")):
            if p.is_file():
                z.write(p, f"my-voice/{p.relative_to(cur.resolve())}")
    stamp = os.readlink(cur) if cur.is_symlink() else "current"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"content-disposition": f'attachment; filename="my-voice-{stamp}.zip"'})


def wav_bytes(x: np.ndarray, sr: int = SR) -> bytes:
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    head = b"RIFF" + (36 + len(pcm)).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little") \
        + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + sr.to_bytes(4, "little") \
        + (sr * 2).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little") \
        + b"data" + len(pcm).to_bytes(4, "little")
    return head + pcm


# how much the voice varies: low = steady and even, high = more ups and downs (and more risk of odd sounds)
DELIVERY = {"steady": 0.15, "normal": 0.3, "expressive": 0.55}


def tempo(x: np.ndarray, speed: float) -> np.ndarray:
    """Faster or slower without changing the pitch (ffmpeg atempo)."""
    import subprocess
    out = subprocess.run([pipeline.FFMPEG, "-nostdin", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                          "-af", f"atempo={speed:.3f}", "-f", "f32le", "-"], input=x.astype(np.float32).tobytes(),
                         capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


@app.post("/api/speak")
async def speak(request: Request):
    body = await request.json()
    text = re.sub(r"\s+", " ", str(body.get("text", ""))).strip()
    style = str(body.get("style", "natural"))
    if not text:
        raise HTTPException(400, "Type some text.")
    if len(text) > 1200:
        raise HTTPException(413, "Send at most 1200 characters at a time.")
    if style not in pipeline.STYLES and style != STOCK:
        raise HTTPException(400, "Unknown style.")
    temp = DELIVERY.get(str(body.get("delivery", "normal")), 0.3)
    try:
        speed = min(1.3, max(0.75, float(body.get("speed", 1.0))))
    except (TypeError, ValueError):
        speed = 1.0
    if not engine.model:
        raise HTTPException(503, "The voice model is still loading.")

    def run():
        with engine.lock:
            st = engine.state(style)
            t = time.time()
            engine.model.temp = temp
            try:
                a = engine.model.generate_audio(st, text).numpy()
            finally:
                engine.model.temp = 0.3
            if abs(speed - 1) > 0.01:
                a = tempo(a, speed)
            return a, time.time() - t

    import anyio
    a, took = await anyio.to_thread.run_sync(run)
    return Response(wav_bytes(a), media_type="audio/wav",
                    headers={"x-render-seconds": f"{took:.2f}", "cache-control": "no-store"})


@app.post("/api/hf-token")
async def hf_token(request: Request):
    """The owner pastes their own Hugging Face read token here after accepting the Pocket TTS terms."""
    tok = str((await request.json()).get("token", "")).strip()
    if not re.fullmatch(r"hf_[A-Za-z0-9]{20,}", tok):
        raise HTTPException(400, "That doesn't look like a Hugging Face token (it starts with hf_).")
    HF_TOKEN.parent.mkdir(parents=True, exist_ok=True)
    HF_TOKEN.write_text(tok)
    HF_TOKEN.chmod(0o600)
    threading.Thread(target=engine.load, daemon=True).start()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=int(os.environ.get("PORT", "8892")),
                log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
