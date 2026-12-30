import hashlib

import httpx
import pytest

from app.services.subsonic import AuthError, NavidromeClient, UnreachableError, auth_params, make_token


def test_token_is_md5_of_password_plus_salt():
    token, salt = make_token("sesame", "c19b2d")
    assert salt == "c19b2d"
    assert token == hashlib.md5(b"sesamec19b2d").hexdigest()


def test_random_salt_differs():
    assert make_token("x")[1] != make_token("x")[1]


def test_auth_params_shape():
    p = auth_params("bob", "pw", "abc")
    assert p["u"] == "bob" and p["s"] == "abc" and p["f"] == "json" and p["c"] == "harmonic"
    assert "p" not in p  # never send the clear password


async def test_bad_credentials_raise_auth_error(fake_nd):
    c = NavidromeClient("http://navidrome.test", "alice", "wrong", transport=httpx.MockTransport(fake_nd.handler))
    with pytest.raises(AuthError):
        await c.ping()


async def test_good_credentials(fake_nd):
    c = NavidromeClient("http://navidrome.test", "alice", "pw", transport=httpx.MockTransport(fake_nd.handler))
    await c.ping()
    assert (await c.get_user())["adminRole"] is True


async def test_unreachable_has_helpful_message():
    def boom(req):
        raise httpx.ConnectError("refused")
    c = NavidromeClient("http://nope", "a", "b", transport=httpx.MockTransport(boom), retries=1)
    with pytest.raises(UnreachableError, match="Cannot reach Navidrome"):
        await c.ping()


async def test_pagination(fake_nd):
    for i in range(7):
        fake_nd.songs[str(i)] = {"id": str(i), "title": f"t{i}"}
    c = NavidromeClient("http://navidrome.test", "alice", "pw", transport=httpx.MockTransport(fake_nd.handler))
    pages = [p async for p in c.iter_songs(page_size=3)]
    assert [len(p) for p in pages] == [3, 3, 1]
