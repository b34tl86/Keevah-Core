"""Fakes for the meetings tests: FakeRooms stands in for telephony.rooms.AsteriskRooms."""
import asyncio

from telephony.consult import ConsultResult
from telephony.rooms import RoomMember


def member(channel="PJSIP/acme-pbx-0000001", uniqueid="1760000000.1", number="1001", name="Sam"):
    return RoomMember(channel=channel, uniqueid=uniqueid, number=number, name=name)


class FakeRooms:
    """Plays Asterisk's ConfBridge side. ring_in rings `dial` (answer[dial]: True, the default, = they pick up; False
    = no answer; ring_gate, an asyncio.Event, holds the ring until it is set so a test can cancel while it rings).
    Once answered, on_ring(consult_id, dial) plays the leg on its own, as [keevah-meeting] would, through the
    ConsultContext in `consults.opened` (as FakeTransferer does in tests/test_call_session.py): by default the leg
    reaches /consult unless reaches_consult is False ("answered but never reached /consult"), a person is or isn't
    heard (person), and decides (decision: "accepted", "declined" or "no_answer"; None = never decides, until the
    caller's side closes the consult). A yes finishes as "accept" only once the consult has an on_bridge, as in life.
    Replace on_ring to play something else."""

    def __init__(self, consults=None, *, answer=None, decision="accepted", person=True, reaches_consult=True,
                 wants_notes=False, ring_gate=None):
        self.consults = consults  # anything with an `opened` dict of consult_id -> ConsultContext
        self.answer: dict[str, bool] = answer or {}
        self.decision, self.person, self.reaches_consult, self.wants_notes = decision, person, reaches_consult, wants_notes
        self.ring_gate: asyncio.Event | None = ring_gate
        self.members_by_room: dict[str, list[RoomMember]] = {}
        self.fail_members = False  # members() and rooms() answer None: Asterisk couldn't say
        self.rung: list[dict] = []  # one per ring_in: trunk, dial, room, consult_id, label, channel_id, ring_timeout
        self.moved: list[tuple[str, str]] = []  # (channel, room)
        self.hung_up: list[str] = []  # channels and channel ids, including legs hung up because the ring was cancelled
        self.cancelled: list[str] = []  # channel ids of rings given up while they rang
        self.leg_results: list[str] = []  # what each leg's dialplan was told: "accept" or "decline"
        self.ok = True  # move_in and hang_up's answer
        self.on_ring = self.play_leg
        self._legs: set[asyncio.Task] = set()

    async def ring_in(self, trunk, dial, room, consult_id, label, *, channel_id, ring_timeout=None):
        self.rung.append({"trunk": trunk, "dial": dial, "room": room, "consult_id": consult_id, "label": label,
                          "channel_id": channel_id, "ring_timeout": ring_timeout})
        try:
            if self.ring_gate is not None:
                await self.ring_gate.wait()
        except asyncio.CancelledError:
            self.cancelled.append(channel_id)
            self.hung_up.append(channel_id)  # as AsteriskRooms does in the background
            raise
        if not self.answer.get(dial, True):
            return False
        leg = asyncio.create_task(self.on_ring(consult_id, dial))
        self._legs.add(leg)
        leg.add_done_callback(self._legs.discard)
        return True

    async def play_leg(self, consult_id, dial):
        if not self.reaches_consult:
            return
        consult = self.consults.opened[consult_id]
        consult.started.set()  # AGI /consult
        consult.person_heard = self.person
        if self.decision is None:
            await consult.wait_closed()
        else:
            consult.settle(ConsultResult(self.decision, self.wants_notes))
            await asyncio.sleep(0.01)
        self.leg_results.append(consult.finish())  # AGI /consult-result

    async def move_in(self, channel, room):
        self.moved.append((channel, room))
        return self.ok

    async def members(self, room):
        return None if self.fail_members else list(self.members_by_room.get(room, []))

    async def hang_up(self, channel):
        self.hung_up.append(channel)
        return self.ok

    async def rooms(self):
        return None if self.fail_members else [room for room, people in self.members_by_room.items() if people]
