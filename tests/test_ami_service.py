"""AmiClient.action_list: actions whose reply is a list of events (PJSIPShowEndpoint, PJSIPShowRegistrationsOutbound)."""
import asyncio
from collections.abc import Callable

import pytest

from backend.services.ami_service import AmiClient, AmiError


class ListingAmi:
    """Answers Login and Logoff, and replies to listed actions with an event list, the way Asterisk does: a
    Response with "EventList: start", the events (with someone else's event mixed in), then a "...Complete" event.

    A list may be a function of the request (e.g. per Endpoint); a string from it, or an entry in `errors`, is
    sent as an error reply with that message. Actions in `unfinished` never send their Complete event; actions in
    `hang_up` close the connection after the first event."""

    def __init__(self, lists: dict[str, list | Callable[[dict], list | str]], errors: dict[str, str] | None = None,
                 unfinished: set[str] = frozenset(), hang_up: set[str] = frozenset()):
        self.lists, self.errors = lists, errors or {}
        self.unfinished, self.hang_up = unfinished, hang_up
        self.actions: list[dict[str, str]] = []
        self.server = None
        self.port = 0

    async def start(self) -> int:
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        self.server.close()
        await self.server.wait_closed()

    @staticmethod
    def _block(fields: dict[str, str]) -> bytes:
        return ("".join(f"{k}: {v}\r\n" for k, v in fields.items()) + "\r\n").encode()

    async def _handle(self, reader, writer):
        writer.write(b"Asterisk Call Manager/7.0.3\r\n")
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
                if action == "Logoff":
                    writer.write(self._block({"Response": "Goodbye", "ActionID": aid}))
                    await writer.drain()
                    break
                entry = self.errors.get(action, self.lists.get(action))
                events = entry(msg) if callable(entry) else entry
                if isinstance(events, str):
                    writer.write(self._block({"Response": "Error", "ActionID": aid, "Message": events}))
                elif events is not None:
                    writer.write(self._block({"Response": "Success", "ActionID": aid, "EventList": "start",
                                              "Message": "Following are Events for each object"}))
                    for event in events:
                        writer.write(self._block({**event, "ActionID": aid}))
                        if action in self.hang_up:
                            await writer.drain()
                            return  # the finally closes the connection mid-list
                        # Another action's event in the middle of the list: never part of this reply.
                        writer.write(self._block({"Event": "PeerStatus", "ActionID": "someone-else"}))
                    if action not in self.unfinished:
                        writer.write(self._block({"Event": f"{action}Complete", "ActionID": aid,
                                                  "EventList": "Complete", "ListItems": str(len(events))}))
                else:
                    writer.write(self._block({"Response": "Success", "ActionID": aid, "Message": "ok"}))
                await writer.drain()
        finally:
            writer.close()


@pytest.fixture
async def listing_ami():
    server = ListingAmi({
        "PJSIPShowEndpoint": [
            {"Event": "EndpointDetail", "ObjectName": "globex-trunk", "Context": "from-globex"},
            {"Event": "ContactStatusDetail", "AOR": "globex-trunk", "Status": "Reachable"},
        ],
        "PJSIPShowRegistrationsOutbound": [],
    }, errors={"PJSIPShowContacts": "Permission denied"})
    await server.start()
    yield server
    await server.stop()


async def test_action_list_collects_events_until_complete(listing_ami):
    async with AmiClient("127.0.0.1", listing_ami.port, "keevah", "pw") as ami:
        events = await ami.action_list("PJSIPShowEndpoint", Endpoint="globex-trunk")
        assert [e["Event"] for e in events] == ["EndpointDetail", "ContactStatusDetail"]
        assert events[0]["Context"] == "from-globex" and events[1]["Status"] == "Reachable"
        # An empty list is a list, not an error; and the connection is still in step afterwards.
        assert await ami.action_list("PJSIPShowRegistrationsOutbound") == []
        assert (await ami.action("Ping"))["Response"] == "Success"
        # A refused list raises with Asterisk's message.
        with pytest.raises(AmiError, match="Permission denied"):
            await ami.action_list("PJSIPShowContacts")
    sent = [a for a in listing_ami.actions if a["Action"] == "PJSIPShowEndpoint"]
    assert sent[0]["Endpoint"] == "globex-trunk"


async def test_action_list_refuses_header_injection(listing_ami):
    async with AmiClient("127.0.0.1", listing_ami.port, "keevah", "pw") as ami:
        with pytest.raises(AmiError):
            await ami.action_list("PJSIPShowEndpoint", Endpoint="x\r\nAction: Originate")
    assert not any(a.get("Action") == "Originate" for a in listing_ami.actions)


ENDPOINT = {"PJSIPShowEndpoint": [{"Event": "EndpointDetail", "ObjectName": "t"},
                                  {"Event": "ContactStatusDetail", "AOR": "t", "Status": "Reachable"}]}


async def test_action_list_times_out_without_its_complete_event():
    server = ListingAmi(ENDPOINT, unfinished={"PJSIPShowEndpoint"})
    await server.start()
    try:
        async with AmiClient("127.0.0.1", server.port, "keevah", "pw", timeout=0.3) as ami:
            with pytest.raises(TimeoutError):
                await ami.action_list("PJSIPShowEndpoint", Endpoint="t")
    finally:
        await server.stop()


async def test_action_list_raises_when_the_connection_closes_mid_list():
    server = ListingAmi(ENDPOINT, hang_up={"PJSIPShowEndpoint"})
    await server.start()
    try:
        async with AmiClient("127.0.0.1", server.port, "keevah", "pw", timeout=2) as ami:
            with pytest.raises(AmiError, match="connection closed"):
                await ami.action_list("PJSIPShowEndpoint", Endpoint="t")
    finally:
        await server.stop()
