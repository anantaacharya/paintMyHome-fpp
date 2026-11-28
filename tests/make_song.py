"""Write a synthetic test song (wav): kick drum at a given BPM with quiet/loud sections."""
import sys
import wave

import numpy as np


def make(path, bpm=120.0, sr=22050, layout=(("quiet", 20), ("loud", 30), ("quiet", 15), ("loud", 25))):
    parts = []
    t0 = 0.0
    beat = 60.0 / bpm
    rng = np.random.default_rng(1)
    for kind, secs in layout:
        n = int(secs * sr)
        t = np.arange(n) / sr + t0
        y = 0.05 * np.sin(2 * np.pi * 220 * t)  # pad
        ph = (t % beat)
        kick = np.exp(-ph * 30) * np.sin(2 * np.pi * 60 * ph)
        if kind == "loud":
            y += 0.7 * kick
            hat_ph = (t + beat / 2) % beat
            y += 0.15 * rng.standard_normal(n) * np.exp(-hat_ph * 80)
            y += 0.1 * np.sin(2 * np.pi * 440 * t)
        else:
            y += 0.2 * kick
        parts.append(y)
        t0 += secs
    y = np.concatenate(parts)
    pcm = (np.clip(y, -1, 1) * 32000).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    make(sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 120.0)
