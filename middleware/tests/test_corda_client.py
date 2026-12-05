import io
import json

import pytest

from app.clients import corda_client
from app.clients.corda_client import CordaBridgeClient


def test_api_key_is_required():
    with pytest.raises(ValueError):
        CordaBridgeClient("http://localhost:10050", "")


def test_api_key_header_is_sent(monkeypatch):
    seen = {}

    class FakeResponse(io.BytesIO):
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout):
        seen["key"] = request.get_header("X-bridge-key")
        return FakeResponse(json.dumps({"events": [], "next_cursor": 0}).encode())

    monkeypatch.setattr(corda_client.urllib.request, "urlopen", fake_urlopen)
    CordaBridgeClient("http://localhost:10050", "k" * 40).fetch_new_events()
    assert seen["key"] == "k" * 40
