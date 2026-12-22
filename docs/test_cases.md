# Test Cases — ESP32 FreeRTOS Smart Energy Meter

All scenarios correspond to the firmware logic in `rtos-smart-energy-meter.ino` and the 24-frame verification capture in `logs/sample_serial_capture.txt` processed by `python_dashboard/pq_monitor.py`.

| ID | Scenario | Trigger | Expected Outcome | Verified Outcome | Status |
|---|---|---|---|---|---|
| TC-01 | **Normal Operation** | `MODE 0` (Frames 1–4) | `Vrms ≈ 230 V`, `Irms ≈ 5.0 A`, `PF ≈ 0.98`, `THD_I = 0.00%` (noise `< 0.1%` clamped), `warn = 0`, `trip = 0`, Green LED ON, LCD shows `OK` | `vrms = 230.00`, `irms = 5.00`, `pf = 0.980`, `thd = 0.00`, `h1 = 5.00`, `h3/h5/h7 = 0.00`, `warn = 0`, `trip = 0` | Pass |
| TC-02 | **Low Power Factor Warning** | `MODE 1` (Frames 5–8) | `Vrms ≈ 230 V`, `Irms ≈ 8.0 A`, `PF ≈ 0.72` (`< 0.85`), `THD_I = 0.00%`, `warn = 1`, `trip = 0`, Yellow LED ON, 1 kHz beep, LCD shows `WRN` | `vrms = 230.00`, `irms = 8.00`, `pf = 0.718`, `thd = 0.00`, `warn = 1`, `trip = 0` | Pass |
| TC-03 | **Current Harmonics Warning** | `MODE 2` (Frames 9–12) | 30% 3rd & 18% 5th harmonics injected; `h1 ≈ 6.00 A`, `h3 ≈ 1.80 A`, `h5 ≈ 1.08 A`, `h7 ≈ 0.00 A`, `THD_I ≈ 34.99%` (`> 15%`), `warn = 1`, `trip = 0` | `irms = 6.36`, `pf = 0.925`, `thd = 34.99`, `h1 = 6.00`, `h3 = 1.80`, `h5 = 1.08`, `h7 = 0.00`, `warn = 1`, `trip = 0`; bar chart in `logs/pq_summary.png` reflects peak-THD frame | Pass |
| TC-04 | **Voltage Sag + Overcurrent Trip** | `MODE 3` (Frames 13–16) | `Vrms = 185 V` (`<= 200 V`) and `Irms = 14 A` (`>= 12 A`); `trip = 1`, `warn = 0`, Red LED ON, 2 kHz continuous buzzer, LCD shows `TRP` | `vrms = 185.00`, `irms = 14.00`, `pf = 0.900`, `thd = 0.00`, `trip = 1`, `warn = 0` | Pass |
| TC-05 | **Trip Latch Persistence** | `MODE 0` after `SAG+OC` (Frames 17–20) | Electrical values return to normal (`230 V`, `5 A`, `PF = 0.98`), but `trip` **remains latched (`1`)** until explicit reset | `vrms = 230.00`, `irms = 5.00`, `pf = 0.980`, `trip = 1`, `warn = 0`; annotated as *"Trip latched until RESET"* in `logs/pq_summary.png` | Pass |
| TC-06 | **Serial RESET Recovery** | `RESET` command (Frames 21–24) | Non-blocking Serial parser clears `tripLatched`; `trip = 0`, `warn = 0`, Green LED ON, LCD returns to `OK`; parser ignores non-JSON `RESET`/`MODE` lines | `trip = 0`, `warn = 0` immediately on Frame 21; dashboard parsed 24 valid JSON frames (`Warns: 8`, `Trips: 8`) | Pass |

## Verification Commands

- **Firmware build:** `arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir .\build .` → Exit `0` (`336,098` bytes flash / 25%, `22,140` bytes RAM / 6%).
- **Dashboard run:** `& D:\Software\Python\python.exe python_dashboard\pq_monitor.py --input logs\sample_serial_capture.txt --csv logs\sample_pq_telemetry.csv --png logs\pq_summary.png --no-show` → Exit `0` (`sample_pq_telemetry.csv` and `pq_summary.png` generated).
