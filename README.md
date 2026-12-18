# Voice clone

Clone your own voice from recordings you already have, then type any text and hear it read in your voice.
It all runs on your own computer, on the CPU. No GPU, no cloud service, and no audio leaves the machine.

I built this as an experiment with my own voice notes. It works, it's fast, and it sounds a fair bit like me.
It doesn't sound exactly like me yet. [NOTES.md](NOTES.md) has what I measured and what I'd try next.

## What it does

1. **You add recordings.** Voice notes, phone memos, or a few minutes recorded in the browser. Any audio format.
2. **It finds your clean speech.** It transcribes each recording, cuts out "uh" and "um", stumbles, long pauses,
   noise and other people's voices, and keeps the clearest phrases.
3. **It builds your voice.** It puts together about 20 seconds of your best speech in three styles
   (Natural, Calm, Lively), and turns each one into a voice file.
4. **You type, it reads.** Pick a style, a delivery (Steady, Normal, Expressive) and a speed, then press Play.
   Long text plays sentence by sentence while the rest is being made. You can download what it read as a WAV.
5. **You can take the voice with you.** Download voice gives you a zip with the clean samples, their text and
   the voice files. They work with Pocket TTS anywhere, and with other cloning models.

Until you have built your own voice, a stock voice lets you try the reader.

## Quick start

You need Python 3.10 or newer and `ffmpeg`.

```bash
git clone https://github.com/alialfredji/voice-clone
cd voice-clone
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python server.py
```

Open http://localhost:8892. The first start downloads the models, roughly 1 GB.

**Unlock cloning (once).** Pocket TTS, the speech model, keeps its voice cloning weights behind a free
Hugging Face sign-up:

1. Sign in at https://huggingface.co/kyutai/pocket-tts and accept the terms.
2. Make a token with Read access at https://huggingface.co/settings/tokens.
3. In the app, tap **Unlock your voice** and paste the token. It is saved in `~/.cache/huggingface/token` on
   your computer and nowhere else.

Then go to **Recordings**, add a few minutes of your voice, open **Voice** and press **Build my voice**.
A build takes 5 to 20 minutes on a laptop CPU.

**Intel Macs.** PyTorch no longer ships pip wheels for Intel Macs. Use conda-forge instead:

```bash
curl -sL https://micro.mamba.pm/api/micromamba/osx-64/latest | tar -xj bin/micromamba
MAMBA_ROOT_PREFIX=$PWD/.mamba bin/micromamba create -y -p $PWD/.venv -c conda-forge \
  python=3.12 pytorch torchaudio numpy scipy ffmpeg pip sentencepiece numba
.venv/bin/pip install -r requirements.txt
```

## Recordings that work best

- **Quiet room, phone close to your mouth.** The clone copies the room and the background noise it hears.
- **Only you talking.** It drops other voices, but a recording of mostly you is better.
- **A few minutes is enough.** Talk normally for a bit, then read something with more energy.
- **Meetings in the mix?** Set `SKIP_BEFORE=16:30` (or any time) and a switch appears that skips recordings
  made earlier in the day.

## Settings

All optional, as environment variables.

| Variable | Default | What it does |
|---|---|---|
| `HOST`, `PORT` | `127.0.0.1`, `8892` | Where the app listens |
| `DATA_DIR` | `./data` | Recordings, builds and downloaded models |
| `ACCESS_KEY` or `KEY_FILE` | none | A key of 24+ characters. Required before you listen beyond localhost. Open `/?k=<key>` once, then a cookie keeps you signed in |
| `SKIP_BEFORE` | none | `HH:MM`. Offer to skip recordings made earlier in the day |
| `POCKET_MODEL` | `english_drifting_26-09` | Pocket TTS variant |
| `STOCK_VOICE` | `alba` | Built-in voice used before you have your own |

**Using it from your phone.** Put it behind something that gives you HTTPS (Cloudflare Tunnel, Tailscale
Serve, Caddy) and set `ACCESS_KEY`. Anyone who can open the app can make audio in your voice, so never put
it online without a key.

**Keeping it running on a Mac.** See [deploy/launchd.example.plist](deploy/launchd.example.plist).

## How a voice is built

`pipeline.py` does the work. You can also run it without the app: `python pipeline.py`.

1. **Rank recordings by clarity.** A speech quality estimate (torchaudio SQUIM) scores each one. Noisy ones are skipped.
2. **Transcribe.** Whisper (base) transcribes up to 3.5 minutes from the middle of each recording. A prompt full
   of fillers makes it write down "uh" and "um" instead of hiding them.
3. **Cut into phrases.** It splits at fillers, trail-offs, repeated words and long pauses, and shortens the
   pauses it keeps. It drops mumbled, clipped and noisy phrases.
4. **Keep only you.** Speaker embeddings (SpeechBrain ECAPA) find the main voice and drop phrases that don't match it.
5. **Pick each style.** About 20 seconds of the clearest phrases per style. Calm leans quieter, flatter and
   slower. Lively leans louder, with more pitch movement.
6. **Check again.** Whisper (small) listens to every chosen phrase and to the whole sample. Any phrase with a
   filler or stumble gets swapped out.
7. **Save.** `ref_<style>.wav` and its text, plus a Pocket TTS voice file `voice_<style>.safetensors`.

Builds go in `data/builds/<time>/`, and `data/builds/current` points at the newest.

## Using your voice elsewhere

The zip from **Download voice** works without this app:

```bash
pip install pocket-tts
pocket-tts generate --language english_drifting_26-09 --voice voice_natural.safetensors --text "Hello, this is me."
```

For other cloning models (Qwen3-TTS, Chatterbox, F5-TTS, OmniVoice and others), give them `ref_natural.wav`
as the reference audio and `ref_natural.txt` as its text.

## Limits

- **English only.** Pocket TTS also has French, German, Spanish, Italian, Portuguese and Dutch models
  (`POCKET_MODEL`), but the cleanup step assumes English.
- **It sounds like you, not exactly like you.** That comes from the size of the model. [NOTES.md](NOTES.md) covers it.
- **One sentence at a time.** It doesn't plan intonation across a whole paragraph.

## Only clone voices you have the right to

Use your own voice, or a voice whose owner said yes. Keep the zip private. Anyone with it can make audio
that sounds like you.

## Built with

[Pocket TTS](https://github.com/kyutai-labs/pocket-tts) by Kyutai for speech,
[Whisper](https://github.com/openai/whisper) for transcription,
[SpeechBrain](https://speechbrain.github.io) for speaker matching, and
[torchaudio](https://pytorch.org/audio) SQUIM for clarity scores. Each has its own license and model terms.
The interface follows a small design kit of mine (`web/tokens.css`, `web/kit.css`, `web/kit.js`).

## Layout

```
server.py          the app: API, voice model, build jobs
pipeline.py        recordings in, clean voice samples out
web/               the page (plain HTML, CSS and JS, no build step)
tools/bench.py     compare settings by numbers: voice match, clarity, misread words, speed
tools/receiver.py  localhost inbox: a browser tab or script can drop audio into data/inbox
deploy/            example launchd service for macOS
NOTES.md           what I measured, and what to try next
```

MIT license for the code in this repo.
