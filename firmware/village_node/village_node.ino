#include <SPI.h>
#include <LoRa.h>

// ---------- STANDARD ESP32 VSPI PINS FOR SX1278 (Ra-02) ----------
#define LORA_SCK   18
#define LORA_MISO  19
#define LORA_MOSI  23
#define LORA_CS    5
#define LORA_RST   14
#define LORA_DIO0  26

// ---------- VILLAGE ALERT OUTPUTS & MUTE BUTTON ----------
#define ALERT_LED_PIN     25
#define ALERT_BUZZER_PIN  27
#define MUTE_BTN_PIN      32  // Optional push button to GND (INPUT_PULLUP)

// Match RF settings identically with fence_node.ino
#define LORA_FREQ_HZ       433E6
#define LORA_SYNC_WORD     0xF3
#define LORA_SPREAD_FACTOR 7
#define LORA_BANDWIDTH_HZ  125E3

const unsigned long BUZZER_PULSE_MS       = 300;    // 300ms ON / 300ms OFF alarm pattern
const unsigned long AUTO_CLEAR_TIMEOUT_MS = 60000;  // 60s watchdog if link/heartbeat lost
const unsigned long BTN_DEBOUNCE_MS       = 50;

bool alertActive = false;
bool buzzerMuted = false;
bool buzzerPinOn = false;
unsigned long lastAlertRxMs = 0;
unsigned long lastBuzzerToggleMs = 0;

int lastBtnReading = HIGH;
int stableBtnState = HIGH;
unsigned long lastBtnChangeMs = 0;

void setAlarmOutputs(bool ledOn, bool buzzerOn) {
  digitalWrite(ALERT_LED_PIN, ledOn ? HIGH : LOW);
  buzzerPinOn = buzzerOn;
  digitalWrite(ALERT_BUZZER_PIN, buzzerOn ? HIGH : LOW);
}

void clearAlert(const char* reason) {
  alertActive = false;
  buzzerMuted = false;
  setAlarmOutputs(false, false);
  Serial.println(reason);
}

void handleLoRaPacket(const String& packet, int rssi, float snr) {
  // Expected formats: ALERT|<node>|<seq>  or  CLEAR|<node>|<seq>
  int firstSep = packet.indexOf('|');
  if (firstSep < 0) {
    Serial.printf("[LORA RX] Unknown packet: '%s' | RSSI: %d dBm | SNR: %.2f dB\n",
                  packet.c_str(), rssi, snr);
    return;
  }

  int secondSep = packet.indexOf('|', firstSep + 1);
  String cmd = packet.substring(0, firstSep);
  String node = (secondSep >= 0) ? packet.substring(firstSep + 1, secondSep) : packet.substring(firstSep + 1);
  String seq = (secondSep >= 0) ? packet.substring(secondSep + 1) : "";

  if (cmd == "ALERT") {
    bool isNewAlert = !alertActive;
    alertActive = true;
    lastAlertRxMs = millis();

    if (isNewAlert) {
      buzzerMuted = false;
      lastBuzzerToggleMs = millis();
      setAlarmOutputs(true, true);
    } else {
      digitalWrite(ALERT_LED_PIN, HIGH);
    }

    Serial.printf("[ALERT] Node=%s Seq=%s | RSSI=%d dBm | SNR=%.2f dB%s\n",
                  node.c_str(), seq.c_str(), rssi, snr,
                  buzzerMuted ? " (MUTED)" : "");
  } else if (cmd == "CLEAR") {
    Serial.printf("[CLEAR] Node=%s Seq=%s | RSSI=%d dBm | SNR=%.2f dB\n",
                  node.c_str(), seq.c_str(), rssi, snr);
    clearAlert("[STATUS] Perimeter clear -> LED & buzzer OFF.");
  } else {
    Serial.printf("[LORA RX] Unhandled cmd='%s' payload='%s' | RSSI=%d dBm | SNR=%.2f dB\n",
                  cmd.c_str(), packet.c_str(), rssi, snr);
  }
}

void pollMuteButton(unsigned long now) {
  int reading = digitalRead(MUTE_BTN_PIN);
  if (reading != lastBtnReading) {
    lastBtnChangeMs = now;
    lastBtnReading = reading;
  }

  if ((now - lastBtnChangeMs) >= BTN_DEBOUNCE_MS && reading != stableBtnState) {
    stableBtnState = reading;
    if (stableBtnState == LOW && alertActive && !buzzerMuted) {
      buzzerMuted = true;
      buzzerPinOn = false;
      digitalWrite(ALERT_BUZZER_PIN, LOW);
      Serial.println("[MUTE] Buzzer silenced by button (Warning LED remains ON until CLEAR).");
    }
  }
}

void updateBuzzerPattern(unsigned long now) {
  if (!alertActive) return;

  if (buzzerMuted) {
    if (buzzerPinOn) {
      buzzerPinOn = false;
      digitalWrite(ALERT_BUZZER_PIN, LOW);
    }
    return;
  }

  if ((now - lastBuzzerToggleMs) >= BUZZER_PULSE_MS) {
    lastBuzzerToggleMs = now;
    buzzerPinOn = !buzzerPinOn;
    digitalWrite(ALERT_BUZZER_PIN, buzzerPinOn ? HIGH : LOW);
  }
}

void setup() {
  pinMode(ALERT_LED_PIN, OUTPUT);
  pinMode(ALERT_BUZZER_PIN, OUTPUT);
  pinMode(MUTE_BTN_PIN, INPUT_PULLUP);
  setAlarmOutputs(false, false);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== VILLAGE NODE (433 MHz LoRa SX1278 Receiver) ===");

  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_CS);
  LoRa.setPins(LORA_CS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ_HZ)) {
    Serial.println("[ERROR] SX1278 LoRa init failed! Check VSPI wiring, 3.3V power, and antenna.");
    while (true) delay(1000);
  }

  LoRa.setSyncWord(LORA_SYNC_WORD);
  LoRa.setSpreadingFactor(LORA_SPREAD_FACTOR);
  LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ);

  Serial.println("[READY] Listening for 433 MHz LoRa alerts (SF7, BW 125kHz, SyncWord 0xF3)...");
}

void loop() {
  unsigned long now = millis();

  int packetSize = LoRa.parsePacket();
  if (packetSize > 0) {
    String payload = "";
    while (LoRa.available()) {
      payload += (char)LoRa.read();
    }
    payload.trim();
    handleLoRaPacket(payload, LoRa.packetRssi(), LoRa.packetSnr());
  }

  pollMuteButton(now);
  updateBuzzerPattern(now);

  // 60-second auto-clear watchdog if link/heartbeat is lost
  if (alertActive && (now - lastAlertRxMs) >= AUTO_CLEAR_TIMEOUT_MS) {
    clearAlert("[WATCHDOG] 60s without LoRa heartbeat or CLEAR -> Auto-clearing alarm (link timeout).");
  }
}
