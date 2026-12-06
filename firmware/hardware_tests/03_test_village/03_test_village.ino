/*
 * Hardware Test 03: Village Node Outputs & Mute Button (ESP32-C6 Version)
 *
 * Verifies every LED, active buzzer pulse, and debounced mute button in
 * isolation (no Wi-Fi required) using safe ESP32-C6 GPIO pins.
 *
 * ESP32-C6 Pinout:
 *   RED_LED_PIN      GPIO 2  (Elephant alert LED, active-HIGH)
 *   GREEN_LED_PIN    GPIO 3  (Fence broken LED, active-HIGH)
 *   BUZZER_PIN       GPIO 4  (Active buzzer, 300 ms pulse during elephant test)
 *   MUTE_BTN_PIN     GPIO 5  (INPUT_PULLUP, switch to GND; silences buzzer)
 *   VOLTAGE_DROP_PIN GPIO 6  (Voltage drop indicator, active-HIGH)
 *   VOLTAGE_ZERO_PIN GPIO 7  (Voltage zero indicator, active-HIGH)
 */

#define RED_LED_PIN       2
#define GREEN_LED_PIN     3
#define BUZZER_PIN        4
#define MUTE_BTN_PIN      5   // INPUT_PULLUP, switch to GND
#define VOLTAGE_DROP_PIN  6
#define VOLTAGE_ZERO_PIN  7

const unsigned long STEP_DURATION_MS = 3000;
const unsigned long BUZZER_PULSE_MS  = 300;
const unsigned long BTN_DEBOUNCE_MS  = 50;

struct TestStep {
  const char* label;
  bool red;
  bool buzzer;
  bool green;
  bool vDrop;
  bool vZero;
};

const TestStep TEST_STEPS[] = {
  {"1/6 ELEPHANT ALERT (Red LED + Pulsing Buzzer - press Mute GPIO 5 to silence)", true,  true,  false, false, false},
  {"2/6 FENCE BROKEN (Green LED)",                                                false, false, true,  false, false},
  {"3/6 VOLTAGE DROP (V_DROP pin)",                                               false, false, false, true,  false},
  {"4/6 VOLTAGE ZERO (V_ZERO pin)",                                               false, false, false, false, true },
  {"5/6 ALL SIGNALS ON (All LEDs + Pulsing Buzzer)",                              true,  true,  true,  true,  true },
  {"6/6 CLEAR ALL (All outputs OFF)",                                             false, false, false, false, false},
};
const size_t NUM_STEPS = sizeof(TEST_STEPS) / sizeof(TEST_STEPS[0]);

size_t currentStep = 0;
unsigned long stepStartedMs = 0;

bool buzzerActive = false;
bool buzzerMuted = false;
bool buzzerPinOn = false;
unsigned long lastBuzzerToggleMs = 0;

int lastBtnReading = HIGH;
int stableBtnState = HIGH;
unsigned long lastBtnChangeMs = 0;

void applyStep(size_t idx, unsigned long now) {
  const TestStep& s = TEST_STEPS[idx];
  digitalWrite(RED_LED_PIN,      s.red   ? HIGH : LOW);
  digitalWrite(GREEN_LED_PIN,    s.green ? HIGH : LOW);
  digitalWrite(VOLTAGE_DROP_PIN, s.vDrop ? HIGH : LOW);
  digitalWrite(VOLTAGE_ZERO_PIN, s.vZero ? HIGH : LOW);

  buzzerActive = s.buzzer;
  if (buzzerActive) {
    buzzerMuted = false;
    buzzerPinOn = true;
    lastBuzzerToggleMs = now;
    digitalWrite(BUZZER_PIN, HIGH);
  } else {
    buzzerPinOn = false;
    digitalWrite(BUZZER_PIN, LOW);
  }

  Serial.printf("\n[STEP] %s\n", s.label);
  Serial.printf("[PINS] RED(2)=%s | GREEN(3)=%s | BUZZER(4)=%s | V_DROP(6)=%s | V_ZERO(7)=%s\n",
                s.red   ? "HIGH" : "LOW",
                s.green ? "HIGH" : "LOW",
                s.buzzer ? "PULSE" : "LOW",
                s.vDrop ? "HIGH" : "LOW",
                s.vZero ? "HIGH" : "LOW");
}

void pollMuteButton(unsigned long now) {
  int reading = digitalRead(MUTE_BTN_PIN);
  if (reading != lastBtnReading) {
    lastBtnChangeMs = now;
    lastBtnReading = reading;
  }
  if ((now - lastBtnChangeMs) >= BTN_DEBOUNCE_MS && reading != stableBtnState) {
    stableBtnState = reading;
    if (stableBtnState == LOW) {
      if (buzzerActive && !buzzerMuted) {
        buzzerMuted = true;
        buzzerPinOn = false;
        digitalWrite(BUZZER_PIN, LOW);
        Serial.println("[MUTE] Button pressed (GPIO 5 = LOW) -> Buzzer silenced");
      } else {
        Serial.println("[BTN] Mute button pressed (GPIO 5 = LOW)");
      }
    } else {
      Serial.println("[BTN] Mute button released (GPIO 5 = HIGH)");
    }
  }
}

void updateBuzzer(unsigned long now) {
  if (!buzzerActive || buzzerMuted) return;
  if (now - lastBuzzerToggleMs >= BUZZER_PULSE_MS) {
    lastBuzzerToggleMs = now;
    buzzerPinOn = !buzzerPinOn;
    digitalWrite(BUZZER_PIN, buzzerPinOn ? HIGH : LOW);
  }
}

void setup() {
  pinMode(RED_LED_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(VOLTAGE_DROP_PIN, OUTPUT);
  pinMode(VOLTAGE_ZERO_PIN, OUTPUT);
  pinMode(MUTE_BTN_PIN, INPUT_PULLUP);

  digitalWrite(RED_LED_PIN, LOW);
  digitalWrite(GREEN_LED_PIN, LOW);
  digitalWrite(BUZZER_PIN, LOW);
  digitalWrite(VOLTAGE_DROP_PIN, LOW);
  digitalWrite(VOLTAGE_ZERO_PIN, LOW);

  Serial.begin(115200);
  delay(1000); // ESP32-C6 USB CDC Serial நிலைபெற 1 வினாடி அவகாசம்
  Serial.println("\n=== [TEST 03] Village ESP32-C6 Outputs & Mute Button ===");
  Serial.println("Cycling outputs every 3s. Ground GPIO 5 anytime to test Mute button.");

  unsigned long now = millis();
  stepStartedMs = now;
  applyStep(currentStep, now);
}

void loop() {
  unsigned long now = millis();

  pollMuteButton(now);
  updateBuzzer(now);

  if (now - stepStartedMs >= STEP_DURATION_MS) {
    currentStep = (currentStep + 1) % NUM_STEPS;
    stepStartedMs = now;
    applyStep(currentStep, now);
  }
}
