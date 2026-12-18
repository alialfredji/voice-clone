# Notes

What I tested while building this, and what I would try to make the clone sound more like me.
All numbers come from an Intel i5 MacBook (2020, 16 GB), CPU only, December 2026.

## How I measured

`tools/bench.py` makes the same five sentences with each setting and scores them:

- **Voice match**: speaker embeddings (ECAPA) of the made audio compared with the average of my real clean
  clips. My real clips score about 0.72 on the same test. Higher is closer to me.
- **Clarity**: a speech quality estimate (SQUIM PESQ), 1 is awful and 4.5 is studio quality.
- **Misread words**: Whisper transcribes the result and counts words that differ from the text.
- **Speed**: seconds to make one second of audio.

Five sentences is a small test. Voice match moves by about ±0.03 between runs with the same settings.

## What I found

| Change | Result |
|---|---|
| Pick clips by clarity score instead of a simple loudness check | Reference sample clarity went from 1.3 to 3.3. My 10 cleanest recordings had been skipped before. Clearly better |
| Pocket TTS "drifting" model instead of the default | About 1 misread word in 100, against 5 in 100. Same speed and clarity. Now the default |
| Denoise the samples before cloning (Facebook denoiser) | Cleaner, but voice match fell to between 0.53 and 0.58, from about 0.65. Left out. Demucs barely changed the audio |
| Bigger Pocket TTS models (24 layers) | 3 times slower, no closer to my voice |
| More or less randomness (temperature 0.15 to 0.55) | No real change in voice match. Kept as the Delivery setting, because it changes how lively it sounds |
| More sampling steps | Slightly clearer, 35 % slower. Not worth it |
| Qwen3-TTS 0.6B Base instead of Pocket TTS | Same voice match (0.66), but 80 seconds to make 6 seconds of audio. Too slow for this laptop |

The best settings all landed between 0.64 and 0.67 for voice match. That looks like the limit of copying a voice
from 20 seconds of samples with a 100M model. Better samples help a little. A different approach would
help more.

## What to try next

1. **Record 2 to 3 minutes in a quiet room.** Phone close, read something aloud, then a bit more lively.
   Use the Record button, then Rebuild. My voice notes are casual and noisy, so this is the cheapest win.
   It needs me, and it takes 5 minutes.
2. **Fine-tune Pocket TTS on my own clean speech.** About 8 minutes of clean phrases already come out of
   the build (`data/builds/current/clips`). Training the model on them, instead of only showing it a
   20 second sample, is the real fix for "sounds like me but not quite". Pocket TTS can load training
   checkpoints, but training on this CPU would take hours to days. A rented GPU for an hour is more realistic.
   Needs a decision on cost and time.
3. **Try Chatterbox Turbo** (350M, Resemble AI). It's made for expressive English cloning. It needs a newer
   PyTorch setup than this Intel Mac makes easy, so test it on an Apple Silicon Mac or a GPU box first.
   Compare it with `tools/bench.py` and by ear.

Smaller things:

- Let me pick the sample clips by hand in the app (the best phrases are already listed).
- Read numbers, dates and money the way I say them before they go to the model.
- Swedish: Pocket TTS has no Swedish model, so this needs a different speech model.
