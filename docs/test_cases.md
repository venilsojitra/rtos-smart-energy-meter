# Test Cases

Results below are verified against the 113-frame capture in `logs/serial_capture.txt` and parsed output in `logs/pq_telemetry.csv` (`uptime_ms` `1767` to `59378`).

| ID | Scenario | Frames (`uptime_ms`) | Expected Behavior | Measured (`logs/pq_telemetry.csv`) | Status |
|---|---|---|---|---|---|
| TC-01 | Normal operation (`MODE 0`) | F1-F8 (`1767`-`5365`) | `Vrms = 230 V`, `Irms = 5.0 A`, `PF ~ 0.98`, `THD_I = 0.00%` (`< 0.1%` clamped), `warn = 0`, `trip = 0` | `vrms = 230.0`, `irms = 5.0`, `p = 1127.1`, `q = 228.5`, `s = 1150.0`, `pf = 0.98`, `thd = 0.0`, `h1 = 5.0`, `h3/h5/h7 = 0.0`, `warn = 0`, `trip = 0` | Pass |
| TC-02 | Low power factor warning (`MODE 1`) | F9-F18 (`5879`-`10505`) | `Vrms = 230 V`, `Irms = 8.0 A`, `PF < 0.85`, `THD_I = 0.00%`, `warn = 1`, `trip = 0` | `vrms = 230.0`, `irms = 8.0`, `p = 1321.0`, `q = 1280.9`, `s = 1840.0`, `pf = 0.718`, `thd = 0.0`, `h1 = 8.0`, `h3/h5/h7 = 0.0`, `warn = 1`, `trip = 0` | Pass |
| TC-03 | Harmonic distortion warning (`MODE 2`) | F19-F28 (`11019`-`15654`) | `THD_I > 15%`, `warn = 1`, `trip = 0`; current firmware injects 30% `h3`, 18% `h5`, 8% `h7` | `vrms = 230.0`, `irms = 6.36`, `p = 1352.5`, `q = 555.2` (non-active power `N`), `s = 1462.0`, `pf = 0.925`, `thd = 34.99`, `h1 = 6.0`, `h3 = 1.8`, `h5 = 1.08`, `h7 = 0.0`, `warn = 1`, `trip = 0` | Pass (capture predates `h7 = 0.08f`) |
| TC-04 | Voltage sag + overcurrent trip (`MODE 3`) | F29-F37 (`16169`-`20285`) | `Vrms <= 200 V` and `Irms >= 12 A`, `trip = 1`, `warn = 0` | `vrms = 185.0`, `irms = 14.0`, `p = 2332.2`, `q = 1126.6`, `s = 2590.0`, `pf = 0.9`, `thd = 0.0`, `h1 = 14.0`, `h3/h5/h7 = 0.0`, `trip = 1`, `warn = 0` | Pass |
| TC-05 | Trip latch persistence after fault clears | F38-F113 (`20800`-`59378`) | After returning to `NORMAL`, `LOW_PF`, or `HARMONIC`, `trip` stays `1` and `warn` is suppressed (`0`) | Held `trip = 1`, `warn = 0` across all remaining segments: `NORMAL` (F38-F47, F77-F86), `LOW_PF` (F48-F57, F87-F95), `HARMONIC` (F58-F67, F96-F105), and `SAG+OC` (F68-F76, F106-F113) | Pass |
| TC-06 | Serial `RESET` latch recovery | Not in capture | Sending `RESET` in a non-faulted mode clears `tripLatched` (`trip = 0`); in a faulted mode it re-latches on the next cycle | No `RESET` command or post-trip `trip = 0` frame present in `logs/serial_capture.txt` | Pending |

## Notes

- **Re-capture needed for `h7` and `TC-06`:** The current firmware in `rtos-smart-energy-meter.ino` adds an 8% 7th harmonic (`h7 = 0.08f`, ~`0.48 A` at `6.0 A` fundamental) in `HARMONIC` mode, and implements the `RESET` command in `taskHMI`. The recorded `logs/serial_capture.txt` was captured prior to the `h7` addition and without sending `RESET`.
- **Verification commands:**

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir .\build .
python python_dashboard/pq_monitor.py --input logs/serial_capture.txt --csv logs/pq_telemetry.csv --png logs/pq_summary.png --no-show
```
