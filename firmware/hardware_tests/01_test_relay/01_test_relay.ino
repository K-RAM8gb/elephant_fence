/*
 * Hardware Test 01: 5V Relay Module (Fence ESP32-S3)
 *
 * Verifies GPIO 2 relay switching in isolation before running the full fence firmware.
 * If your relay turns ON when it says OFF, flip RELAY_ACTIVE_LOW to false.
 */

#define RELAY_PIN        2
#define RELAY_ACTIVE_LOW true  // Set to false if your relay board is active-HIGH

void setRelay(bool on) {
  bool level = RELAY_ACTIVE_LOW ? !on : on;
  digitalWrite(RELAY_PIN, level ? HIGH : LOW);
}

void setup() {
  // Safe boot: force relay OFF immediately before Serial or other init
  pinMode(RELAY_PIN, OUTPUT);
  setRelay(false);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== [TEST 01] 5V Relay Module (GPIO 2) ===");
  Serial.printf("RELAY_ACTIVE_LOW = %s\n", RELAY_ACTIVE_LOW ? "true (ON=LOW, OFF=HIGH)" : "false (ON=HIGH, OFF=LOW)");
}

void loop() {
  Serial.printf("[RELAY] ON  (GPIO 2 = %s)\n", RELAY_ACTIVE_LOW ? "LOW" : "HIGH");
  setRelay(true);
  delay(3000);

  Serial.printf("[RELAY] OFF (GPIO 2 = %s)\n", RELAY_ACTIVE_LOW ? "HIGH" : "LOW");
  setRelay(false);
  delay(3000);
}
