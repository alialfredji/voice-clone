"""Turn a pile of recordings into a clean voice clone.

Steps, per build:
 1. pick recordings (optionally only ones made after SKIP_BEFORE, e.g. 16:30, to skip daytime meetings)
 2. rank them by how clean they sound (noise floor vs speech level, clipping)
 3. transcribe the best ones with Whisper (word timings, fillers kept on purpose)
 4. cut into filler-free phrases, shorten long pauses, drop mumbles, noise and clipping
 5. keep only the main speaker (speaker embeddings, closest to the dominant voice)
 6. group phrases into styles (natural, calm, lively) by loudness, pitch movement and pace
 7. write a reference recording per style + a Pocket TTS voice file per style

Run alone:  python pipeline.py [--all]  (uses DATA_DIR, default ./data next to this file)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

SR = 24000          # Pocket TTS sample rate
ASR_SR = 16000
DATA = Path(os.environ.get("DATA_DIR") or Path(__file__).resolve().parent / "data").expanduser()
# Optional "HH:MM": recordings made earlier in the day can be skipped (for example meetings with other people).
SKIP_BEFORE = os.environ.get("SKIP_BEFORE", "").strip()
FFMPEG = shutil.which("ffmpeg", path=str(Path(os.sys.executable).parent)) or shutil.which("ffmpeg") or "ffmpeg"

FILLERS = {"uh", "um", "umm", "uhm", "erm", "er", "ah", "ahh", "hmm", "hm", "mm", "mmm", "mhm", "eh", "uhh", "huh", "uh-huh", "mm-hmm"}
# Whisper drops fillers unless the prompt is full of them.
FILLER_PROMPT = "Umm, let me think like, hmm... Okay, uh, here's what I'm, like, thinking. So, um, yeah."

STYLES = {
    "natural": "Your everyday voice: the cleanest clips closest to how you usually sound.",
    "calm": "Quieter, steadier, slower clips.",
    "lively": "Louder clips with more pitch movement and energy.",
}
PER_SOURCE = 210.0     # seconds transcribed per recording, so the clone hears many days and moods
TARGET_SEC = 20.0      # reference length per style
MIN_STYLE_SEC = 8.0
# Pocket TTS variant. "drifting" read words more accurately and as cleanly as the default in our tests.
POCKET_MODEL = os.environ.get("POCKET_MODEL", "english_drifting_26-09")
MIN_SOURCE_CLARITY = 1.9   # SQUIM PESQ estimate, 1 (awful) to 4.5 (studio)
MIN_PHRASE_CLARITY = 2.4


# ---------- audio helpers ----------
def load(path: Path, sr: int = SR) -> np.ndarray:
    """Any audio/video file -> mono float32 at sr, with rumble and hiss filtered out."""
    cmd = [FFMPEG, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(sr),
           "-af", "highpass=f=70,lowpass=f=11000", "-f", "f32le", "-"]
    out = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(out, dtype=np.float32).copy()


def probe(path: Path) -> dict:
    cmd = [FFMPEG.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "format=duration:format_tags=creation_time",
           "-of", "json", str(path)]
    try:
        j = json.loads(subprocess.run(cmd, capture_output=True, check=True).stdout or b"{}").get("format", {})
        return {"duration": float(j.get("duration") or 0), "creation_time": (j.get("tags") or {}).get("creation_time")}
    except Exception:
        return {"duration": 0.0, "creation_time": None}


def frame_db(x: np.ndarray, sr: int, win: float = 0.03) -> np.ndarray:
    n = max(1, int(sr * win))
    k = len(x) // n
    if k == 0:
        return np.array([-100.0])
    f = x[: k * n].reshape(k, n)
    return 20 * np.log10(np.sqrt((f ** 2).mean(1)) + 1e-9)


def source_quality(x: np.ndarray) -> dict:
    db = frame_db(x, SR)
    floor = float(np.percentile(db, 10))
    speech = float(np.percentile(db, 90))
    return {"noise_db": round(floor, 1), "speech_db": round(speech, 1), "snr": round(speech - floor, 1),
            "clipping": float((np.abs(x) > 0.98).mean())}


def pitch_track(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """Plain autocorrelation pitch on voiced frames (70-400 Hz). Good enough to tell flat from lively."""
    hop, win = int(sr * 0.02), int(sr * 0.04)
    lo, hi = int(sr / 400), int(sr / 70)
    db = frame_db(x, sr, 0.02)
    gate = np.percentile(db, 60) - 6
    f0 = []
    for i in range(0, len(x) - win, hop):
        if db[min(i // hop, len(db) - 1)] < gate:
            continue
        fr = x[i:i + win] * np.hanning(win)
        ac = np.correlate(fr, fr, "full")[win - 1:]
        if ac[0] <= 0:
            continue
        seg = ac[lo:hi]
        j = int(np.argmax(seg))
        if seg[j] / ac[0] > 0.45:
            f0.append(sr / (lo + j))
    return np.array(f0)


def fade(x: np.ndarray, ms: float = 8) -> np.ndarray:
    n = min(len(x) // 2, int(SR * ms / 1000))
    if n > 0:
        r = np.linspace(0, 1, n, dtype=np.float32)
        x = x.copy()
        x[:n] *= r
        x[-n:] *= r[::-1]
    return x


def trim_edges(x: np.ndarray, keep: float = 0.05) -> np.ndarray:
    """Cut quiet lead-in/tail (more than 30 dB under the loud part), keeping a 50 ms cushion."""
    db = frame_db(x, SR, 0.01)
    on = np.where(db > np.percentile(db, 90) - 30)[0]
    if not len(on):
        return x
    a = max(0, int((on[0] * 0.01 - keep) * SR))
    b = min(len(x), int(((on[-1] + 1) * 0.01 + keep) * SR))
    return fade(x[a:b], 6)


def torchaudio_resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    import torch
    import torchaudio
    return torchaudio.functional.resample(torch.from_numpy(x), sr_in, sr_out).numpy().astype(np.float32)


def normalize(x: np.ndarray, target_db: float = -20.0) -> np.ndarray:
    voiced = x[np.abs(x) > 1e-3]
    rms = np.sqrt((voiced ** 2).mean()) if len(voiced) else 1e-3
    y = x * (10 ** (target_db / 20) / (rms + 1e-9))
    peak = np.abs(y).max() if len(y) else 1
    return (y * (0.95 / peak) if peak > 0.95 else y).astype(np.float32)


def write_wav(path: Path, x: np.ndarray, sr: int = SR):
    from scipy.io import wavfile
    wavfile.write(str(path), sr, (np.clip(x, -1, 1) * 32767).astype("<i2"))


# ---------- sources ----------
def list_sources() -> list[dict]:
    out = []
    for meta in sorted((DATA / "sources").glob("*.json")):
        try:
            m = json.loads(meta.read_text())
            if (DATA / "sources" / m["file"]).exists():
                out.append(m)
        except Exception:
            pass
    return sorted(out, key=lambda m: m.get("recorded_at") or m.get("added") or "", reverse=True)


def late_enough(m: dict) -> bool | None:
    """True/False when SKIP_BEFORE is set and the recording time is known, else None."""
    t = m.get("recorded_at")
    if not t or not SKIP_BEFORE:
        return None
    try:
        h, mi = (int(v) for v in SKIP_BEFORE.split(":"))
        d = dt.datetime.fromisoformat(t)
        if d.tzinfo:  # compare in local time
            d = d.astimezone()
        return (d.hour, d.minute) >= (h, mi)
    except Exception:
        return None


# ---------- clarity check ----------
class Clarity:
    """Estimates how clean speech sounds (PESQ, 1 to 4.5) without needing a clean copy (torchaudio SQUIM)."""

    def __init__(self):
        import torchaudio
        self.model = torchaudio.pipelines.SQUIM_OBJECTIVE.get_model()

    def __call__(self, x24: np.ndarray) -> float:
        import torch
        w = torch.from_numpy(torchaudio_resample(x24, SR, 16000))[None]
        with torch.no_grad():
            return round(float(self.model(w[:, :16000 * 15])[1]), 2)

    def source(self, x24: np.ndarray) -> float:
        """Median over up to 3 ten-second windows of the loudest (speech) part."""
        n, w = len(x24), SR * 10
        if n <= w:
            return self(x24)
        starts = np.linspace(0, n - w, num=min(3, n // w)).astype(int)
        return round(float(np.median([self(x24[s:s + w]) for s in starts])), 2)


# ---------- speaker check ----------
class Speaker:
    """ECAPA speaker embeddings (speechbrain) when available, otherwise MFCC statistics."""

    def __init__(self, log):
        self.kind = "mfcc"
        self.model = None
        try:
            from speechbrain.inference.speaker import EncoderClassifier
            self.model = EncoderClassifier.from_hparams(source="speechbrain/spkrec-ecapa-voxceleb",
                                                        savedir=str(DATA / "models" / "ecapa"), run_opts={"device": "cpu"})
            self.kind = "ecapa"
        except Exception as e:
            log(f"Speaker check: using simple MFCC match ({type(e).__name__})")

    def embed(self, x24: np.ndarray) -> np.ndarray:
        import torch
        import torchaudio
        w = torch.from_numpy(x24).unsqueeze(0)
        w16 = torchaudio.functional.resample(w, SR, 16000)
        if self.model is not None:
            with torch.no_grad():
                e = self.model.encode_batch(w16).squeeze().numpy()
        else:
            m = torchaudio.transforms.MFCC(sample_rate=16000, n_mfcc=24)(w16).squeeze(0).numpy()
            e = np.concatenate([m.mean(1), m.std(1)])
            e = e - e.mean()
        return e / (np.linalg.norm(e) + 1e-9)


def main_speaker(clips: list[dict], embs: np.ndarray, kind: str) -> tuple[list[bool], np.ndarray]:
    """Centroid of the dominant voice: start from everything, then refit on the closest 60% twice."""
    c = embs.mean(0)
    for _ in range(2):
        sims = embs @ (c / np.linalg.norm(c))
        keep = sims >= np.percentile(sims, 40)
        c = embs[keep].mean(0)
    sims = embs @ (c / np.linalg.norm(c))
    med = float(np.median(sims))
    mad = float(np.median(np.abs(sims - med))) + 1e-6
    floor = 0.45 if kind == "ecapa" else -1
    ok = [(s >= med - 3 * mad) and (s >= floor) for s in sims]
    return ok, sims


# ---------- phrases ----------
def norm_word(w: str) -> str:
    return re.sub(r"[^a-z'\-]", "", w.lower())


def phrases_from(result: dict, x: np.ndarray, src_id: str) -> list[dict]:
    """Split Whisper words into filler-free runs and cut those into 2.5-14 s phrases."""
    words = []
    for seg in result.get("segments", []):
        bad_seg = seg.get("no_speech_prob", 0) > 0.5 or seg.get("avg_logprob", 0) < -0.9 or seg.get("compression_ratio", 1) > 2.4
        for w in seg.get("words", []) or []:
            words.append({"w": w["word"].strip(), "s": float(w["start"]), "e": float(w["end"]),
                          "p": float(w.get("probability", 1)), "bad": bad_seg})
    runs, cur = [], []
    for i, w in enumerate(words):
        n = norm_word(w["w"])
        prev = words[i - 1] if i else None
        trail = w["w"].endswith(("...", "…", "-", "—"))
        breaks = (
            n in FILLERS or not n or trail
            or w["bad"] or w["p"] < 0.35
            or (prev is not None and w["s"] - prev["e"] > 0.7)
            or (prev is not None and n == norm_word(prev["w"]) and len(n) <= 4)   # "I, I", "the the"
            or w["e"] - w["s"] > 1.5                                               # a stretched word hides a filler
        )
        if breaks:
            if cur:
                runs.append(cur)
            cur = [] if (n in FILLERS or not n or trail or w["bad"] or w["p"] < 0.35 or w["e"] - w["s"] > 1.5) else [w]
            continue
        cur.append(w)
        if cur[-1]["e"] - cur[0]["s"] > 9 and re.search(r"[.?!,;]$", w["w"]):
            runs.append(cur)
            cur = []
        elif cur[-1]["e"] - cur[0]["s"] > 13:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)

    out = []
    for run in runs:
        while len(run) > 1 and norm_word(run[0]["w"]) in ("and", "but", "so", "i", "the", "a", "to") and norm_word(run[0]["w"]) == norm_word(run[1]["w"]):
            run = run[1:]
        if len(run) < 4:
            continue
        i0, i1 = words.index(run[0]), words.index(run[-1])
        before = words[i0 - 1]["e"] if i0 > 0 else 0.0
        after = words[i1 + 1]["s"] if i1 + 1 < len(words) else len(x) / SR
        s = max(run[0]["s"] - 0.06, before + 0.03, 0)
        e = min(run[-1]["e"] + 0.12, after - 0.03, len(x) / SR)
        # rebuild, shortening pauses longer than 0.35 s to 0.22 s
        pieces, t = [], s
        for a, b in zip(run, run[1:]):
            gap = b["s"] - a["e"]
            if gap > 0.35:
                pieces.append((t, a["e"] + 0.11))
                t = b["s"] - 0.11
        pieces.append((t, e))
        audio = trim_edges(np.concatenate([fade(x[int(p * SR):int(q * SR)], 4) for p, q in pieces if q > p]))
        dur = len(audio) / SR
        if not 2.5 <= dur <= 14.5:
            continue
        text = " ".join(w["w"] for w in run).strip()
        whole = text[:1].isupper() and text.rstrip()[-1:] in ".?!"
        out.append({"src": src_id, "start": round(s, 2), "end": round(e, 2), "dur": round(dur, 2), "text": text, "whole": whole,
                    "wps": len(run) / max(dur, 0.1), "prob": float(np.mean([w["p"] for w in run])), "audio": audio})
    return out


# ---------- build ----------
def build(model_getter=None, after_only: bool = True, max_minutes: float = 60.0, asr_model: str = "base",
          log=print, should_stop=lambda: False) -> Path:
    import torch
    torch.set_num_threads(max(1, (os.cpu_count() or 4) // 2))
    t0 = time.time()
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = DATA / "builds" / stamp
    (out / "clips").mkdir(parents=True)
    report = {"started": dt.datetime.now().isoformat(timespec="seconds"), "skip_before": SKIP_BEFORE if after_only else "",
              "sources": [], "dropped": {}, "styles": {}}

    def drop(reason):
        report["dropped"][reason] = report["dropped"].get(reason, 0) + 1

    srcs = list_sources()
    if after_only:
        chosen = [m for m in srcs if late_enough(m) is not False]
        skipped = len(srcs) - len(chosen)
        if skipped:
            log(f"Skipping {skipped} recordings made before {SKIP_BEFORE}")
        srcs = chosen
    if not srcs:
        raise RuntimeError("No recordings to use. Add some first.")

    # 1-2. load + rank by cleanliness
    log(f"Checking {len(srcs)} recordings for noise")
    clarity = Clarity()
    loaded = []
    for m in srcs:
        if should_stop():
            raise RuntimeError("Stopped")
        try:
            x = load(DATA / "sources" / m["file"])
        except Exception as e:
            report["sources"].append({"id": m["id"], "name": m["name"], "used": False, "why": f"could not read ({e.__class__.__name__})"})
            continue
        q = source_quality(x)
        if len(x) >= SR * 3:
            q["clarity"] = clarity.source(x)
        entry = {"id": m["id"], "name": m["name"], "seconds": round(len(x) / SR, 1), **q}
        if len(x) < SR * 3:
            entry.update(used=False, why="too short")
        elif q["clarity"] < MIN_SOURCE_CLARITY or q["snr"] < 10:
            entry.update(used=False, why="too noisy")
        elif q["clipping"] > 0.002:
            entry.update(used=False, why="distorted (clipping)")
        else:
            loaded.append((q["clarity"], m, x, entry))
        report["sources"].append(entry)
    loaded.sort(key=lambda t: -t[0])

    # 3-4. transcribe the cleanest first until we have plenty of material
    import whisper
    log(f"Loading Whisper ({asr_model})")
    asr = whisper.load_model(asr_model, device="cpu", download_root=str(DATA / "models" / "whisper"))
    clips, budget = [], max_minutes * 60
    for i, (_, m, x, entry) in enumerate(loaded):
        if should_stop():
            raise RuntimeError("Stopped")
        if budget <= 0 or sum(c["dur"] for c in clips) > 900:
            entry.update(used=False, why="not needed")
            continue
        log(f"Transcribing {i + 1}/{len(loaded)}: {m['name']}")
        x16 = load(DATA / "sources" / m["file"], ASR_SR)
        if len(x16) > PER_SOURCE * ASR_SR:   # take a window from the middle: past the warm-up, before the wrap-up
            mid = len(x16) // 2
            a = max(0, mid - int(PER_SOURCE / 2 * ASR_SR))
            x16 = x16[a:a + int(PER_SOURCE * ASR_SR)]
            x = x[int(a / ASR_SR * SR):int(a / ASR_SR * SR) + int(PER_SOURCE * SR)]
            entry["window_from_sec"] = round(a / ASR_SR)
        budget -= len(x16) / ASR_SR
        res = asr.transcribe(x16, word_timestamps=True, initial_prompt=FILLER_PROMPT, condition_on_previous_text=False,
                             fp16=False, verbose=None)
        if res.get("language") not in (None, "en"):
            entry.update(used=False, why=f"not English ({res.get('language')})")
            continue
        ph = phrases_from(res, x, m["id"])
        for c in ph:  # times relative to the whole recording
            c["start"] += entry.get("window_from_sec", 0)
            c["end"] += entry.get("window_from_sec", 0)
        entry["fillers_cut"] = sum(1 for s in res["segments"] for w in s.get("words", []) if norm_word(w["word"]) in FILLERS)
        for c in ph:
            db = frame_db(c["audio"], SR)
            c["rms_db"] = float(np.percentile(db, 75))
            c["snr"] = c["rms_db"] - entry["noise_db"]
            c["clip"] = float((np.abs(c["audio"]) > 0.98).mean())
            f0 = pitch_track(c["audio"])
            c["f0"] = float(np.median(f0)) if len(f0) > 5 else 0.0
            c["f0_var"] = float(np.std(12 * np.log2(f0 / np.median(f0)))) if len(f0) > 5 else 0.0
            c["clarity"] = clarity(c["audio"])
        good = []
        for c in ph:
            if c["clarity"] < MIN_PHRASE_CLARITY or c["snr"] < 15:
                drop("noisy phrase")
            elif c["clip"] > 0.001:
                drop("clipped phrase")
            elif c["prob"] < 0.55:
                drop("mumbled or unclear")
            elif not 1.4 <= c["wps"] <= 5.0:
                drop("odd pace")
            elif c["f0"] == 0:
                drop("no clear voice")
            else:
                good.append(c)
        entry["phrases"] = len(good)
        entry["used"] = bool(good)
        if not good:
            entry["why"] = "no clean phrases"
        clips += good
    del asr
    if len(clips) < 3:
        raise RuntimeError("Not enough clean speech found. Add longer or quieter recordings.")

    # 5. main speaker only
    log(f"Checking the voice in {len(clips)} phrases")
    spk = Speaker(log)
    embs = np.stack([spk.embed(c["audio"]) for c in clips])
    ok, sims = main_speaker(clips, embs, spk.kind)
    for c, k, s in zip(clips, ok, sims):
        c["voice_match"] = round(float(s), 3)
        if not k:
            drop("someone else speaking")
    clips = [c for c, k in zip(clips, ok) if k]
    report["speaker_check"] = spk.kind

    # 6. styles
    E = np.array([c["rms_db"] for c in clips])
    P = np.array([c["f0_var"] for c in clips])
    R = np.array([c["wps"] for c in clips])
    z = lambda a: (a - a.mean()) / (a.std() + 1e-9)
    zE, zP, zR = z(E), z(P), z(R)
    # clarity matters most: the clone copies the room and the noise of whatever it hears
    Q = np.array([(c["clarity"] - 1) / 3.5 * 0.6 + c["prob"] * 0.2 + c["voice_match"] * 0.2 + 0.06 * c["whole"] for c in clips])
    for c, q in zip(clips, Q):
        c["quality"] = round(float(q), 3)
    rank = {
        "natural": Q - 0.15 * (np.abs(zE) + np.abs(zP) + np.abs(zR)),
        "calm": Q * 0.5 - (zE + zP + 0.6 * zR) / 3,
        "lively": Q * 0.5 + (zE + zP + 0.3 * zR) / 3,
    }
    saved = {}
    for i, c in enumerate(clips):
        name = f"{i:03d}.wav"
        write_wav(out / "clips" / name, normalize(fade(c["audio"])))
        saved[i] = name

    # second pair of ears: a bigger Whisper re-listens to each clip before it goes into a reference
    log("Double-checking the best phrases for fillers")
    checker = whisper.load_model("small", device="cpu", download_root=str(DATA / "models" / "whisper"))
    verdict: dict[int, bool] = {}

    def clean(i: int) -> bool:
        if i not in verdict:
            c = clips[i]
            a16 = torchaudio_resample(c["audio"], SR, ASR_SR)
            r = checker.transcribe(a16, word_timestamps=True, initial_prompt=FILLER_PROMPT, fp16=False, language="en",
                                   condition_on_previous_text=False)
            ws = [w for seg in r["segments"] for w in seg.get("words", [])]
            names = [norm_word(w["word"]) for w in ws]
            bad = (any(n in FILLERS for n in names)
                   or any(w["word"].strip().endswith(("...", "…", "-")) for w in ws[:-1])
                   or any(a == b and len(a) <= 4 for a, b in zip(names, names[1:]))
                   or any(b["start"] - a["end"] > 0.6 for a, b in zip(ws, ws[1:]))
                   or len(ws) < 0.6 * len(c["text"].split()))
            verdict[i] = not bad
            if bad:
                drop("filler or stumble caught on re-check")
            else:
                c["text"] = r["text"].strip() or c["text"]   # the bigger model's text is more accurate
        return verdict[i]

    model = model_getter() if model_getter else None
    def choose(score):
        order = np.argsort(-score)
        pick, per_src, total = [], {}, 0.0
        for i in order:
            c = clips[i]
            if per_src.get(c["src"], 0) >= 3 and len(set(x["src"] for x in clips)) > 3:
                continue
            if total + c["dur"] > TARGET_SEC + 4:
                continue
            if not clean(int(i)):
                continue
            pick.append(int(i))
            per_src[c["src"]] = per_src.get(c["src"], 0) + 1
            total += c["dur"]
            if total >= TARGET_SEC:
                break
        return pick, total

    def assemble(pick):
        gap = np.zeros(int(SR * 0.25), dtype=np.float32)
        parts, spans, t = [], [], 0.0
        for i in pick:
            a = normalize(fade(clips[i]["audio"]))   # level each clip, so no part is quieter
            spans.append((t, t + len(a) / SR, i))
            parts += [a, gap]
            t += (len(a) + len(gap)) / SR
        return np.concatenate(parts[:-1]), spans

    def flagged(ref, spans):
        """Listen to the whole reference with both models; return clips that hold a filler, stumble or trail-off."""
        bad = set()
        a16 = torchaudio_resample(ref, SR, ASR_SR)
        for mdl in (asr_check, checker):
            r = mdl.transcribe(a16, word_timestamps=True, initial_prompt=FILLER_PROMPT, fp16=False, language="en",
                               condition_on_previous_text=False)
            ws = [w for seg in r["segments"] for w in seg.get("words", [])]
            for k, w in enumerate(ws):
                n = norm_word(w["word"])
                if n in FILLERS or (k < len(ws) - 1 and w["word"].strip().endswith(("...", "…"))):
                    mid = (w["start"] + w["end"]) / 2
                    hit = [i for a, b, i in spans if a - 0.3 <= mid <= b + 0.3]
                    bad.update(hit)
        return bad

    asr_check = whisper.load_model(asr_model, device="cpu", download_root=str(DATA / "models" / "whisper"))
    for style, score in rank.items():
        for attempt in range(5):
            pick, total = choose(score)
            if not pick:
                break
            ref, spans = assemble(pick)
            bad = flagged(ref, spans)
            if not bad:
                break
            for i in bad:
                verdict[i] = False
                drop("filler or stumble caught on re-check")
        else:
            log(f"{style}: some fillers may remain")
        if not pick or (total < MIN_STYLE_SEC and style != "natural"):
            log(f"Not enough material for a {style} style yet")
            continue
        # no denoiser here: tests showed it makes the clone sound less like you
        ref = normalize(ref)
        write_wav(out / f"ref_{style}.wav", ref)
        text = " ".join(clips[i]["text"] for i in pick)
        (out / f"ref_{style}.txt").write_text(text + "\n")
        report["styles"][style] = {"seconds": round(len(ref) / SR, 1), "clips": [saved[i] for i in pick],
                                   "about": STYLES[style]}
        if model is not None:
            log(f"Making the {style} voice")
            from pocket_tts import export_model_state
            st = model.get_state_for_audio_prompt(str(out / f"ref_{style}.wav"))
            export_model_state(st, str(out / f"voice_{style}.safetensors"))
            (out / "voice_model.txt").write_text(POCKET_MODEL + "\n")

    manifest = [{"file": saved[i], "source": c["src"], "from_sec": c["start"], "to_sec": c["end"], "seconds": c["dur"],
                 "text": c["text"], "quality": c["quality"], "clarity": c["clarity"], "voice_match": c["voice_match"],
                 "loudness_db": round(c["rms_db"], 1), "pitch_hz": round(c["f0"]), "pitch_movement": round(c["f0_var"], 2),
                 "words_per_sec": round(c["wps"], 2)} for i, c in enumerate(clips)]
    (out / "clips.json").write_text(json.dumps(manifest, indent=1))
    report.update(clips=len(clips), clean_seconds=round(sum(c["dur"] for c in clips), 1),
                  build_seconds=round(time.time() - t0), finished=dt.datetime.now().isoformat(timespec="seconds"))
    (out / "report.json").write_text(json.dumps(report, indent=1))
    (out / "README.txt").write_text(README)
    cur = DATA / "builds" / "current"
    if cur.is_symlink() or cur.exists():
        cur.unlink()
    cur.symlink_to(out.name)
    log(f"Done: {len(clips)} clean phrases, {report['clean_seconds']:.0f} s of speech")
    return out


README = """Your voice clone
================

ref_<style>.wav     Clean reference recording of you (about 20 s) for each style.
ref_<style>.txt     What you say in that recording. Some models (Qwen3-TTS Base, F5-TTS) want this.
voice_<style>.safetensors
                    Ready-made Pocket TTS voice. Loads instantly. Made for the model named in
                    voice_model.txt (english_drifting_26-09), so pass that as the language.
clips/ + clips.json Every clean phrase found, with its text and scores. Use them to make your own reference.

Pocket TTS (CPU, any Mac or PC):
    pip install pocket-tts
    pocket-tts generate --language english_drifting_26-09 --voice voice_natural.safetensors --text "Hello, this is me."
  or in Python:
    from pocket_tts import TTSModel
    m = TTSModel.load_model(language="english_drifting_26-09")
    v = m.get_state_for_audio_prompt("voice_natural.safetensors")
    audio = m.generate_audio(v, "Hello, this is me.")

Any other cloning model (Qwen3-TTS Base, Chatterbox, OmniVoice, F5-TTS, ElevenLabs, ...):
    give it ref_natural.wav as the reference audio (and ref_natural.txt as its text if asked).

Keep this private. Anyone with these files can make audio in your voice.
"""

if __name__ == "__main__":
    import sys
    m = None
    if "--no-pocket" not in sys.argv:
        from pocket_tts import TTSModel
        m = TTSModel.load_model(language=POCKET_MODEL)
        m = m if m.has_voice_cloning else None
    build(model_getter=lambda: m, after_only="--all" not in sys.argv)
