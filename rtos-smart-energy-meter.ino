#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <math.h>

// Pin definitions (ESP32 DevKit)
constexpr int PIN_LED_OK   = 2;
constexpr int PIN_LED_WARN = 18;
constexpr int PIN_LED_TRIP = 19;
constexpr int PIN_BUZZER   = 4;
constexpr int PIN_BTN_MODE = 25;

// 50 Hz Indian grid parameters
constexpr float GRID_FREQ = 50.0f;
constexpr int SAMPLES_PER_CYCLE = 64;
constexpr float TWO_PI_F = 2.0f * PI;

// Protection thresholds
constexpr float V_SAG_LIMIT    = 200.0f;
constexpr float I_OC_LIMIT     = 12.0f;
constexpr float PF_WARN_LIMIT  = 0.85f;
constexpr float THD_WARN_LIMIT = 15.0f;

enum FaultMode : uint8_t {
  MODE_NORMAL = 0,
  MODE_LOW_PF = 1,
  MODE_HARMONICS = 2,
  MODE_SAG_OVERCURRENT = 3
};

struct WaveformFrame {
  float v[SAMPLES_PER_CYCLE];
  float i[SAMPLES_PER_CYCLE];
  FaultMode mode;
};

struct PowerMetrics {
  float vrms;
  float irms;
  float p_active;
  float s_apparent;
  float q_reactive;
  float pf;
  float thd_i;
  float h1;
  float h3;
  float h5;
  float h7;
  FaultMode mode;
  bool trip;
  bool warn;
};

// FreeRTOS primitives
QueueHandle_t frameQueue;
SemaphoreHandle_t metricsMutex;
volatile FaultMode currentMode = MODE_NORMAL;
PowerMetrics latestMetrics = {};
bool metricsReady = false;

LiquidCrystal_I2C lcd(0x27, 16, 2);

const char* modeName(FaultMode m) {
  switch (m) {
    case MODE_NORMAL: return "NORMAL";
    case MODE_LOW_PF: return "LOW_PF";
    case MODE_HARMONICS: return "HARMONIC";
    case MODE_SAG_OVERCURRENT: return "SAG+OC";
    default: return "UNKNOWN";
  }
}

// Task 1: Synthesize 1 cycle of 50 Hz V/I waveforms (Core 1, High Priority)
void taskSampler(void* pvParameters) {
  WaveformFrame frame;
  while (true) {
    FaultMode m = currentMode;
    float v_amp = 230.0f * sqrtf(2.0f);
    float i_amp = 5.0f * sqrtf(2.0f);
    float phi   = 0.20f; // ~0.98 PF
    float h3    = 0.0f;
    float h5    = 0.0f;
    float h7    = 0.0f;

    if (m == MODE_LOW_PF) {
      i_amp = 8.0f * sqrtf(2.0f);
      phi   = 0.77f; // ~0.72 PF
    } else if (m == MODE_HARMONICS) {
      i_amp = 6.0f * sqrtf(2.0f);
      h3    = 0.30f; // 30% 3rd harmonic
      h5    = 0.18f; // 18% 5th harmonic
      h7    = 0.08f; //  8% 7th harmonic
    } else if (m == MODE_SAG_OVERCURRENT) {
      v_amp = 185.0f * sqrtf(2.0f); // voltage sag
      i_amp = 14.0f * sqrtf(2.0f);  // overcurrent
      phi   = 0.45f;
    }

    for (int n = 0; n < SAMPLES_PER_CYCLE; n++) {
      float theta = TWO_PI_F * n / SAMPLES_PER_CYCLE;
      frame.v[n] = v_amp * sinf(theta);
      frame.i[n] = i_amp * (sinf(theta - phi)
                            + h3 * sinf(3.0f * theta)
                            + h5 * sinf(5.0f * theta)
                            + h7 * sinf(7.0f * theta));
    }
    frame.mode = m;

    xQueueOverwrite(frameQueue, &frame);
    vTaskDelay(pdMS_TO_TICKS(200)); // 5 frames/sec
  }
}

// Single-bin DFT returning RMS magnitude (A) for harmonic order k
float computeHarmonicRms(const float* samples, int harmonic) {
  float re = 0.0f, im = 0.0f;
  for (int n = 0; n < SAMPLES_PER_CYCLE; n++) {
    float theta = TWO_PI_F * harmonic * n / SAMPLES_PER_CYCLE;
    re += samples[n] * cosf(theta);
    im -= samples[n] * sinf(theta);
  }
  return (2.0f / SAMPLES_PER_CYCLE) * sqrtf(re * re + im * im) / sqrtf(2.0f);
}

// Task 2: RMS, Power, DFT Harmonics & Protection Logic (Core 1, Medium Priority)
void taskDSP(void* pvParameters) {
  WaveformFrame frame;
  while (true) {
    if (xQueueReceive(frameQueue, &frame, portMAX_DELAY) == pdTRUE) {
      float sumV2 = 0.0f, sumI2 = 0.0f, sumVI = 0.0f;
      for (int n = 0; n < SAMPLES_PER_CYCLE; n++) {
        sumV2 += frame.v[n] * frame.v[n];
        sumI2 += frame.i[n] * frame.i[n];
        sumVI += frame.v[n] * frame.i[n];
      }

      float vrms = sqrtf(sumV2 / SAMPLES_PER_CYCLE);
      float irms = sqrtf(sumI2 / SAMPLES_PER_CYCLE);
      float p_active = sumVI / SAMPLES_PER_CYCLE;
      float s_apparent = vrms * irms;
      float q_reactive = sqrtf(fmaxf(0.0f, s_apparent * s_apparent - p_active * p_active));
      float pf = (s_apparent > 1e-3f) ? (p_active / s_apparent) : 1.0f;

      float h1 = computeHarmonicRms(frame.i, 1);
      float h3 = computeHarmonicRms(frame.i, 3);
      float h5 = computeHarmonicRms(frame.i, 5);
      float h7 = computeHarmonicRms(frame.i, 7);

      float thd_i = 0.0f;
      if (h1 > 1e-3f && irms > h1) {
        thd_i = 100.0f * sqrtf(irms * irms - h1 * h1) / h1;
      }
      if (thd_i < 0.1f) {
        thd_i = 0.0f;
      }

      bool trip = (irms >= I_OC_LIMIT) || (vrms <= V_SAG_LIMIT);
      bool warn = !trip && ((pf < PF_WARN_LIMIT) || (thd_i > THD_WARN_LIMIT));

      if (xSemaphoreTake(metricsMutex, portMAX_DELAY) == pdTRUE) {
        latestMetrics = { vrms, irms, p_active, s_apparent, q_reactive, pf, thd_i, h1, h3, h5, h7, frame.mode, trip, warn };
        metricsReady = true;
        xSemaphoreGive(metricsMutex);
      }
    }
  }
}

// Task 3: Button/Serial Inputs, Local HMI & JSON Telemetry (Core 0, Low Priority)
void taskHMI(void* pvParameters) {
  PowerMetrics m = {};
  bool haveMetrics = false;
  bool lastBtn = HIGH;
  bool tripLatched = false;
  bool buzzerTripOn = false;
  unsigned long lastDebounce = 0;
  unsigned long lastReportMs = 0;

  char cmdBuf[24];
  size_t cmdLen = 0;

  while (true) {
    unsigned long now = millis();

    // Debounced button polling (20 ms loop catches quick clicks reliably)
    bool btn = digitalRead(PIN_BTN_MODE);
    if (btn != lastBtn && (now - lastDebounce) > 150) {
      lastDebounce = now;
      if (btn == LOW) {
        currentMode = static_cast<FaultMode>((static_cast<uint8_t>(currentMode) + 1) % 4);
      }
      lastBtn = btn;
    }

    // Non-blocking Serial command parser (RESET, MODE 0..3)
    while (Serial.available() > 0) {
      char c = static_cast<char>(Serial.read());
      if (c == '\r') continue;
      if (c == '\n') {
        cmdBuf[cmdLen] = '\0';
        String cmd(cmdBuf);
        cmd.trim();
        cmd.toUpperCase();
        if (cmd == "RESET") {
          tripLatched = false;
        } else if (cmd == "MODE 0") {
          currentMode = MODE_NORMAL;
        } else if (cmd == "MODE 1") {
          currentMode = MODE_LOW_PF;
        } else if (cmd == "MODE 2") {
          currentMode = MODE_HARMONICS;
        } else if (cmd == "MODE 3") {
          currentMode = MODE_SAG_OVERCURRENT;
        }
        cmdLen = 0;
      } else if (cmdLen < sizeof(cmdBuf) - 1) {
        cmdBuf[cmdLen++] = c;
      }
    }

    if (xSemaphoreTake(metricsMutex, pdMS_TO_TICKS(10)) == pdTRUE) {
      if (metricsReady) {
        m = latestMetrics;
        haveMetrics = true;
      }
      xSemaphoreGive(metricsMutex);
    }

    if (haveMetrics) {
      // Latch trip until explicit RESET (re-latches if fault is still active)
      if (m.trip) {
        tripLatched = true;
      }
      m.trip = tripLatched;
      if (m.trip) {
        m.warn = false;
      }

      digitalWrite(PIN_LED_OK,   (!m.trip && !m.warn) ? HIGH : LOW);
      digitalWrite(PIN_LED_WARN, m.warn ? HIGH : LOW);
      digitalWrite(PIN_LED_TRIP, m.trip ? HIGH : LOW);

      if (m.trip) {
        if (!buzzerTripOn) {
          tone(PIN_BUZZER, 2000);
          buzzerTripOn = true;
        }
      } else if (buzzerTripOn) {
        noTone(PIN_BUZZER);
        buzzerTripOn = false;
      }

      // Update LCD and emit JSON telemetry every 500 ms
      if (now - lastReportMs >= 500) {
        lastReportMs = now;

        if (!m.trip && m.warn) {
          tone(PIN_BUZZER, 1000, 100);
        }

        char line1[17], line2[17];
        snprintf(line1, sizeof(line1), "V:%3.0f I:%4.1fA   ", m.vrms, m.irms);
        snprintf(line2, sizeof(line2), "PF:%.2f T%2.0f%% %s", m.pf, m.thd_i, m.trip ? "TRP" : (m.warn ? "WRN" : "OK "));
        lcd.setCursor(0, 0); lcd.print(line1);
        lcd.setCursor(0, 1); lcd.print(line2);

        Serial.printf("{\"mode\":\"%s\",\"uptime_ms\":%lu,\"vrms\":%.2f,\"irms\":%.2f,\"p\":%.1f,\"q\":%.1f,\"s\":%.1f,\"pf\":%.3f,\"thd\":%.2f,\"h1\":%.2f,\"h3\":%.2f,\"h5\":%.2f,\"h7\":%.2f,\"trip\":%d,\"warn\":%d}\n",
                      modeName(m.mode), now, m.vrms, m.irms, m.p_active, m.q_reactive, m.s_apparent, m.pf, m.thd_i, m.h1, m.h3, m.h5, m.h7, m.trip, m.warn);
      }
    }

    vTaskDelay(pdMS_TO_TICKS(20));
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_LED_OK, OUTPUT);
  pinMode(PIN_LED_WARN, OUTPUT);
  pinMode(PIN_LED_TRIP, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_BTN_MODE, INPUT_PULLUP);

  Wire.begin(21, 22);
  lcd.init();
  lcd.backlight();
  lcd.setCursor(0, 0); lcd.print("RTOS PQ ANALYZER");
  lcd.setCursor(0, 1); lcd.print("Initializing... ");

  frameQueue = xQueueCreate(1, sizeof(WaveformFrame));
  metricsMutex = xSemaphoreCreateMutex();

  xTaskCreatePinnedToCore(taskSampler, "Sampler", 4096, nullptr, 3, nullptr, 1);
  xTaskCreatePinnedToCore(taskDSP,     "DSP",     4096, nullptr, 2, nullptr, 1);
  xTaskCreatePinnedToCore(taskHMI,     "HMI",     4096, nullptr, 1, nullptr, 0);
}

void loop() {
  vTaskDelay(pdMS_TO_TICKS(1000));
}