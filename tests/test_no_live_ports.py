"""No test can reach the live system's ports (8000 backend, 8002, 4573, 9092, 5038)."""
import socket

import pytest

from scripts import restore_backup

LIVE_PORTS = (8000, 8002, 4573, 9092, 5038)


def test_the_restore_script_does_not_default_to_the_live_backend(tmp_path):
    _host, port = restore_backup._backend_address(tmp_path)  # a folder with no .env: the default applies

    assert port not in LIVE_PORTS


@pytest.mark.parametrize("port", LIVE_PORTS)
def test_connecting_to_a_live_port_is_refused_before_it_leaves_the_machine(port):
    with pytest.raises(ConnectionRefusedError, match="live port"):
        socket.create_connection(("127.0.0.1", port), timeout=1)
