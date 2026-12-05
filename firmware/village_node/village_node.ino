// Reference Wi-Fi UDP receiver for the Village ESP32 (maintained separately by teammate).
// Connects to the same Wi-Fi network as fence_node.ino and listens on UDP port 4210
// for "ALERT|<node>|<seq>" and "CLEAR|<node>|<seq>" packets.

#include <WiFi.h>
#include <WiFiUdp.h>

// ---------- USER SETTINGS ----------
const char* WIFI_SSID = "YOUR_WIFI_SSID";
const char* WIFI_PASS = "YOUR_WIFI_PASSWORD";
const uint16_t VILLAGE_UDP_PORT = 4210;

// ---------- VILLAGE ALERT OUTPUTS & MUTE BUTTON ----------
#define ALERT_LED_PIN     25
#define ALERT_BUZZER_PIN  27
#define MUTE_BTN_PIN      32  // Optional push button to GND (INPUT_PULLUP)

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

WiFiUDP udp;
char packetBuf[256];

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

void handleAlertPacket(const String& packet, const IPAddress& senderIp) {
  // Expected formats: ALERT|<node>|<seq>  or  CLEAR|<node>|<seq>
  int firstSep = packet.indexOf('|');
  if (firstSep < 0) {
    Serial.printf("[UDP RX] Unknown packet from %s: '%s'\n",
                  senderIp.toString().c_str(), packet.c_str());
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

    Serial.printf("[ALERT] Node=%s Seq=%s | From=%s%s\n",
                  node.c_str(), seq.c_str(), senderIp.toString().c_str(),
                  buzzerMuted ? " (MUTED)" : "");
  } else if (cmd == "CLEAR") {
    Serial.printf("[CLEAR] Node=%s Seq=%s | From=%s\n",
                  node.c_str(), seq.c_str(), senderIp.toString().c_str());
    clearAlert("[STATUS] Perimeter clear -> LED & buzzer OFF.");
  } else {
    Serial.printf("[UDP RX] Unhandled cmd='%s' payload='%s' | From=%s\n",
                  cmd.c_str(), packet.c_str(), senderIp.toString().c_str());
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

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.printf("\n[WIFI] Connected! IP: %s | RSSI: %d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.RSSI());
}

void setup() {
  pinMode(ALERT_LED_PIN, OUTPUT);
  pinMode(ALERT_BUZZER_PIN, OUTPUT);
  pinMode(MUTE_BTN_PIN, INPUT_PULLUP);
  setAlarmOutputs(false, false);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== VILLAGE NODE (Wi-Fi UDP Receiver) ===");

  connectWiFi();
  udp.begin(VILLAGE_UDP_PORT);

  Serial.printf("[READY] Listening on UDP port %u for Fence Wi-Fi alerts...\n", VILLAGE_UDP_PORT);
}

void loop() {
  unsigned long now = millis();

  if (WiFi.status() != WL_CONNECTED) {
    if (alertActive) {
      clearAlert("[WATCHDOG] Wi-Fi lost -> Auto-clearing alarm.");
    }
    connectWiFi();
    udp.begin(VILLAGE_UDP_PORT);
    return;
  }

  int packetSize = udp.parsePacket();
  if (packetSize > 0) {
    int len = udp.read(packetBuf, sizeof(packetBuf) - 1);
    if (len > 0) {
      packetBuf[len] = '\0';
      String payload = String(packetBuf);
      payload.trim();
      handleAlertPacket(payload, udp.remoteIP());
    }
  }

  pollMuteButton(now);
  updateBuzzerPattern(now);

  // 60-second auto-clear watchdog if link/heartbeat is lost
  if (alertActive && (now - lastAlertRxMs) >= AUTO_CLEAR_TIMEOUT_MS) {
    clearAlert("[WATCHDOG] 60s without Wi-Fi heartbeat or CLEAR -> Auto-clearing alarm (link timeout).");
  }
}
