"""Synthesize a gentle, clean, royalty-free warm ambient lo-fi pad loop as BGM fallback."""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "devlog" / "video" / "audio" / "ambient_bgm.wav"
SR = 48000
CHORD_DUR = 4.0  # seconds per chord
# Warm Cmaj7 -> Am9 -> Fmaj7 -> G6 progression (Hz)
CHORDS = [
    [130.81, 196.00, 246.94, 329.63, 392.00],  # Cmaj7
    [110.00, 164.81, 220.00, 261.63, 329.63],  # Am7
    [174.61, 220.00, 261.63, 329.63, 440.00],  # Fmaj7
    [196.00, 246.94, 293.66, 329.63, 392.00],  # G6
]


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    total_dur = CHORD_DUR * len(CHORDS)
    total_frames = int(total_dur * SR)
    frames = bytearray()
    for i in range(total_frames):
        t = i / SR
        c_idx = int(t // CHORD_DUR) % len(CHORDS)
        local_t = t % CHORD_DUR
        # Smooth crossfade envelope per chord (no clicks)
        env = 1.0
        if local_t < 0.35:
            env = math.sin((local_t / 0.35) * (math.pi / 2))
        elif local_t > CHORD_DUR - 0.35:
            env = math.sin(((CHORD_DUR - local_t) / 0.35) * (math.pi / 2))

        freqs = CHORDS[c_idx]
        # Subtle slow stereo chorus + warm fundamental + soft 2nd harmonic
        left = 0.0
        right = 0.0
        for k, f in enumerate(freqs):
            w = 0.28 if k == 0 else 0.16
            detune = 0.002 * (k - 2)
            l_sig = math.sin(2 * math.pi * f * t) + 0.15 * math.sin(4 * math.pi * f * t)
            r_sig = math.sin(2 * math.pi * f * (1.0 + detune) * t + 0.4) + 0.15 * math.sin(4 * math.pi * f * t)
            left += w * l_sig
            right += w * r_sig

        # Gentle breathing LFO
        lfo = 0.85 + 0.15 * math.sin(2 * math.pi * 0.25 * t)
        lv = max(-1.0, min(1.0, left * env * lfo * 0.45))
        rv = max(-1.0, min(1.0, right * env * lfo * 0.45))
        frames += struct.pack("<hh", int(lv * 32767), int(rv * 32767))

    with wave.open(str(OUT), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(bytes(frames))
    print(f"Synthesized {OUT.name}: {total_dur:.1f}s")


if __name__ == "__main__":
    main()
