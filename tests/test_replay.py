import json

from backend.services.crypto import encrypt_value
from scripts.replay_failed_ingest import replay


class Client:
    def __init__(self, accept):
        self.accept = accept
        self.sent = []

    async def ingest(self, tenant_id, payload):
        self.sent.append((tenant_id, payload["call_uuid"]))
        return payload["call_uuid"] in self.accept


def seal(record) -> str:
    return encrypt_value(json.dumps(record))


async def test_replay_deletes_delivered_records_and_keeps_failures(tmp_path):
    for name in ("a", "b"):
        (tmp_path / f"{name}.json.enc").write_text(seal({"tenant_id": 4, "payload": {"call_uuid": name}}))
    (tmp_path / "junk.json.enc").write_text("not-a-fernet-token")
    client = Client(accept={"a"})

    delivered, failed = await replay(tmp_path, client)

    assert (delivered, failed) == (1, 2)
    assert sorted(client.sent) == [(4, "a"), (4, "b")]
    assert not (tmp_path / "a.json.enc").exists()
    assert (tmp_path / "b.json.enc").exists() and (tmp_path / "junk.json.enc").exists()


async def test_replay_missing_directory_is_a_no_op(tmp_path):
    assert await replay(tmp_path / "absent", Client(accept=set())) == (0, 0)
