# Captured audio reference check

`audio_proof.py` checks whether an owner-provided reference track appears in a captured PCM mix at a consistent speed. It does not test speakers, device routing, microphone input, or the rest of the mix.

## Inputs and command

The reference must be one self-contained `.wav`, `.flac` or `.mp3` file. The checker forces the matching [FFmpeg input demuxer](https://ffmpeg.org/ffmpeg.html) and allows only the local [`file` protocol](https://ffmpeg.org/ffmpeg-protocols.html), so [concat manifests](https://ffmpeg.org/ffmpeg-formats.html#concat-1) cannot pull in an unhashed companion file. The capture must be **raw little-endian 32-bit float PCM**; raw audio has no header, so its sample rate and channel count are mandatory. Provide at least three increasing capture times in seconds, each inside a passage where the reference should be audible:

```powershell
python -B tools/audio_proof.py `
  --reference C:\path\to\reference.wav `
  --capture C:\path\to\mix.f32 `
  --capture-format f32le --capture-rate 48000 --capture-channels 2 `
  --window-start 30 --window-start 40 --window-start 50
```

The command writes JSON to stdout and returns 0 for a match, 1 when the content or timing gates fail, and 2 for invalid input or missing tools. No files are changed. The JSON includes input SHA-256 hashes, per-window correlation and source offset, a fitted timing slope in parts per million, and the exact thresholds used. Paths are resolved once and both files are hashed before and after decoding; a changed hash fails the receipt. The check assumes files do not change and then revert between those reads. FFmpeg and NumPy are required when running the checker. SciPy is optional; it accelerates FFT correlation when available. Module import and default unittest discovery do not require either NumPy or SciPy.

The default analysis rate is 8 kHz, with FFmpeg converting both inputs to mono. Every six-second window must reach correlation 0.65 and RMS 0.0001; the fitted timing slope must stay within 1,500 ppm of real time and each offset within 100 ms of the fit. The windows must not overlap after rounding to samples. Use `--min-correlation`, `--max-drift-ppm`, `--max-residual-ms`, `--window-seconds`, and `--min-rms` to set explicit gates for a particular mix. The slope is an estimate from matched content windows; layered effects and resampling can move a best-match offset. Inspect the individual windows, and do not interpret the fitted slope as a calibrated device clock measurement.

The checker uses valid FFT cross-correlation and normalizes each possible alignment by the local reference variance and the capture-window variance. It checks both correlation signs, so a polarity-inverted but otherwise matching track can pass. A distinct second source peak at least 4% of a window away fails when its correlation is within 0.05 of the best peak and at least the minimum required correlation. In both the capture and matched source passage, the loudest 20% of 50 ms frames may hold at most 60% of that window's energy; this rejects a brief common jingle surrounded by different material. These fixed ambiguity and concentration gates are intentionally conservative and may reject a real sparse or looping track. Silence, malformed frame lengths, unsupported raw formats, non-finite PCM, short references, out-of-range windows and too-long captures fail explicitly. It requires three non-overlapping windows so a single accidental alignment cannot satisfy the timing gate. Choose distinct passages and inspect the offsets; separate tracks sharing substantial content in all selected windows can still pass.

Run the synthetic controls with `python -B -m unittest tools.test_audio_proof -v`. They cover a noisy matching mix, an unrelated track, injected timing drift, repeated loops, pure tones, brief shared jingles, near silence, overlapping windows, the NumPy FFT fallback, raw-format rejection, and both ordinary and disguised concat-manifest rejection. The DSP method follows [SciPy's valid FFT correlation definition](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.correlate.html) and the [FFmpeg raw PCM format description](https://ffmpeg.org/ffmpeg-formats.html#Raw-PCM-muxers).
