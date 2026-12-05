"""A fake S-Series AMI server that streams `Cdr` events, and one real event to stream through it."""
import asyncio

# The Cdr event captured from a Yeastar S-Series (2026-12-04): extension 201 rang an outside mobile, unanswered.
# Numbers are masked in the capture, so three fields are filled in: the destination assumes the outside-line prefix
# is 9 and the 10-digit local mobile is 0501234140 (the live check on the S-Series confirms the prefix), and the two
# channels get plain names. Every other field is as captured.
REAL_CDR: dict[str, str] = {
    "Event": "Cdr",
    "Privilege": "cdr,all",
    "Source": "201",
    "Destination": "90501234140",
    "DestinationContext": "General_DLPN_DialPlan201",
    "CallerID": '"xxx" <201>',
    "Channel": "PJSIP/201-00001e4e",
    "DestinationChannel": "PJSIP/trunk-SIP-TRUNK-endpoint-00001e4f",
    "LastApplication": "Dial",
    "LastData": "PJSIP/xxxxxxx140@trunk-SIP-TRUNK-endpoint,,tTKkWwXxb(add_diversion,...",
    "StartTime": "2026-12-04 17:34:59",
    "AnswerTime": "",
    "EndTime": "2026-12-04 17:35:35",
    "Duration": "35",
    "BillableSeconds": "0",
    "Disposition": "NO ANSWER",
    "UniqueID": "1796391299.11477",
    "LinkedID": "1796391299.11477",
    "UserField": "Outbound",
}


class CdrAmi:
    """Speaks enough AMI for a Cdr listener: banner, Login (any username, the secret "s3cret"), Ping and Logoff.
    `push` sends an event to every open connection; `drop` closes them."""

    def __init__(self, secret: str = "s3cret") -> None:
        self.secret = secret
        self.logins: list[dict] = []
        self.actions: list[dict] = []
        self.refuse = False
        self.answer_pings = True
        self.connected = asyncio.Event()
        self.pings = 0
        self.port = 0
        self.server: asyncio.Server | None = None
        self._writers: set[asyncio.StreamWriter] = set()

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        self.drop()
        self.server.close()
        await self.server.wait_closed()

    def push(self, event: dict) -> None:
        data = ("".join(f"{k}: {v}\r\n" for k, v in event.items()) + "\r\n").encode()
        for writer in list(self._writers):
            writer.write(data)

    def drop(self) -> None:
        for writer in list(self._writers):
            writer.close()
        self._writers.clear()

    async def _handle(self, reader, writer):
        self._writers.add(writer)
        writer.write(b"Asterisk Call Manager/2.8.0\r\n")
        authed = False
        try:
            while True:
                msg = {}
                while (line := (await reader.readline()).decode().rstrip("\r\n")):
                    key, _, value = line.partition(": ")
                    msg[key] = value
                if not msg:
                    break
                self.actions.append(msg)
                action, aid = msg.get("Action"), msg.get("ActionID", "")
                if action == "Login":
                    self.logins.append(msg)
                    authed = not self.refuse and msg.get("Secret") == self.secret
                    reply = "Success\r\nMessage: Authentication accepted" if authed else (
                        "Error\r\nMessage: Authentication failed")
                    writer.write(f"Response: {reply}\r\nActionID: {aid}\r\n\r\n".encode())
                    if authed:
                        self.connected.set()
                elif action == "Logoff":
                    writer.write(f"Response: Goodbye\r\nActionID: {aid}\r\n\r\n".encode())
                    await writer.drain()
                    break
                elif action == "Ping":
                    self.pings += 1
                    if self.answer_pings:
                        writer.write(f"Response: Success\r\nActionID: {aid}\r\nPing: Pong\r\n\r\n".encode())
                else:
                    writer.write(f"Response: Error\r\nActionID: {aid}\r\nMessage: Not supported\r\n\r\n".encode())
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            self._writers.discard(writer)
            writer.close()
