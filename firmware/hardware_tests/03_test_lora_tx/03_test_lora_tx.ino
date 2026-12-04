/*
 * Hardware Test 03: 433 MHz LoRa SX1278 (Ra-02) Transmitter (Fence ESP32-S3)
 *
 * WARNING: Never power up SX1278 without a 433 MHz antenna (or 17.3 cm wire)
 * attached, and power strictly from 3.3V (never 5V).
 */

#include <SPI.h>
#include <LoRa.h>

// Conflict-free LoRa SPI pins from fence_node.ino (avoids microSD 38-40 & camera 4-13, 15-18)
#define LORA_SCK   14
#define LORA_MISO  21
#define LORA_MOSI  47
#define LORA_CS    41
#define LORA_RST   42
#define LORA_DIO0  1

#define LORA_FREQ_HZ       433E6
#define LORA_SYNC_WORD     0xF3
#define LORA_SPREAD_FACTOR 7
#define LORA_BANDWIDTH_HZ  125E3
#define LORA_TX_POWER_DBM  10

unsigned long pingCounter = 0;

void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n=== [TEST 03] LoRa SX1278 433 MHz TX (Fence Node) ===");

  SPI.begin(LORA_SCK, LORA_MISO, LORA_MOSI, LORA_CS);
  LoRa.setPins(LORA_CS, LORA_RST, LORA_DIO0);

  if (!LoRa.begin(LORA_FREQ_HZ)) {
    Serial.println("[FAIL] SX1278 init failed! Check SPI pins, 3.3V power, and module seating.");
    while (true) delay(1000);
  }

  LoRa.setSyncWord(LORA_SYNC_WORD);
  LoRa.setSpreadingFactor(LORA_SPREAD_FACTOR);
  LoRa.setSignalBandwidth(LORA_BANDWIDTH_HZ);
  LoRa.setTxPower(LORA_TX_POWER_DBM);

  Serial.println("[PASS] SX1278 TX ready at 433 MHz. Sending PING every 2s...");
}

void loop() {
  pingCounter++;
  String msg = "PING|FENCE01|" + String(pingCounter);

  LoRa.beginPacket();
  LoRa.print(msg);
  int txOk = LoRa.endPacket();

  if (txOk) {
    Serial.printf("[TX OK] %s\n", msg.c_str());
  } else {
    Serial.printf("[TX FAIL] %s\n", msg.c_str());
  }

  delay(2000);
}
