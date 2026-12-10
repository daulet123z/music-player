import pytest

from player.login_transfer import TransferError, make_payload, parse_payload, ytmusic_login_text
from player.sources.ytmusic import parse_login_text


def test_roundtrip_and_compression():
    text = "cookie: " + "; ".join(f"K{i}=значение{i}" for i in range(80)) + "\nx-goog-authuser: 1"
    payload = make_payload("ytmusic", text)
    assert payload.startswith("MPLOGIN1.") and len(payload) < len(text)
    assert parse_payload(payload + "\n") == ("ytmusic", text)


@pytest.mark.parametrize("bad", ["hello", "MPLOGIN1.!!!", "MPLOGIN1.AAAA", "MPLOGIN1." + "eJw" * 5])
def test_garbage(bad):
    with pytest.raises(TransferError):
        parse_payload(bad)


def test_ytmusic_text_is_accepted_by_login_parser():
    secret = {"headers": {"cookie": "SID=1; __Secure-3PAPISID=abc", "x-goog-authuser": "2", "accept": "*/*"},
              "account": "Даулет"}
    headers = parse_login_text(ytmusic_login_text(secret))
    assert headers["cookie"] == "SID=1; __Secure-3PAPISID=abc"
    assert headers["x-goog-authuser"] == "2"
    assert "SAPISIDHASH" in headers["authorization"]
