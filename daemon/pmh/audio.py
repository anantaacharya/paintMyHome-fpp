"""Local song analysis: tempo, beats, downbeats, sections, energy envelopes.

Runs on the FPP itself (numpy + ffmpeg); no network and no AI needed.
The result drives the real-time show and is the (small) input the AI sees.
"""

from __future__ import annotations

import base64
import subprocess

SR = 22050
HOP = 512
NFFT = 2048
ENV_FPS = 20  # stored envelope rate


class AnalysisError(Exception):
    pass


def decode(path: str, max_seconds: int, ffmpeg: str = "ffmpeg"):
    """Decode any audio file to mono float32 at SR using ffmpeg."""
    import numpy as np

    cmd = [ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error", "-i", path, "-t", str(max_seconds),
           "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-acodec", "pcm_s16le", "pipe:1"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise AnalysisError(f"could not decode audio: {e}") from e
    if out.returncode != 0 or len(out.stdout) < SR * 2 * 5:
        raise AnalysisError("could not decode audio (is it a real song of at least 5 seconds?)")
    return np.frombuffer(out.stdout, dtype="<i2").astype(np.float32) / 32768.0


def _stft_mag(y):
    import numpy as np

    n = 1 + (len(y) - NFFT) // HOP
    win = np.hanning(NFFT).astype(np.float32)
    frames = np.lib.stride_tricks.as_strided(y, shape=(n, NFFT), strides=(y.strides[0] * HOP, y.strides[0]))
    out = np.empty((n, NFFT // 2 + 1), dtype=np.float32)
    for s in range(0, n, 2048):  # chunked to keep memory low on a Pi
        out[s:s + 2048] = np.abs(np.fft.rfft(frames[s:s + 2048] * win, axis=1))
    return out


def _norm(x):
    import numpy as np

    lo, hi = np.percentile(x, 5), np.percentile(x, 98)
    return np.clip((x - lo) / (hi - lo + 1e-9), 0, 1)


def _tempo(onset, fps):
    """Global tempo (BPM) from the autocorrelation of the onset envelope."""
    import numpy as np

    o = onset - onset.mean()
    ac = np.correlate(o, o, mode="full")[len(o) - 1:]
    bpms = np.arange(60, 200.5, 0.5)
    lags = fps * 60.0 / bpms
    vals = np.interp(lags, np.arange(len(ac)), ac)
    # gentle preference for 90-140 BPM (log-normal prior around 120)
    prior = np.exp(-0.5 * (np.log2(bpms / 120.0) / 0.9) ** 2)
    score = vals * prior
    # also reward a strong half-tempo lag (helps pick the right octave)
    half = np.interp(lags * 2, np.arange(len(ac)), ac)
    score = score + 0.5 * half * prior
    return float(bpms[int(np.argmax(score))])


def _beats(onset, fps, bpm, tightness=100.0):
    """Dynamic-programming beat tracker (Ellis 2007)."""
    import numpy as np

    period = fps * 60.0 / bpm
    n = len(onset)
    score = onset.astype(np.float64).copy()
    back = np.full(n, -1, dtype=np.int64)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    for i in range(n):
        a, b = max(0, i - hi), i - lo
        if b <= a:
            continue
        prev = np.arange(a, b)
        pen = -tightness * np.log((i - prev) / period) ** 2
        cand = score[prev] + pen
        k = int(np.argmax(cand))
        if cand[k] > 0:
            score[i] += cand[k]
            back[i] = prev[k]
    # start from the best score in the last period
    i = int(np.argmax(score[max(0, n - int(period)):])) + max(0, n - int(period))
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    return np.array(beats[::-1], dtype=np.float64) / fps


def _sections(feat, fps, min_len_s=8.0):
    """Section boundaries from a checkerboard novelty over a self-similarity matrix."""
    import numpy as np

    # 1 vector per second
    step = int(fps)
    m = len(feat) // step
    if m < 20:
        return [0.0]
    f = feat[: m * step].reshape(m, step, -1).mean(axis=1)
    f = (f - f.mean(0)) / (f.std(0) + 1e-9)
    f = f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-9)
    ssm = f @ f.T
    k = 8
    g = np.outer(np.r_[np.ones(k), -np.ones(k)], np.r_[np.ones(k), -np.ones(k)])
    nov = np.zeros(m)
    for i in range(k, m - k):
        nov[i] = (ssm[i - k:i + k, i - k:i + k] * g).sum()
    nov = np.maximum(nov, 0)
    bounds = [0.0]
    thresh = np.percentile(nov, 80)
    for i in np.argsort(-nov):
        if nov[i] < thresh:
            break
        if all(abs(i - b) >= min_len_s for b in bounds) and m - i >= min_len_s:
            bounds.append(float(i))
    return sorted(bounds)


def _b64(arr):
    import numpy as np

    return base64.b64encode((np.clip(arr, 0, 1) * 255).astype(np.uint8).tobytes()).decode()


def analyze(path: str, max_seconds: int = 600, ffmpeg: str = "ffmpeg") -> dict:
    import numpy as np

    y = decode(path, max_seconds, ffmpeg)
    duration = len(y) / SR
    S = _stft_mag(y)
    fps = SR / HOP
    freqs = np.fft.rfftfreq(NFFT, 1.0 / SR)

    def band(lo, hi):
        sel = (freqs >= lo) & (freqs < hi)
        return np.sqrt((S[:, sel] ** 2).mean(axis=1))

    bass, mid, high = band(20, 150), band(150, 2000), band(2000, 9000)
    logS = np.log1p(100 * S)
    flux = np.maximum(np.diff(logS, axis=0, prepend=logS[:1]), 0).sum(axis=1)
    onset = _norm(flux)
    rms = np.sqrt((S ** 2).mean(axis=1))
    centroid = (S * freqs).sum(axis=1) / (S.sum(axis=1) + 1e-9)

    bpm = _tempo(onset, fps)
    beats = _beats(onset, fps, bpm)
    if len(beats) >= 8:
        bpm = float(60.0 / np.median(np.diff(beats)))

    # downbeats: in 4/4, the phase whose beats carry the most bass
    nb = _norm(bass)
    bi = np.clip((beats * fps).astype(int), 0, len(nb) - 1)
    phase = int(np.argmax([nb[bi[p::4]].mean() if len(bi[p::4]) else 0 for p in range(4)]))
    downbeats = beats[phase::4]

    feat = np.stack([_norm(bass), _norm(mid), _norm(high), _norm(rms), _norm(centroid)], axis=1)
    bounds = _sections(feat, fps)
    # snap to the nearest downbeat, keep sections >= 6 s
    snapped = [0.0]
    for b in bounds[1:]:
        d = float(downbeats[np.argmin(np.abs(downbeats - b))]) if len(downbeats) else b
        if d - snapped[-1] >= 6 and duration - d >= 6:
            snapped.append(d)
    edges = snapped + [duration]
    energy = _norm(rms)
    sec_feats, sections = [], []
    for s, e in zip(edges[:-1], edges[1:]):
        a, b = int(s * fps), max(int(e * fps), int(s * fps) + 1)
        en = float(energy[a:b].mean())
        sec_feats.append(feat[a:b].mean(axis=0))
        sections.append({"start": round(s, 2), "end": round(e, 2), "energy": round(en, 3)})
    # label repeats (A, B, C...) by feature similarity; energy level by tercile
    labels, protos = [], []
    for v in sec_feats:
        v = v / (np.linalg.norm(v) + 1e-9)
        for li, p in enumerate(protos):
            if float(v @ p) > 0.985:
                labels.append(li)
                break
        else:
            protos.append(v)
            labels.append(len(protos) - 1)
    ens = sorted(s["energy"] for s in sections)
    lo_t = ens[len(ens) // 3] if ens else 0
    hi_t = ens[(2 * len(ens)) // 3] if ens else 0
    flat = not ens or ens[-1] < 1.3 * ens[0] + 0.02  # little dynamic range: call it all "mid"
    for s, li in zip(sections, labels):
        s["label"] = chr(ord("A") + min(li, 25))
        if flat:
            s["level"] = "mid"
        elif s["energy"] <= lo_t:
            s["level"] = "low"
        elif s["energy"] >= hi_t:
            s["level"] = "high"
        else:
            s["level"] = "mid"

    # envelopes at ENV_FPS for the real-time show
    t_env = np.arange(0, duration, 1.0 / ENV_FPS)
    t_src = np.arange(len(S)) / fps

    def env(x):
        return _b64(np.interp(t_env, t_src, x))

    return {
        "version": 1,
        "duration": round(duration, 2),
        "bpm": round(bpm, 1),
        "beats": [round(float(b), 3) for b in beats],
        "downbeats": [round(float(b), 3) for b in downbeats],
        "sections": sections,
        "env_fps": ENV_FPS,
        "env": {"bass": env(_norm(bass)), "mid": env(_norm(mid)), "high": env(_norm(high)),
                "energy": env(energy), "onset": env(onset)},
    }
