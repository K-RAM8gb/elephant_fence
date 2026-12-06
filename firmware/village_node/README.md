Markdown# ESP32-C6 Village Side Receiver with Live Web Dashboard

A Wi-Fi UDP telemetry receiver and real-time web dashboard built on the **ESP32-C6** microcontroller. Designed for village-side perimeter monitoring, this node listens for emergency packets from remote fence nodes (`fence_node`), activates physical visual/audible alarms, and hosts an interactive web dashboard accessible from any phone or PC on the local network.

---

## Key Features

* **Live Web Dashboard (HTTP Port 80):** Built-in responsive web UI that polls `/status` every `1 second` via AJAX/JSON to display live alert states, source node ID, sequence numbers, sender IP, and elapsed time without page reloads.
* **Remote Web Controls:** Silence the buzzer (`/mute`) or reset all active alarms (`/clear`) directly from the browser dashboard.
* **Real-Time UDP Telemetry:** Listens on UDP Port `4210` for lightweight `<CMD>|<node>|<seq>` packets.
* **Multi-Alert Physical Outputs:** Dedicated GPIO pins for Elephant Detection (Red LED), Fence Breakage (Green LED), Voltage Drop, and Zero Voltage indicators.
* **Pulsing Audible Alarm & Physical Mute:** 300ms pulsed buzzer alert for elephant detection with a hardware push-button override (`GPIO 7`) to mute the buzzer locally.
* **Heartbeat Watchdog (Auto-Clear):** Automatically clears active alerts if no heartbeat/refresh packet is received within `60 seconds` (`60000 ms`), preventing stale alarms during transmitter or link failure.
* **Auto Wi-Fi Reconnection:** Resets outputs and automatically reconnects both UDP and HTTP servers if Wi-Fi drops.

---

## Hardware & Pinout (ESP32-C6)

Configured using safe, general-purpose GPIOs on the **ESP32-C6** (avoiding strapping and USB pins):

| Component / Signal | ESP32-C6 GPIO | Mode | Description |
| :--- | :---: | :---: | :--- |
| **Red LED** (Elephant Alert) | `GPIO 2` | `OUTPUT` | Solid HIGH when an elephant is detected |
| **Buzzer** (Audible Alarm) | `GPIO 3` | `OUTPUT` | Pulses every 300ms during an elephant alert |
| **Green LED** (Fence Broken) | `GPIO 4` | `OUTPUT` | Solid HIGH when fence continuity is broken |
| **Voltage Drop Indicator** | `GPIO 5` | `OUTPUT` | Solid HIGH when fence voltage drops below threshold |
| **Voltage Zero Indicator** | `GPIO 6` | `OUTPUT` | Solid HIGH when fence power is completely off |
| **Mute Button** | `GPIO 7` | `INPUT_PULLUP` | Connect switch between `GPIO 7` and `GND` to mute buzzer |

> **Hardware Tip:** Place `220Ω` – `330Ω` current-limiting resistors in series with each LED, and use an NPN transistor driver (e.g., 2N2222 / BC547) if driving a high-current buzzer.

---

## Communication & Web API

### 1. UDP Telemetry Protocol (Port `4210`)
Incoming UTF-8 UDP packets follow the format:
```text
<CMD>|<node>|<seq>
(Fields |<node>|<seq> are optional; if provided, they are parsed and displayed on the web dashboard).CommandAction / Output BehaviorALERT or ELEPHANTTurns ON Red LED (GPIO 2) and starts pulsing Buzzer (GPIO 3).CLEARTurns OFF Red LED and stops Buzzer.FENCE_BROKENTurns ON Green LED (GPIO 4).FENCE_OKTurns OFF Green LED (GPIO 4).VOLTAGE_DROPSets Voltage Drop output (GPIO 5) HIGH.VOLTAGE_OKSets Voltage Drop output (GPIO 5) LOW.VOLTAGE_ZEROSets Voltage Zero output (GPIO 6) HIGH.VOLTAGE_RESTOREDSets Voltage Zero output (GPIO 6) LOW.CLEAR_ALLResets all alert states and turns OFF all outputs.2. HTTP Web Endpoints (Port 80)EndpointMethodDescription/GETServes the live HTML/CSS/JS monitoring dashboard./statusGETReturns real-time system state and last packet metadata in JSON format./muteGETSilences the buzzer without clearing visual LED alerts./clearGETClears all active alerts and resets all outputs.Setup & Installation1. PrerequisitesArduino IDE (v2.x recommended) or PlatformIOESP32 Board Package by Espressif Systems (v3.0.0 or later for ESP32-C6 support)Built-in libraries only: WiFi.h, WiFiUdp.h, WebServer.h (no third-party libraries required)2. Wi-Fi ConfigurationCreate a passwords.h file in the same folder as your .ino file:C++#ifndef PASSWORDS_H
#define PASSWORDS_H

#define WIFI_Name     "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

#endif
3. Flashing the FirmwareOpen the .ino sketch in Arduino IDE.Select Tools > Board > esp32 > ESP32C6 Dev Module.Select the assigned COM Port and click Upload.Accessing the Dashboard & TestingOpen the Serial Monitor at 115200 baud after flashing.Note the IP address printed on connection:PlaintextConnected! Open Dashboard at: [http://192.168.](http://192.168.)x.x
Open http://192.168.x.x in any web browser connected to the same Wi-Fi network.Send a test UDP packet from a PC on the network using netcat (nc) or Packet Sender:Bash# Simulate an elephant alert from node1
echo -n "ALERT|node1|101" | nc -u -w1 192.168.x.x 4210

# Clear all alerts
echo -n "CLEAR_ALL" | nc -u -w1 192.168.x.x 4210
