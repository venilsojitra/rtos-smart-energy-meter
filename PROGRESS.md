# Project Progress — ESP32 FreeRTOS Smart Energy Meter

- [x] Phase 1 — Firmware & Config Verification
  - Verified `wokwi.toml` uses forward-slash paths: `"build/rtos-smart-energy-meter.ino.bin"` and `"build/rtos-smart-energy-meter.ino.elf"`.
  - Added `computeHarmonicRms()` DFT extraction for `h1`, `h3`, `h5`, `h7` (RMS Amps) in `rtos-smart-energy-meter.ino` and included them in Serial JSON telemetry.
  - Added non-blocking buffered Serial command parser supporting `MODE 0`–`MODE 3` alongside `RESET`.
  - Clamped floating-point `thd_i` noise (`< 0.1%`) to `0.00`.
  - Compiled cleanly via `arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir .\build .` (exit 0; 336098 bytes flash / 25%, 22140 bytes RAM / 6%).

- [x] Phase 2 — Python Dashboard & Realistic Multi-Mode Test Output
  - Upgraded `python_dashboard/pq_monitor.py` with backward-compatible `uptime_ms`, `h1`, `h3`, `h5`, `h7` support, 4-panel figure (Vrms, Irms + TRIP markers, dual-axis PF & THD%, Harmonic Spectrum bar chart from peak-THD frame), shaded mode bands, latched-trip hold annotation, integer x-ticks, and `--no-show`.
  - Created 24-frame `logs/sample_serial_capture.txt` covering `NORMAL -> LOW_PF -> HARMONIC -> SAG+OC -> NORMAL (trip latched) -> RESET -> NORMAL`.
  - Verified with `& D:\Software\Python\python.exe python_dashboard\pq_monitor.py --input logs\sample_serial_capture.txt --csv logs\sample_pq_telemetry.csv --png logs\pq_summary.png --no-show` (exit 0; 24 frames, 8 warns, 8 trips; `sample_pq_telemetry.csv` 2,329 B, `pq_summary.png` 185,342 B).

- [x] Phase 3 — GitHub Documentation & Release Packaging
  - Created/updated `.gitignore` (ignores `build/`, `.venv/`, `__pycache__/`, `serial_sample.txt`, temporary CSVs; keeps `logs/pq_summary.png`, `logs/sample_pq_telemetry.csv`, and `logs/sample_serial_capture.txt`).
  - Wrote recruiter-ready `README.md` (overview, FreeRTOS ASCII architecture, pin map, DSP/THD formulas, Serial commands, build/run commands, embedded `logs/pq_summary.png`, honest Limitations).
  - Created `docs/test_cases.md` documenting all 6 scenarios (TC-01 through TC-06) with expected vs. verified outcomes.
  - Ran `git status` and prepared final `git add / commit / push` commands (no force-push).
