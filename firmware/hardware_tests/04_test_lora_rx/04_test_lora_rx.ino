/*
 * Hardware Test 04: 433 MHz LoRa SX1278 (Ra-02) Receiver (Village ESP32)
 *
 * WARNING: Never power up SX1278 without a 433 MHz antenna (or 17.3 cm wire)
 * attached, and power strictly from 3.3V (never 5V).
 */

#include <SPI.h>
#include <LoRa.h>

// Exact LoRa VSPI pins from village_node.ino
#define LORA_SCK   18
#define LORA_MISO  19
#define LORA_MOSI  23
#define LORA_CS    5
#define LORA_RST   14
#define LORA_DIO0  26

#define ALERT_LED_PIN     25
#define ALERT_BUZZER_PIN  27

#define LORA_FREQ_HZ       433E6
#define LORA_SYNC_WORD     0xF3
#define LORA_SPREAD_FACTOR 7
#define LORA_BANDWIDTH_HZ  125E3

void setup() {
  pinMode(ALERT_LED_PIN, OUTPUT);
  pinMode(ALERT_BUZZER_PIN, OUTPUT);
  digitalWrite(ALERT_LED_PIN, LOW);
  digitalWrite(ALERT_BUZZER_PIN, LOW);

  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== [TEST 04] LoRa SX1278 433 MHz RX (Village Node) ===");

  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_CS);
  LoRa.setPins(LORA_CS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ_HZ)) {
    Serial.println("[FAIL] SX1278 init failed! Check VSPI pins, 3.3V power, and module seating.");
    while (true) delay(1000);
  }

  LoRa.setSyncWord(LORA_SYNC_WORD);
  LoRa.setSpreadingFactor(LORA_SPREAD_FACTOR);
  LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ);

  Serial.println("[PASS] SX1278 RX ready at 433 MHz. Waiting for PING packets...");
}

void loop() {
  int packetSize = LoRa.parsePacket();
  if (packetSize > 0) {
    String payload = "";
    while (LoRa.available()) {
      payload += (char)LoRa.read();
    }
    payload.trim();

    Serial.printf("[RX] '%s' | RSSI: %d dBm | SNR: %.2f dB\n",
                  payload.c_str(), LoRa.packetRssi(), LoRa.packetSnr());

    // Brief visual + 100 ms audible chirp on each received packet
    digitalWrite(ALERT_LED_PIN, HIGH);
    digitalWrite(ALERT_BUZZER_PIN, HIGH);
    delay(100);
    digitalWrite(ALERT_BUZZER_PIN, LOW);
    digitalWrite(ALERT_LED_PIN, LOW);
  }
}
