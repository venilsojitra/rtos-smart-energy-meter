# ESP32 FreeRTOS Smart Energy Meter & Power Quality Analyzer

A dual-core **ESP32 FreeRTOS** smart energy meter and power quality analyzer that synthesizes 50 Hz Indian grid waveforms, performs cycle-by-cycle RMS/power/power-factor and **single-bin DFT harmonic analysis (`h1`, `h3`, `h5`, `h7`, `THD_I`)**, enforces **latched overcurrent/sag protection**, and streams JSON telemetry to a Python/Matplotlib dashboard.

![Power Quality Telemetry Summary](logs/pq_summary.png)

---

## Features

- **Dual-Core FreeRTOS Architecture:** Deterministic separation between high-priority waveform sampling/DSP (Core 1) and HMI/telemetry (Core 0).
- **Power Quality DSP Engine:** Computes `Vrms`, `Irms`, Active Power (`P`), Apparent Power (`S`), Reactive Power (`Q`), Power Factor (`PF`), harmonic RMS magnitudes (`h1`, `h3`, `h5`, `h7`), and Total Harmonic Distortion (`THD_I`).
- **Protection Logic with Latching:**
  - **Warning (`warn = 1`):** `PF < 0.85` or `THD_I > 15%` (when not tripped).
  - **Trip (`trip = 1`, latched):** `Irms >= 12.0 A` or `Vrms <= 200.0 V`. Remains latched even after the fault clears until an explicit `RESET` command.
- **Deterministic Fault Testing:** Cycle modes via the **GPIO 25** push button or non-blocking Serial commands (`MODE 0`–`MODE 3`, `RESET`).
- **Python Telemetry Dashboard:** Parses JSON streams (ignoring command echoes/noise), exports CSV logs, and renders a 4-panel summary plot including shaded mode bands, latched-trip annotation, and peak-THD harmonic spectrum.

---

## FreeRTOS Architecture

```text
+-------------------------------------------------------------------+
|                        ESP32 Dual-Core SoC                        |
|                                                                   |
|  Core 1 (Real-Time DSP)               Core 0 (HMI & Comms)        |
|  +---------------------------+        +------------------------+  |
|  | Task 1: Sampler (Prio 3)  |        | Task 3: HMI (Prio 1)   |  |
|  | 50 Hz, 64 samples/cycle   |        | - GPIO 25 button       |  |
|  | Modes: NORMAL, LOW_PF,    |        | - Serial cmd parser    |  |
|  |        HARMONIC, SAG+OC   |        | - Latched trip logic   |  |
|  +-------------+-------------+        | - 16x2 I2C LCD (0x27)  |  |
|                |                      | - LEDs & Buzzer        |  |
|                v xQueueOverwrite      | - Serial JSON (115200) |  |
|         [ frameQueue (1) ]            +-----------+------------+  |
|                |                                  ^               |
|                v xQueueReceive                    |               |
|  +---------------------------+                    |               |
|  | Task 2: DSP (Prio 2)      |---- latestMetrics -+               |
|  | RMS, P, Q, S, PF          |    (metricsMutex)                  |
|  | Single-bin DFT: h1,h3,h5, |                                    |
|  | h7, THD_I (<0.1% clamped) |                                    |
|  +---------------------------+                                    |
+-------------------------------------------------------------------+
                                   |
                                   v Serial JSON (115200 baud)
                  +----------------------------------+
                  |  python_dashboard/pq_monitor.py  |
                  |  -> logs/pq_telemetry.csv        |
                  |  -> logs/pq_summary.png (4-panel)|
                  +----------------------------------+
```

---

## ESP32 Pin Map

| Peripheral | GPIO | Direction / Bus | Function |
|---|---|---|---|
| Green LED | `GPIO 2` | Output | `NORMAL` status indicator |
| Yellow LED | `GPIO 18` | Output | `WARN` (`PF < 0.85` or `THD_I > 15%`) |
| Red LED | `GPIO 19` | Output | `TRIP` (active or latched fault) |
| Buzzer | `GPIO 4` | Output (`tone`) | 1 kHz beep on `WARN`, 2 kHz continuous on `TRIP` |
| I2C LCD SDA | `GPIO 21` | I2C (`0x27`) | 16x2 character display data |
| I2C LCD SCL | `GPIO 22` | I2C (`0x27`) | 16x2 character display clock |
| Fault Sim Button | `GPIO 25` | `INPUT_PULLUP` | Cycles simulation modes (`0 → 1 → 2 → 3 → 0`) |

---

## DSP & Power Quality Formulas

Over one 50 Hz cycle with $N = 64$ samples:

$$V_{\text{rms}} = \sqrt{\frac{1}{N}\sum_{n=0}^{N-1} v[n]^2}, \qquad I_{\text{rms}} = \sqrt{\frac{1}{N}\sum_{n=0}^{N-1} i[n]^2}$$

$$P = \frac{1}{N}\sum_{n=0}^{N-1} v[n]i[n], \qquad S = V_{\text{rms}} I_{\text{rms}}, \qquad Q = \sqrt{\max(0, S^2 - P^2)}, \qquad \text{PF} = \frac{P}{S}$$

For harmonic order $k \in \{1, 3, 5, 7\}$, the single-bin DFT RMS current magnitude is:

$$X_k = \sum_{n=0}^{N-1} i[n]\left(\cos\frac{2\pi k n}{N} - j\sin\frac{2\pi k n}{N}\right), \qquad I_{k,\text{rms}} = \frac{2}{N\sqrt{2}} |X_k|$$

$$\text{THD}_I (\%) = 100 \times \frac{\sqrt{I_{\text{rms}}^2 - I_{1,\text{rms}}^2}}{I_{1,\text{rms}}}$$

Floating-point noise with $\text{THD}_I < 0.1\%$ is clamped to `0.00%`.

---

## Serial Command Reference

Baud rate: `115200` (newline-terminated, case-insensitive, non-blocking parser):

| Command | Action |
|---|---|
| `MODE 0` | Switch to `NORMAL` (230 V, 5 A, PF ≈ 0.98) |
| `MODE 1` | Switch to `LOW_PF` (230 V, 8 A, PF ≈ 0.72 → `WARN`) |
| `MODE 2` | Switch to `HARMONIC` (230 V, 6 A + 30% h3 + 18% h5 → `WARN`) |
| `MODE 3` | Switch to `SAG+OC` (185 V, 14 A → `TRIP` latched) |
| `RESET` | Clear latched `TRIP` flag |

### Telemetry JSON Schema

```json
{"mode":"HARMONIC","uptime_ms":5000,"vrms":230.00,"irms":6.36,"p":1352.5,"q":557.3,"s":1462.8,"pf":0.925,"thd":34.99,"h1":6.00,"h3":1.80,"h5":1.08,"h7":0.00,"trip":0,"warn":1}
```

---

## Build & Run Commands

### 1. Compile Firmware (ESP32 Arduino CLI)

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir .\build .
```

The Wokwi config (`wokwi.toml`) points directly to `build/rtos-smart-energy-meter.ino.bin` and `build/rtos-smart-energy-meter.ino.elf`.

### 2. Run Python Dashboard on a Serial Capture

```powershell
& D:\Software\Python\python.exe python_dashboard\pq_monitor.py `
  --input logs\sample_serial_capture.txt `
  --csv logs\sample_pq_telemetry.csv `
  --png logs\pq_summary.png `
  --no-show
```

Omit `--no-show` to open the interactive Matplotlib window.

---

## Verification Summary

All 6 fault, warning, latching, and reset scenarios are documented in [docs/test_cases.md](docs/test_cases.md). Sample capture outputs:
- [logs/sample_serial_capture.txt](logs/sample_serial_capture.txt) (24 frames across all modes + latch + reset)
- [logs/sample_pq_telemetry.csv](logs/sample_pq_telemetry.csv)
- [logs/pq_summary.png](logs/pq_summary.png)

---

## Limitations

- **Virtual Waveform Synthesis:** Voltage and current signals are mathematically synthesized in software (`taskSampler`) for simulation in Wokwi rather than sampled via physical ADC/front-end hardware.
- **No Physical CT/PT or Galvanic Isolation:** Real mains deployment would require properly rated potential/current transformers (PT/CT), conditioning/bias circuits, surge protection, and galvanic isolation.
- **No Persistent Energy Counter or Cloud Link:** Focuses on cycle-level power quality metrics and local protection rather than kWh metering in NVS/EEPROM or MQTT/Wi-Fi telemetry.
