"""Capture one call record (AMI "Cdr" event) from a phone system, read-only, for issue #58.

Run it on the Keevah server, because the phone system only accepts manager logins from that address:

    python3 capture_ami_cdr.py 192.168.10.10 5038 <ami-username>

It asks for the AMI password, which is never echoed or saved. It logs in once, waits for call records, and prints
each one with phone numbers masked to their last 3 digits. It stops after the first outbound-looking record, after
3 records, or after 10 minutes, then logs off. Make one outside call from a desk extension while it waits.
Nothing on the phone system is changed.
"""
import getpass
import re
import socket
import sys
import time

WAIT_SECONDS = 600
MAX_RECORDS = 3
NUMBER_FIELDS = {"source", "destination", "callerid", "src", "dst", "dstchannel", "channel", "destinationchannel",
                 "lastdata", "accountcode", "userfield", "callerid(num)", "dnid", "callfrom", "callto"}


def mask(value: str) -> str:
    """Digits beyond the last 3 become x, so the record shows the format without the number."""
    digits = [i for i, ch in enumerate(value) if ch.isdigit()]
    hide = set(digits[:-3])
    return "".join("x" if i in hide else ch for i, ch in enumerate(value))


def read_message(sock: socket.socket, buffer: bytearray) -> dict[str, str] | None:
    while b"\r\n\r\n" not in buffer:
        chunk = sock.recv(4096)
        if not chunk:
            return None
        buffer.extend(chunk)
    raw, _, rest = bytes(buffer).partition(b"\r\n\r\n")
    buffer[:] = rest
    message = {}
    for line in raw.decode("utf-8", "replace").split("\r\n"):
        key, sep, value = line.partition(":")
        if sep:
            message[key.strip()] = value.strip()
    return message


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    host, port, user = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    secret = getpass.getpass("AMI password: ")
    sock = socket.create_connection((host, port), timeout=10)
    buffer = bytearray()
    banner = sock.recv(1024).decode("utf-8", "replace").strip()
    print(f"Connected: {banner}")
    sock.sendall(f"Action: Login\r\nUsername: {user}\r\nSecret: {secret}\r\nEvents: cdr\r\n\r\n".encode())
    reply = read_message(sock, buffer)
    if not reply or reply.get("Response") != "Success":
        print(f"Login refused: {(reply or {}).get('Message', 'no answer')}. Stopping; not retrying.")
        return 1
    print("Logged in. Make one outside call from a desk extension now (it can be short or unanswered)...")
    sock.settimeout(30)
    deadline, seen = time.monotonic() + WAIT_SECONDS, 0
    try:
        while time.monotonic() < deadline and seen < MAX_RECORDS:
            try:
                message = read_message(sock, buffer)
            except socket.timeout:
                sock.sendall(b"Action: Ping\r\n\r\n")
                continue
            if message is None:
                print("The phone system closed the connection.")
                break
            if message.get("Event", "").lower() != "cdr":
                continue
            seen += 1
            print(f"\n--- Call record {seen} ---")
            for key, value in message.items():
                shown = mask(value) if key.lower() in NUMBER_FIELDS or re.fullmatch(r"\+?\d{6,}", value) else value
                print(f"{key}: {shown}")
            if len(re.sub(r"\D", "", message.get("Destination", ""))) > 6:
                break
        if seen == 0:
            print("\nNo call records arrived. The manager user may not be allowed to read call records (CDR).")
    finally:
        try:
            sock.sendall(b"Action: Logoff\r\n\r\n")
        finally:
            sock.close()
    print("\nLogged off. Copy everything from 'Call record' down and paste it back to Claude.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
