# 🧪 Hardware Test 03: Village Node Outputs & Mute Button (ESP32-C6)

This standalone firmware verifies all output indicators (LEDs), the active buzzer pulse pattern, and the debounced mute button on the **ESP32-C6** microcontroller in isolation (without requiring Wi-Fi or LoRa connectivity).

---

## 📌 Hardware Pinout (ESP32-C6)

> **Note:** Standard ESP32 GPIO pins (25, 26, 27, 32, 33) are unavailable on the ESP32-C6. The pinout below is mapped to safe general-purpose GPIOs on the **ESP32-C6 DevKit**.

| Component | ESP32-C6 Pin | Mode / Active State | Wiring Instructions |
| :--- | :--- | :--- | :--- |
| **Red LED** (Elephant Alert) | `GPIO 2` | `OUTPUT` (Active-HIGH) | Anode (+) → `220Ω–330Ω` Resistor → `GPIO 2`; Cathode (-) → `GND` |
| **Green LED** (Fence Broken) | `GPIO 3` | `OUTPUT` (Active-HIGH) | Anode (+) → `220Ω–330Ω` Resistor → `GPIO 3`; Cathode (-) → `GND` |
| **Active Buzzer** | `GPIO 4` | `OUTPUT` (300ms Pulse) | Positive (+) → `GPIO 4`; Negative (-) → `GND` |
| **Mute Button** | `GPIO 5` | `INPUT_PULLUP` (Active-LOW) | One leg → `GPIO 5`; Other leg → `GND` *(No external resistor needed)* |
| **Voltage Drop LED** | `GPIO 6` | `OUTPUT` (Active-HIGH) | Anode (+) → `220Ω–330Ω` Resistor → `GPIO 6`; Cathode (-) → `GND` |
| **Voltage Zero LED** | `GPIO 7` | `OUTPUT` (Active-HIGH) | Anode (+) → `220Ω–330Ω` Resistor → `GPIO 7`; Cathode (-) → `GND` |

---

## ⚙️ Arduino IDE Configuration

Before compiling and uploading the sketch to the **ESP32-C6**, ensure the following settings are configured in the Arduino IDE:

1. **Board Manager:** Install `esp32` by Espressif Systems (**v3.0.0 or later**).
2. **Board:** `Tools` → `Board` → `esp32` → **`ESP32C6 Dev Module`**
3. **USB CDC On Boot:** `Tools` → `USB CDC On Boot` → **`Enabled`** *(Required for Serial Monitor output)*
4. **Serial Monitor Baud Rate:** **`115200`**

---

## 🔄 Test Sequence Behavior

Once powered on, the firmware cycles through **6 test steps** automatically every **3 seconds**:

| Step | State Name | Active Outputs | Expected Behavior |
| :--- | :--- | :--- | :--- |
| **1/6** | `ELEPHANT ALERT` | Red LED (`GPIO 2`) + Buzzer (`GPIO 4`) | Red LED stays ON; Buzzer pulses every `300 ms`. |
| **2/6** | `FENCE BROKEN` | Green LED (`GPIO 3`) | Only Green LED turns ON. |
| **3/6** | `VOLTAGE DROP` | V-Drop LED (`GPIO 6`) | Only Voltage Drop indicator turns ON. |
| **4/6** | `VOLTAGE ZERO` | V-Zero LED (`GPIO 7`) | Only Voltage Zero indicator turns ON. |
| **5/6** | `ALL SIGNALS ON` | All LEDs + Buzzer | All 4 LEDs turn ON simultaneously; Buzzer pulses. |
| **6/6** | `CLEAR ALL` | None | All LEDs and Buzzer turn OFF before restarting from Step 1. |

### 🔇 Mute Button Verification (`GPIO 5`)
* During **Step 1/6** or **Step 5/6** (while the buzzer is pulsing), press the push button connected between `GPIO 5` and `GND`.
* **Expected Result:** The buzzer stops immediately, and `[MUTE] Button pressed (GPIO 5 = LOW) -> Buzzer silenced` is logged to the Serial Monitor. The buzzer automatically re-arms on the next alert cycle.
