# ESP32-C6 Village Side Receiver (Elephant & Electric Fence Alert System)

A Wi-Fi UDP-based alert receiver built on the **ESP32-C6** microcontroller. This node sits on the village side, listening for real-time telemetry and emergency packets transmitted from remote perimeter/fence nodes (`fence_node`), triggering visual (LED) and audible (Buzzer) warnings for elephant intrusions and electric fence faults.

---

## Key Features

* **Real-Time UDP Telemetry:** Listens on UDP Port `4210` for lightweight `<CMD>|<node>|<seq>` packets.
* **Multi-Alert Visual Indicators:** Dedicated GPIO outputs for Elephant Detection, Fence Breakage, Voltage Drop, and Zero Voltage states.
* **Pulsing Audible Alarm & Mute Control:** 300ms pulsed buzzer alert for elephant detection with a physical push-button override to silence the buzzer without clearing the visual warning.
* **Heartbeat Watchdog (Auto-Clear):** Automatically clears active alerts if no heartbeat/refresh packet is received within `60 seconds` (`60000 ms`), preventing false alarms during transmitter failure or signal loss.
* **Auto Wi-Fi Reconnection:** Automatically resets outputs and reconnects if the Wi-Fi connection drops.

---

## Hardware & Pinout (ESP32-C6)

The pin mapping is specifically configured for safe, general-purpose GPIOs on the **ESP32-C6** (avoiding strapping and USB pins):

| Component / Signal | ESP32-C6 GPIO | Mode | Description |
| :--- | :---: | :---: | :--- |
| **Red LED** (Elephant Alert) | `GPIO 2` | `OUTPUT` | Solid HIGH when an elephant is detected |
| **Buzzer** (Audible Alarm) | `GPIO 3` | `OUTPUT` | Pulses every 300ms during an elephant alert |
| **Green LED** (Fence Broken) | `GPIO 4` | `OUTPUT` | Solid HIGH when fence continuity is broken |
| **Voltage Drop Indicator** | `GPIO 5` | `OUTPUT` | Solid HIGH when fence voltage drops below threshold |
| **Voltage Zero Indicator** | `GPIO 6` | `OUTPUT` | Solid HIGH when fence power is completely off |
| **Mute Button** | `GPIO 7` | `INPUT_PULLUP` | Connect switch between `GPIO 7` and `GND` to mute buzzer |

> **Note:** Use appropriate current-limiting resistors (e.g., `220Ω` – `330Ω`) in series with all LEDs, and a transistor driver circuit if using a high-current buzzer.

---

## Communication Protocol

The receiver expects UTF-8 string packets over UDP on port **`4210`** formatted as:

```text
<CMD>|<node>|<seq>
