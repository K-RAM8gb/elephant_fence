"""
Wi-Fi UDP test tool and unit tests for the Village ESP32 receiver
(firmware/village_node/village_node.ino).

Protocol: "<CMD>|<node>|<seq>" on UDP port 4210.

Examples:
    python tests/test_village_udp.py --host 255.255.255.255 --sequence
    python tests/test_village_udp.py --host 192.168.1.50 --cmd ALERT
    python tests/test_village_udp.py --host 192.168.1.50 --interactive
    python -m unittest tests/test_village_udp.py
"""

import argparse
import socket
import time
import unittest


DEFAULT_PORT = 4210
DEFAULT_NODE_ID = "FENCE01"

VALID_COMMANDS = (
    "ALERT",
    "ELEPHANT",
    "CLEAR",
    "FENCE_BROKEN",
    "FENCE_OK",
    "VOLTAGE_DROP",
    "VOLTAGE_OK",
    "VOLTAGE_ZERO",
    "VOLTAGE_RESTORED",
    "CLEAR_ALL",
)

DEFAULT_TEST_SEQUENCE = (
    ("ALERT", "Red LED (GPIO 25) + pulsing Buzzer (GPIO 27) ON"),
    ("CLEAR", "Red LED + Buzzer OFF"),
    ("ELEPHANT", "Alias for ALERT: Red LED + Buzzer ON"),
    ("CLEAR", "Red LED + Buzzer OFF"),
    ("FENCE_BROKEN", "Green LED (GPIO 26) ON"),
    ("FENCE_OK", "Green LED OFF"),
    ("VOLTAGE_DROP", "Voltage-Drop output (GPIO 33) ON"),
    ("VOLTAGE_OK", "Voltage-Drop output OFF"),
    ("VOLTAGE_ZERO", "Voltage-Zero output (GPIO 14) ON"),
    ("VOLTAGE_RESTORED", "Voltage-Zero output OFF"),
    ("ALERT", "Combined check: Red LED + Buzzer ON"),
    ("FENCE_BROKEN", "Combined check: + Green LED ON"),
    ("VOLTAGE_DROP", "Combined check: + Voltage-Drop ON"),
    ("CLEAR_ALL", "All outputs OFF"),
)


def format_village_packet(cmd: str, node_id: str = DEFAULT_NODE_ID, seq: int | str = 1) -> str:
    """Validate and format a `<CMD>|<node>|<seq>` packet for village_node.ino."""
    normalized = cmd.strip().upper()
    if normalized not in VALID_COMMANDS:
        raise ValueError(
            f"Unsupported command {cmd!r}. Valid commands: {', '.join(VALID_COMMANDS)}"
        )
    clean_node = node_id.strip() or DEFAULT_NODE_ID
    return f"{normalized}|{clean_node}|{seq}"


def create_udp_socket(broadcast: bool = True) -> socket.socket:
    """Create a UDP IPv4 socket, enabling SO_BROADCAST when requested."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    if broadcast:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    return sock


def send_village_command(
    host: str,
    cmd: str,
    port: int = DEFAULT_PORT,
    node_id: str = DEFAULT_NODE_ID,
    seq: int | str = 1,
    sock: socket.socket | None = None,
) -> str:
    """Send a formatted UDP command packet to the Village ESP32."""
    payload = format_village_packet(cmd, node_id=node_id, seq=seq)
    owns_socket = sock is None
    active_sock = sock or create_udp_socket(broadcast=True)
    try:
        active_sock.sendto(payload.encode("utf-8"), (host, port))
        return payload
    finally:
        if owns_socket:
            active_sock.close()


def run_sequence(host: str, port: int, node_id: str, delay_s: float) -> None:
    """Walk through every command supported by village_node.ino."""
    print(f"[VILLAGE TEST] Sending full command sequence to {host}:{port} (delay={delay_s:.1f}s)...")
    with create_udp_socket(broadcast=True) as sock:
        for seq, (cmd, expected) in enumerate(DEFAULT_TEST_SEQUENCE, start=1):
            payload = send_village_command(host, cmd, port=port, node_id=node_id, seq=seq, sock=sock)
            print(f"  [{seq:02d}/{len(DEFAULT_TEST_SEQUENCE):02d}] TX -> {payload:<24} | Expect: {expected}")
            if seq < len(DEFAULT_TEST_SEQUENCE) and delay_s > 0:
                time.sleep(delay_s)
    print("[DONE] Full Village ESP32 UDP sequence sent.")


def run_interactive(host: str, port: int, node_id: str) -> None:
    """Interactive prompt to trigger individual Village ESP32 UDP commands."""
    print(f"[VILLAGE TEST] Interactive mode targeting {host}:{port} (node={node_id})")
    print("Commands:")
    for idx, cmd in enumerate(VALID_COMMANDS, start=1):
        print(f"  {idx:2d}. {cmd}")
    print("Type a number, command name, or 'q' to quit.")

    seq = 1
    with create_udp_socket(broadcast=True) as sock:
        while True:
            try:
                raw = input("village-cmd> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not raw:
                continue
            if raw.lower() in {"q", "quit", "exit"}:
                break

            cmd = raw
            if raw.isdigit():
                choice = int(raw)
                if 1 <= choice <= len(VALID_COMMANDS):
                    cmd = VALID_COMMANDS[choice - 1]
                else:
                    print(f"Invalid index {choice}; choose 1..{len(VALID_COMMANDS)}.")
                    continue

            try:
                payload = send_village_command(host, cmd, port=port, node_id=node_id, seq=seq, sock=sock)
                print(f"  TX -> {payload}")
                seq += 1
            except ValueError as exc:
                print(f"  Error: {exc}")


class TestVillageUdpHelpers(unittest.TestCase):
    def test_format_village_packet_normalizes_case(self):
        self.assertEqual(format_village_packet(" alert ", "FENCE01", 7), "ALERT|FENCE01|7")
        self.assertEqual(format_village_packet("voltage_drop", "FENCE02", "WATCHDOG"), "VOLTAGE_DROP|FENCE02|WATCHDOG")

    def test_format_village_packet_rejects_unknown_command(self):
        with self.assertRaises(ValueError):
            format_village_packet("UNKNOWN_CMD")

    def test_all_valid_commands_send_over_loopback_udp(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
            receiver.bind(("127.0.0.1", 0))
            receiver.settimeout(1.0)
            _, port = receiver.getsockname()

            with create_udp_socket(broadcast=False) as sender:
                for idx, cmd in enumerate(VALID_COMMANDS, start=1):
                    sent = send_village_command(
                        "127.0.0.1",
                        cmd,
                        port=port,
                        node_id="FENCE01",
                        seq=idx,
                        sock=sender,
                    )
                    data, _ = receiver.recvfrom(256)
                    self.assertEqual(data.decode("utf-8"), sent)
                    self.assertEqual(sent, f"{cmd}|FENCE01|{idx}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Wi-Fi UDP Test Tool for Village ESP32")
    parser.add_argument("--host", default="255.255.255.255", help="Village ESP32 IP or broadcast address")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="Village ESP32 UDP port (default: 4210)")
    parser.add_argument("--node", default=DEFAULT_NODE_ID, help="Sender node ID in packet (default: FENCE01)")
    parser.add_argument("--cmd", default=None, help="Send a single command (e.g. ALERT, CLEAR, FENCE_BROKEN)")
    parser.add_argument("--seq", default="1", help="Sequence value for --cmd (default: 1)")
    parser.add_argument("--delay", type=float, default=2.5, help="Seconds between sequence steps (default: 2.5)")
    parser.add_argument("--interactive", action="store_true", help="Interactive command prompt")
    args = parser.parse_args()

    if args.interactive:
        run_interactive(args.host, args.port, args.node)
    elif args.cmd is not None:
        payload = send_village_command(args.host, args.cmd, port=args.port, node_id=args.node, seq=args.seq)
        print(f"[VILLAGE TEST] TX -> {args.host}:{args.port} | {payload}")
    else:
        run_sequence(args.host, args.port, args.node, args.delay)


if __name__ == "__main__":
    main()
