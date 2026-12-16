"""Run a synthetic, amplitude-modulated A440 through the real ALSA graph."""

import os
from pathlib import Path
import tempfile
import subprocess
import numpy as np

with tempfile.TemporaryDirectory() as d:
    raw = Path(d) / "result.raw"
    text = Path(__file__).with_name("alsa.conf").read_text()
    text = text.replace("/usr/lib/ladspa", os.getenv("TEST_LADSPA", "/usr/lib/ladspa"))
    text = text.replace("plug:pulse", "plug:record")
    conf = Path(d) / "alsa.conf"
    conf.write_text(
        text
        + f'pcm.record {{ type file slave.pcm "null" file "{raw}" format "raw" }}\n'
    )
    rate = 48000
    t = np.arange(rate * 8) / rate
    signal = np.sin(2 * np.pi * 440 * t) * (0.5 + 0.35 * np.cos(2 * np.pi * 2 * t))
    data = np.repeat((16000 * signal).astype("<i2"), 2)
    subprocess.run(
        ["aplay", "-D", "ai432", "-r48000", "-c2", "-f", "S16_LE", "-t", "raw"],
        input=data.tobytes(),
        env={**os.environ, "ALSA_CONFIG_PATH": str(conf)},
        check=True,
    )
    for samples in np.fromfile(raw, dtype="<f4").reshape(-1, 2)[rate : 7 * rate].T:
        pitch = np.argmax(abs(np.fft.rfft(samples))) / 6
        energy = np.abs(samples).reshape(-1, 480).mean(axis=1)
        bpm = 10 * (1 + np.argmax(abs(np.fft.rfft(energy))[1:]))
        print(pitch, "Hz", bpm, "BPM")
        if abs(pitch - 432) > 0.25 or bpm != 120:
            raise SystemExit(1)
