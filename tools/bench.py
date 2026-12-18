"""Voice bench: render the same texts under different settings and score them, to compare by numbers.

usage: python tools/bench.py OUT_DIR config.json
config.json: [{"name":..., "model":"english", "ref":"path.wav|.safetensors", "temp":0.3, "lsd":1, "post":null}, ...]
Scores: sim = ECAPA match to your real voice (centroid of the clean clips), squim = PESQ/STOI/SI-SDR estimates
(no reference needed), wer = Whisper word error rate, rtf = render seconds / audio seconds.
"""
import json, re, sys, time
from pathlib import Path
import numpy as np, torch, torchaudio

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pipeline as P

TEXTS = [
    "I spent the morning cleaning up the server, and honestly it feels so much lighter now.",
    "So here is the plan for next week. We ship the small version first, then we listen to people.",
    "Can you believe it already works on my old laptop? That surprised me a lot.",
    "Okay, quick update. The tests passed, but I still want to check the numbers before we share anything.",
    "Sometimes the best thing you can do is slow down, take a walk, and come back with fresh eyes.",
]

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
CFG = json.loads(Path(sys.argv[2]).read_text())
log = lambda *a: print(*a, flush=True)

spk = P.Speaker(log)
cache = P.DATA / "bench_centroid.npy"   # your voice: average of the clean clips in the current build
if cache.exists():
    centroid = np.load(cache)
else:
    clips = sorted((P.DATA / "builds" / "current" / "clips").glob("*.wav"))
    E = np.stack([spk.embed(P.load(c)) for c in clips]); centroid = E.mean(0); centroid /= np.linalg.norm(centroid)
    np.save(cache, centroid)
squim = torchaudio.pipelines.SQUIM_OBJECTIVE.get_model()
import whisper
asr = whisper.load_model("base", download_root=str(P.DATA / "models" / "whisper"))


def words(s): return re.sub(r"[^a-z0-9' ]", " ", s.lower()).split()


def wer(ref, hyp):
    r, h = words(ref), words(hyp)
    d = np.arange(len(h) + 1)
    for i, rw in enumerate(r, 1):
        prev, d[0] = d.copy(), i
        for j, hw in enumerate(h, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (rw != hw))
    return d[len(h)] / max(1, len(r))


def score(x, text=None):
    x = x.astype(np.float32)
    w16 = torchaudio.functional.resample(torch.from_numpy(x)[None], P.SR, 16000)
    with torch.no_grad():
        stoi, pesq, sisdr = (float(v) for v in squim(w16[:, :16000 * 20]))
    s = {"sim": float(spk.embed(x) @ centroid), "pesq": pesq, "stoi": stoi, "sisdr": sisdr}
    if text:
        s["wer"] = wer(text, asr.transcribe(w16[0].numpy(), fp16=False, language="en")["text"])
    return s


def post(x, kind):
    if not kind:
        return x
    if kind == "nr":
        import noisereduce as nr
        return nr.reduce_noise(y=x, sr=P.SR, stationary=False, prop_decrease=0.6).astype(np.float32)
    raise ValueError(kind)


models, rows = {}, []
if any(c.get("name") == "_real" for c in CFG):
    for c in sorted((P.DATA / "builds" / "current").glob("ref_*.wav")):
        rows.append({"name": "real:" + c.stem, **score(P.load(c))})
        log(rows[-1])
for c in CFG:
    if c["name"] == "_real":
        continue
    from pocket_tts import TTSModel
    key = (c.get("model", "english"), c.get("temp", 0.3), c.get("lsd", 1), c.get("clamp"))
    if key not in models:
        models.clear()
        kw = {"language": key[0], "temp": key[1], "noise_clamp": key[3]}
        if key[2] != 1:
            kw["sampler_decode_steps"] = key[2]
        models[key] = TTSModel.load_model(**kw)
    m = models[key]
    st = m.get_state_for_audio_prompt(c["ref"], truncate=True)
    res = []
    for i, t in enumerate(TEXTS):
        t0 = time.time(); a = m.generate_audio(st, t).numpy(); took = time.time() - t0
        a = post(a, c.get("post"))
        P.write_wav(OUT / f"{c['name']}_{i}.wav", a)
        res.append({**score(a, t), "rtf": took / (len(a) / P.SR)})
    avg = {k: round(float(np.mean([r[k] for r in res])), 3) for k in res[0]}
    rows.append({"name": c["name"], **avg}); log(rows[-1])
(OUT / "results.json").write_text(json.dumps(rows, indent=1))
