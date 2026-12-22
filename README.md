# ESP32 FreeRTOS Smart Energy Meter

Dual-core ESP32 firmware that synthesizes 50 Hz single-phase voltage and current waveforms, computes cycle-by-cycle power quality metrics using FreeRTOS tasks, enforces latched overcurrent and voltage-sag protection, and streams JSON telemetry to a Python/Matplotlib dashboard.

![Power Quality Telemetry Summary](logs/pq_summary.png)

## Architecture

```text
+--------------------------------------------------------------------+
|                         ESP32 Dual-Core SoC                        |
|                                                                    |
|  Core 1 (Real-Time DSP)               Core 0 (HMI and Serial)      |
|  +---------------------------+        +-------------------------+  |
|  | taskSampler (Priority 3)  |        | taskHMI (Priority 1)    |  |
|  | 50 Hz, 64 samples/cycle   |        | 20 ms polling loop:     |  |
|  | Period: 200 ms (5 Hz)     |        | - GPIO 25 button        |  |
|  | Modes: NORMAL, LOW_PF,    |        | - Serial cmd parser     |  |
|  |        HARMONIC, SAG+OC   |        | - Latched trip logic    |  |
|  +-------------+-------------+        | - LEDs and buzzer       |  |
|                |                      | 500 ms reporting:       |  |
|                v xQueueOverwrite      | - 16x2 I2C LCD (0x27)   |  |
|         [ frameQueue (1) ]            | - JSON over Serial      |  |
|                |                      +------------+------------+  |
|                v xQueueReceive                     ^               |
|  +---------------------------+                     |               |
|  | taskDSP (Priority 2)      |---- latestMetrics --+               |
|  | RMS, P, Q/N, S, PF        |     (metricsMutex)                  |
|  | Single-bin DFT: h1,h3,h5, |                                     |
|  | h7, THD_I (<0.1% clamped) |                                     |
|  +---------------------------+                                     |
+--------------------------------------------------------------------+
                                   |
                                   v Serial JSON (115200 baud)
                  +----------------------------------+
                  |  python_dashboard/pq_monitor.py  |
                  |  -> logs/pq_telemetry.csv        |
                  |  -> logs/pq_summary.png          |
                  +----------------------------------+
```

## Hardware Pin Map

| Peripheral | ESP32 GPIO | Mode / Bus | Function |
|---|---|---|---|
| Green LED | `GPIO 2` | Output | `NORMAL` status |
| Yellow LED | `GPIO 18` | Output | `WARN` (`PF < 0.85` or `THD_I > 15%`) |
| Red LED | `GPIO 19` | Output | `TRIP` (active or latched) |
| Buzzer | `GPIO 4` | Output (`tone`) | 1 kHz pulse on `WARN`, 2 kHz continuous on `TRIP` |
| LCD SDA | `GPIO 21` | I2C (`0x27`) | 16x2 character LCD data |
| LCD SCL | `GPIO 22` | I2C (`0x27`) | 16x2 character LCD clock |
| Mode Button | `GPIO 25` | `INPUT_PULLUP` | Cycles modes (`0 -> 1 -> 2 -> 3 -> 0`) |

## DSP Calculations

Over one 50 Hz cycle with $N = 64$ samples:

$$V_{\text{rms}} = \sqrt{\frac{1}{N}\sum_{n=0}^{N-1} v[n]^2}, \qquad I_{\text{rms}} = \sqrt{\frac{1}{N}\sum_{n=0}^{N-1} i[n]^2}$$

$$P = \frac{1}{N}\sum_{n=0}^{N-1} v[n]\,i[n], \qquad S = V_{\text{rms}}\,I_{\text{rms}}, \qquad Q = \sqrt{\max(0, S^2 - P^2)}, \qquad \text{PF} = \frac{P}{S}$$

For harmonic order $k \in \{1, 3, 5, 7\}$, the single-bin DFT RMS current magnitude is:

$$X_k = \sum_{n=0}^{N-1} i[n]\left(\cos\frac{2\pi k n}{N} - j\sin\frac{2\pi k n}{N}\right), \qquad I_{k,\text{rms}} = \frac{2}{N\sqrt{2}}\,|X_k|$$

$$\text{THD}_I (\%) = 100 \times \frac{\sqrt{I_{\text{rms}}^2 - I_{1,\text{rms}}^2}}{I_{1,\text{rms}}}$$

Floating-point residuals below `0.1%` are clamped to `0.00%`.

### IEEE 1459 Non-Active Power Note

Under pure sinusoidal conditions (`NORMAL`, `LOW_PF`, and `SAG+OC` modes), $\sqrt{S^2 - P^2}$ equals the fundamental reactive power $Q_1$. Under harmonic distortion (`HARMONIC` mode), the same expression reported in the JSON field `q` represents total non-active power:

$$N = \sqrt{S^2 - P^2} = \sqrt{Q_1^2 + D^2}$$

where $D$ is the distortion power component produced by harmonic currents.

## Protection Logic and Latching

- `WARN` (`warn = 1`): asserted when `trip = 0` and either `PF < 0.85` or `THD_I > 15%`. Suppressed while a trip is active or latched.
- `TRIP` (`trip = 1`): asserted when `Vrms <= 200.0 V` or `Irms >= 12.0 A`. Latched inside `taskHMI` (`tripLatched`) until `RESET` is received.
- Sending `RESET` clears `tripLatched`. If the fault condition is still active (`Vrms <= 200 V` or `Irms >= 12 A`), the protection logic re-latches `tripLatched` on the next cycle.

## Serial Command Reference

Baud rate: `115200` (newline-terminated, case-insensitive, non-blocking buffered parser):

| Command | Mode / Action | Synthesized Waveform |
|---|---|---|
| `MODE 0` | `NORMAL` | 230 V, 5.0 A, $\phi = 0.20$ rad (PF approx. 0.98) |
| `MODE 1` | `LOW_PF` | 230 V, 8.0 A, $\phi = 0.77$ rad (PF approx. 0.72, `WARN`) |
| `MODE 2` | `HARMONIC` | 230 V, 6.0 A fundamental + 30% `h3`, 18% `h5`, 8% `h7` (`WARN`) |
| `MODE 3` | `SAG+OC` | 185 V, 14.0 A, $\phi = 0.45$ rad (`TRIP` latched) |
| `RESET` | Clear latch | Clears `tripLatched` (re-latches if fault remains active) |

Example JSON frame:

```json
{"mode":"HARMONIC","uptime_ms":11019,"vrms":230.00,"irms":6.36,"p":1352.5,"q":555.2,"s":1462.0,"pf":0.925,"thd":34.99,"h1":6.00,"h3":1.80,"h5":1.08,"h7":0.00,"trip":0,"warn":1}
```

## Build and Run

### 1. Compile Firmware

```powershell
arduino-cli compile --fqbn esp32:esp32:esp32 --output-dir .\build .
```

`wokwi.toml` points to `build/rtos-smart-energy-meter.ino.bin` and `build/rtos-smart-energy-meter.ino.elf`.

### 2. Install Python Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Parse Telemetry and Generate Plot

```powershell
python python_dashboard/pq_monitor.py --input logs/serial_capture.txt --csv logs/pq_telemetry.csv --png logs/pq_summary.png --no-show
```

Omit `--no-show` to display the plot window interactively. Verification results against the recorded capture are tracked in [docs/test_cases.md](docs/test_cases.md).

## Limitations

- Waveforms are synthesized in software inside `taskSampler` for Wokwi simulation rather than sampled from an ADC.
- No physical voltage/current sensing front end (PT/CT), conditioning circuitry, surge protection, or galvanic isolation is implemented.
- No persistent energy accumulation (kWh in NVS/EEPROM) or network telemetry (Wi-Fi/MQTT) is included.
