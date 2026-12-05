// ESP32 RECEIVER (Village side) - Wi-Fi UDP receiver, protocol-compatible with
// fence_node.ino / village_node.ino:  "<CMD>|<node>|<seq>"  (node/seq optional)
//
//   ALERT (or ELEPHANT) -> RED LED + BUZZER (pulsing)     variable: sigElephant
//   CLEAR               -> elephant alarm OFF (red + buzzer)
//   FENCE_BROKEN        -> GREEN LED ON                   variable: sigFenceBroken
//   FENCE_OK            -> green LED OFF
//   VOLTAGE_DROP        -> voltage-drop output ON         variable: sigVoltageDrop
//   VOLTAGE_OK          -> voltage-drop output OFF
//   VOLTAGE_ZERO        -> voltage-zero output ON         variable: sigVoltageZero
//   VOLTAGE_RESTORED    -> voltage-zero output OFF
//   CLEAR_ALL           -> everything OFF
//
// Every active signal auto-clears if no heartbeat/refresh within AUTO_CLEAR_TIMEOUT_MS.
// Mute button (GPIO 32 to GND) silences the buzzer only.

#include <WiFi.h>
#include <WiFiUdp.h>
#include "passwords.h"   // WIFI_Name, WIFI_PASSWORD

const char* WIFI_SSID = WIFI_Name;
const char* WIFI_PASS = WIFI_PASSWORD;
const uint16_t UDP_PORT = 4210;

// ---------- OUTPUT PINS (same as village_node.ino for red/buzzer/mute) ----------
#define RED_LED_PIN       25
#define BUZZER_PIN        27
#define MUTE_BTN_PIN      32   // INPUT_PULLUP, switch to GND
#define GREEN_LED_PIN     26
#define VOLTAGE_DROP_PIN  33
#define VOLTAGE_ZERO_PIN  14

const unsigned long BUZZER_PULSE_MS       = 300;
const unsigned long AUTO_CLEAR_TIMEOUT_MS = 60000;
const unsigned long BTN_DEBOUNCE_MS       = 50;

// ---------- SIGNAL VARIABLES ----------
bool sigElephant    = false;   // elephant detected
bool sigFenceBroken = false;   // fence broken
bool sigVoltageDrop = false;   // voltage dropping
bool sigVoltageZero = false;   // voltage fully zero

unsigned long rxElephant = 0, rxFence = 0, rxDrop = 0, rxZero = 0;

bool buzzerMuted = false, buzzerPinOn = false;
unsigned long lastBuzzerToggleMs = 0;
int lastBtnReading = HIGH, stableBtnState = HIGH;
unsigned long lastBtnChangeMs = 0;

WiFiUDP udp;
char packetBuf[256];

void printLedStatus() {
  Serial.printf("[LEDS] RED(GPIO %d): %s | GREEN(GPIO %d): %s | V_DROP(GPIO %d): %s | V_ZERO(GPIO %d): %s\n",
                RED_LED_PIN,      sigElephant    ? "ON" : "OFF",
                GREEN_LED_PIN,    sigFenceBroken ? "ON" : "OFF",
                VOLTAGE_DROP_PIN, sigVoltageDrop ? "ON" : "OFF",
                VOLTAGE_ZERO_PIN, sigVoltageZero ? "ON" : "OFF");
}

void applyOutputs(bool forceLog = false) {
  static bool prevInitialized = false;
  static bool prevElephant = false, prevFenceBroken = false, prevVoltageDrop = false, prevVoltageZero = false;

  digitalWrite(RED_LED_PIN,      sigElephant ? HIGH : LOW);
  digitalWrite(GREEN_LED_PIN,    sigFenceBroken ? HIGH : LOW);
  digitalWrite(VOLTAGE_DROP_PIN, sigVoltageDrop ? HIGH : LOW);
  digitalWrite(VOLTAGE_ZERO_PIN, sigVoltageZero ? HIGH : LOW);
  if (!sigElephant) { buzzerPinOn = false; digitalWrite(BUZZER_PIN, LOW); }

  bool changed = !prevInitialized ||
                 (sigElephant    != prevElephant) ||
                 (sigFenceBroken != prevFenceBroken) ||
                 (sigVoltageDrop != prevVoltageDrop) ||
                 (sigVoltageZero != prevVoltageZero);

  prevElephant    = sigElephant;
  prevFenceBroken = sigFenceBroken;
  prevVoltageDrop = sigVoltageDrop;
  prevVoltageZero = sigVoltageZero;
  prevInitialized = true;

  if (forceLog || changed) {
    printLedStatus();
  }
}

void setElephant(bool on) {
  if (on && !sigElephant) { buzzerMuted = false; lastBuzzerToggleMs = millis(); buzzerPinOn = true; digitalWrite(BUZZER_PIN, HIGH); }
  sigElephant = on;
  if (on) rxElephant = millis();
  applyOutputs(true);
}

void handlePacket(String packet, IPAddress from) {
  packet.trim();
  int sep = packet.indexOf('|');
  String cmd = (sep >= 0) ? packet.substring(0, sep) : packet;
  cmd.trim();
  cmd.toUpperCase();
  unsigned long now = millis();
  Serial.printf("[RX] '%s' from %s\n", packet.c_str(), from.toString().c_str());

  if (cmd == "ALERT" || cmd == "ELEPHANT")      setElephant(true);
  else if (cmd == "CLEAR")                      setElephant(false);
  else if (cmd == "FENCE_BROKEN")  { sigFenceBroken = true;  rxFence = now; applyOutputs(true); }
  else if (cmd == "FENCE_OK")      { sigFenceBroken = false; applyOutputs(true); }
  else if (cmd == "VOLTAGE_DROP")  { sigVoltageDrop = true;  rxDrop = now;  applyOutputs(true); }
  else if (cmd == "VOLTAGE_OK")    { sigVoltageDrop = false; applyOutputs(true); }
  else if (cmd == "VOLTAGE_ZERO")  { sigVoltageZero = true;  rxZero = now;  applyOutputs(true); }
  else if (cmd == "VOLTAGE_RESTORED") { sigVoltageZero = false; applyOutputs(true); }
  else if (cmd == "CLEAR_ALL") {
    sigElephant = sigFenceBroken = sigVoltageDrop = sigVoltageZero = false;
    applyOutputs(true);
  }
  else Serial.println("[RX] Unknown command");
}

void pollMuteButton(unsigned long now) {
  int reading = digitalRead(MUTE_BTN_PIN);
  if (reading != lastBtnReading) { lastBtnChangeMs = now; lastBtnReading = reading; }
  if ((now - lastBtnChangeMs) >= BTN_DEBOUNCE_MS && reading != stableBtnState) {
    stableBtnState = reading;
    if (stableBtnState == LOW && sigElephant && !buzzerMuted) {
      buzzerMuted = true; buzzerPinOn = false; digitalWrite(BUZZER_PIN, LOW);
      Serial.println("[MUTE] Buzzer silenced");
    }
  }
}

void updateBuzzer(unsigned long now) {
  if (!sigElephant || buzzerMuted) return;
  if (now - lastBuzzerToggleMs >= BUZZER_PULSE_MS) {
    lastBuzzerToggleMs = now;
    buzzerPinOn = !buzzerPinOn;
    digitalWrite(BUZZER_PIN, buzzerPinOn ? HIGH : LOW);
  }
}

void connectWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting WiFi");
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.printf("\nIP: %s\n", WiFi.localIP().toString().c_str());
}

void setup() {
  Serial.begin(115200);
  pinMode(RED_LED_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  pinMode(GREEN_LED_PIN, OUTPUT);
  pinMode(VOLTAGE_DROP_PIN, OUTPUT);
  pinMode(VOLTAGE_ZERO_PIN, OUTPUT);
  pinMode(MUTE_BTN_PIN, INPUT_PULLUP);
  applyOutputs();
  connectWiFi();
  udp.begin(UDP_PORT);
  Serial.printf("Listening on UDP %u\n", UDP_PORT);
  printLedStatus();
}

void loop() {
  unsigned long now = millis();

  if (WiFi.status() != WL_CONNECTED) {
    sigElephant = sigFenceBroken = sigVoltageDrop = sigVoltageZero = false;
    applyOutputs();
    connectWiFi();
    udp.begin(UDP_PORT);
    return;
  }

  int size = udp.parsePacket();
  if (size > 0) {
    int len = udp.read(packetBuf, sizeof(packetBuf) - 1);
    if (len > 0) { packetBuf[len] = 0; handlePacket(String(packetBuf), udp.remoteIP()); }
  }

  pollMuteButton(now);
  updateBuzzer(now);

  // Heartbeat watchdog for every signal
  bool changed = false;
  if (sigElephant    && now - rxElephant > AUTO_CLEAR_TIMEOUT_MS) { sigElephant = false;    changed = true; }
  if (sigFenceBroken && now - rxFence    > AUTO_CLEAR_TIMEOUT_MS) { sigFenceBroken = false; changed = true; }
  if (sigVoltageDrop && now - rxDrop     > AUTO_CLEAR_TIMEOUT_MS) { sigVoltageDrop = false; changed = true; }
  if (sigVoltageZero && now - rxZero     > AUTO_CLEAR_TIMEOUT_MS) { sigVoltageZero = false; changed = true; }
  if (changed) { Serial.println("[WATCHDOG] signal timeout -> cleared"); applyOutputs(); }
}