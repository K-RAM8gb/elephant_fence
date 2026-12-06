// ESP32-C6 RECEIVER WITH LIVE WEB DASHBOARD
// Protocol: "<CMD>|<node>|<seq>"

#include <WiFi.h>
#include <WiFiUdp.h>
#include <WebServer.h>
#include "passwords.h"   // WIFI_Name, WIFI_PASSWORD

const char* WIFI_SSID = WIFI_Name;
const char* WIFI_PASS = WIFI_PASSWORD;
const uint16_t UDP_PORT = 4210;

// ---------- ESP32-C6 SAFE PINS ----------
#define RED_LED_PIN       2    // Red LED (Elephant Alert)
#define BUZZER_PIN        3    // Buzzer
#define GREEN_LED_PIN     4    // Green LED (Fence Broken)
#define VOLTAGE_DROP_PIN  5    // Voltage Drop Indicator
#define VOLTAGE_ZERO_PIN  6    // Voltage Zero Indicator
#define MUTE_BTN_PIN      7    // Mute Button (INPUT_PULLUP, switch to GND)

const unsigned long BUZZER_PULSE_MS       = 300;
const unsigned long AUTO_CLEAR_TIMEOUT_MS = 60000;
const unsigned long BTN_DEBOUNCE_MS       = 50;

// ---------- SIGNAL & TELEMETRY VARIABLES ----------
bool sigElephant    = false;
bool sigFenceBroken = false;
bool sigVoltageDrop = false;
bool sigVoltageZero = false;

unsigned long rxElephant = 0, rxFence = 0, rxDrop = 0, rxZero = 0;

String lastRawPacket = "None yet";
String lastSenderIP  = "-";
String lastNodeName  = "-";
String lastSeqNum    = "-";
unsigned long lastPacketMs = 0;

bool buzzerMuted = false, buzzerPinOn = false;
unsigned long lastBuzzerToggleMs = 0;
int lastBtnReading = HIGH, stableBtnState = HIGH;
unsigned long lastBtnChangeMs = 0;

WiFiUDP udp;
WebServer server(80);
char packetBuf[256];

// ---------- HTML DASHBOARD PAGE ----------
const char INDEX_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Village Fence & Elephant Monitor</title>
  <style>
    body { font-family: 'Segoe UI', sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 20px; }
    .container { max-width: 750px; margin: auto; }
    h1 { text-align: center; font-size: 1.5rem; margin-bottom: 5px; color: #38bdf8; }
    .sub { text-align: center; font-size: 0.85rem; color: #94a3b8; margin-bottom: 20px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 15px; margin-bottom: 20px; }
    .card { background: #1e293b; border-radius: 12px; padding: 18px; text-align: center; border: 2px solid #334155; transition: 0.3s; }
    .card h3 { margin: 0 0 10px; font-size: 0.95rem; color: #cbd5e1; }
    .badge { display: inline-block; padding: 6px 14px; border-radius: 20px; font-weight: bold; font-size: 0.9rem; }
    .ok { background: #065f46; color: #34d399; }
    .danger { background: #991b1b; color: #fca5a5; animation: pulse 1s infinite; }
    .warn { background: #92400e; color: #fcd34d; }
    .card.active-danger { border-color: #ef4444; box-shadow: 0 0 15px rgba(239,68,68,0.4); }
    .card.active-warn { border-color: #f59e0b; }
    @keyframes pulse { 0% { opacity: 1; } 50% { opacity: 0.6; } 100% { opacity: 1; } }
    .panel { background: #1e293b; border-radius: 12px; padding: 18px; margin-bottom: 20px; border: 1px solid #334155; }
    .panel h3 { margin-top: 0; font-size: 1rem; color: #38bdf8; border-bottom: 1px solid #334155; padding-bottom: 8px; }
    .row { display: flex; justify-content: space-between; padding: 6px 0; font-size: 0.9rem; border-bottom: 1px dashed #334155; }
    .row:last-child { border-bottom: none; }
    .btns { display: flex; gap: 12px; justify-content: center; }
    button { padding: 12px 20px; border: none; border-radius: 8px; font-weight: bold; cursor: pointer; font-size: 0.95rem; }
    .btn-mute { background: #f59e0b; color: #000; }
    .btn-clear { background: #ef4444; color: #fff; }
    button:active { transform: scale(0.97); }
  </style>
</head>
<body>
  <div class="container">
    <h1>🐘 Village Alert Receiver</h1>
    <div class="sub">ESP32-C6 Live Telemetry Dashboard (UDP Port 4210)</div>

    <div class="grid">
      <div class="card" id="c-ele">
        <h3>Elephant Alert</h3>
        <span class="badge ok" id="s-ele">CLEAR</span>
      </div>
      <div class="card" id="c-fence">
        <h3>Fence Wire</h3>
        <span class="badge ok" id="s-fence">INTACT</span>
      </div>
      <div class="card" id="c-vdrop">
        <h3>Voltage Drop</h3>
        <span class="badge ok" id="s-vdrop">NORMAL</span>
      </div>
      <div class="card" id="c-vzero">
        <h3>Fence Power</h3>
        <span class="badge ok" id="s-vzero">ACTIVE</span>
      </div>
    </div>

    <div class="panel">
      <h3>📡 Last Received Packet Info</h3>
      <div class="row"><span>Raw Packet:</span><strong id="p-raw">-</strong></div>
      <div class="row"><span>Source Node:</span><strong id="p-node">-</strong></div>
      <div class="row"><span>Sequence #:</span><strong id="p-seq">-</strong></div>
      <div class="row"><span>Sender IP:</span><strong id="p-ip">-</strong></div>
      <div class="row"><span>Last Seen:</span><strong id="p-ago">-</strong></div>
      <div class="row"><span>Buzzer State:</span><strong id="p-buz">-</strong></div>
    </div>

    <div class="btns">
      <button class="btn-mute" onclick="sendAction('/mute')">🔇 Mute Buzzer</button>
      <button class="btn-clear" onclick="sendAction('/clear')">✖ Clear All Alerts</button>
    </div>
  </div>

  <script>
    function updateCard(cardId, badgeId, isAlert, alertText, okText, styleType) {
      const card = document.getElementById(cardId);
      const badge = document.getElementById(badgeId);
      card.className = 'card' + (isAlert ? (styleType === 'danger' ? ' active-danger' : ' active-warn') : '');
      badge.className = 'badge ' + (isAlert ? styleType : 'ok');
      badge.innerText = isAlert ? alertText : okText;
    }

    async function fetchStatus() {
      try {
        const res = await fetch('/status');
        const d = await res.json();
        updateCard('c-ele', 's-ele', d.elephant, 'DETECTED!', 'CLEAR', 'danger');
        updateCard('c-fence', 's-fence', d.fenceBroken, 'BROKEN!', 'INTACT', 'warn');
        updateCard('c-vdrop', 's-vdrop', d.voltageDrop, 'LOW VOLT!', 'NORMAL', 'warn');
        updateCard('c-vzero', 's-vzero', d.voltageZero, 'ZERO POWER!', 'ACTIVE', 'danger');

        document.getElementById('p-raw').innerText = d.raw;
        document.getElementById('p-node').innerText = d.node;
        document.getElementById('p-seq').innerText = d.seq;
        document.getElementById('p-ip').innerText = d.ip;
        document.getElementById('p-ago').innerText = d.ago;
        document.getElementById('p-buz').innerText = d.buzzer;
      } catch (e) { console.log(e); }
    }

    async function sendAction(url) {
      await fetch(url);
      fetchStatus();
    }

    setInterval(fetchStatus, 1000);
    fetchStatus();
  </script>
</body>
</html>
)rawliteral";

// ---------- OUTPUT & LOGIC FUNCTIONS ----------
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

  if (forceLog || changed) printLedStatus();
}

void setElephant(bool on) {
  if (on && !sigElephant) { 
    buzzerMuted = false; 
    lastBuzzerToggleMs = millis(); 
    buzzerPinOn = true; 
    digitalWrite(BUZZER_PIN, HIGH); 
  }
  sigElephant = on;
  if (on) rxElephant = millis();
  applyOutputs(true);
}

void handlePacket(String packet, IPAddress from) {
  packet.trim();
  lastRawPacket = packet;
  lastSenderIP  = from.toString();
  lastPacketMs  = millis();

  // Parse "<CMD>|<node>|<seq>"
  int sep1 = packet.indexOf('|');
  String cmd = (sep1 >= 0) ? packet.substring(0, sep1) : packet;
  
  if (sep1 >= 0) {
    int sep2 = packet.indexOf('|', sep1 + 1);
    if (sep2 >= 0) {
      lastNodeName = packet.substring(sep1 + 1, sep2);
      lastSeqNum   = packet.substring(sep2 + 1);
    } else {
      lastNodeName = packet.substring(sep1 + 1);
      lastSeqNum   = "-";
    }
  } else {
    lastNodeName = "-";
    lastSeqNum   = "-";
  }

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

// ---------- WEB SERVER HANDLERS ----------
void handleRoot() {
  server.send(200, "text/html", INDEX_HTML);
}

void handleStatus() {
  String ago = (lastPacketMs == 0) ? "Never" : String((millis() - lastPacketMs) / 1000) + "s ago";
  String buzState = !sigElephant ? "OFF" : (buzzerMuted ? "MUTED" : "SOUNDING");

  String json = "{";
  json += "\"elephant\":"    + String(sigElephant ? "true" : "false") + ",";
  json += "\"fenceBroken\":" + String(sigFenceBroken ? "true" : "false") + ",";
  json += "\"voltageDrop\":" + String(sigVoltageDrop ? "true" : "false") + ",";
  json += "\"voltageZero\":" + String(sigVoltageZero ? "true" : "false") + ",";
  json += "\"raw\":\""       + lastRawPacket + "\",";
  json += "\"node\":\""      + lastNodeName + "\",";
  json += "\"seq\":\""       + lastSeqNum + "\",";
  json += "\"ip\":\""        + lastSenderIP + "\",";
  json += "\"ago\":\""       + ago + "\",";
  json += "\"buzzer\":\""    + buzState + "\"";
  json += "}";
  server.send(200, "application/json", json);
}

void handleMute() {
  if (sigElephant) {
    buzzerMuted = true;
    buzzerPinOn = false;
    digitalWrite(BUZZER_PIN, LOW);
    Serial.println("[WEB] Buzzer muted");
  }
  server.send(200, "text/plain", "OK");
}

void handleClearAll() {
  sigElephant = sigFenceBroken = sigVoltageDrop = sigVoltageZero = false;
  applyOutputs(true);
  Serial.println("[WEB] All alerts cleared");
  server.send(200, "text/plain", "OK");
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
  Serial.printf("\nConnected! Open Dashboard at: http://%s\n", WiFi.localIP().toString().c_str());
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

  // Start Web Server
  server.on("/", handleRoot);
  server.on("/status", handleStatus);
  server.on("/mute", handleMute);
  server.on("/clear", handleClearAll);
  server.begin();

  Serial.printf("Listening on UDP %u & HTTP 80\n", UDP_PORT);
  printLedStatus();
}

void loop() {
  unsigned long now = millis();

  if (WiFi.status() != WL_CONNECTED) {
    sigElephant = sigFenceBroken = sigVoltageDrop = sigVoltageZero = false;
    applyOutputs();
    connectWiFi();
    udp.begin(UDP_PORT);
    server.begin();
    return;
  }

  server.handleClient();

  int size = udp.parsePacket();
  if (size > 0) {
    int len = udp.read(packetBuf, sizeof(packetBuf) - 1);
    if (len > 0) { packetBuf[len] = 0; handlePacket(String(packetBuf), udp.remoteIP()); }
  }

  pollMuteButton(now);
  updateBuzzer(now);

  // Heartbeat watchdog
  bool changed = false;
  if (sigElephant    && now - rxElephant > AUTO_CLEAR_TIMEOUT_MS) { sigElephant = false;    changed = true; }
  if (sigFenceBroken && now - rxFence    > AUTO_CLEAR_TIMEOUT_MS) { sigFenceBroken = false; changed = true; }
  if (sigVoltageDrop && now - rxDrop     > AUTO_CLEAR_TIMEOUT_MS) { sigVoltageDrop = false; changed = true; }
  if (sigVoltageZero && now - rxZero     > AUTO_CLEAR_TIMEOUT_MS) { sigVoltageZero = false; changed = true; }
  if (changed) { Serial.println("[WATCHDOG] signal timeout -> cleared"); applyOutputs(); }
}
