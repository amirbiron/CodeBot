"""Unit tests for the OAuth provider (full lifecycle, fake Mongo)."""

import urllib.parse as up

import pytest

pytest.importorskip("mcp")

from pydantic import AnyUrl  # noqa: E402

from mcp.server.auth.provider import AuthorizationParams, AuthorizeError, TokenError  # noqa: E402
from mcp.shared.auth import OAuthClientInformationFull  # noqa: E402

from mcp_server.oauth_provider import CodeKeeperOAuthProvider  # noqa: E402
from mcp_server.oauth_store import (
    ACCESS_PREFIX,
    REFRESH_PREFIX,
    OAuthStore,
    new_secret,
)  # noqa: E402

try:  # local `tests` pkg can be shadowed by an unrelated top-level `tests` on sys.path
    from tests._fake_mongo import FakeDB  # noqa: E402
except ImportError:  # fall back to the sibling module (tests/ is on sys.path under pytest)
    from _fake_mongo import FakeDB  # noqa: E402


#: ‏``resource_server_url`` של הספק בטסטים, והצורה ש-pydantic נותנת לו (כמו ``AuthSettings``):
#: זה הערך שהספק כותב על כל טוקן.
SERVER = "https://mcp.test"
CANONICAL = "https://mcp.test/"


def _pat(tok):
    return {"user_id": 7, "scopes": ["read"]} if tok == "ckmcp_good" else None


def _provider():
    store = OAuthStore(FakeDB())
    prov = CodeKeeperOAuthProvider(
        store=store,
        pat_verify=_pat,
        identify_url="https://web/oauth/identify",
        consent_url="https://mcp/oauth/consent",
        resource_server_url=SERVER,
    )
    return store, prov


def _client(cid="c1"):
    return OAuthClientInformationFull(client_id=cid, redirect_uris=[AnyUrl("https://claude.ai/cb")])


def _params():
    return AuthorizationParams(
        state="st",
        scopes=["read"],
        code_challenge="chal",
        redirect_uri=AnyUrl("https://claude.ai/cb"),
        redirect_uri_provided_explicitly=True,
        resource=None,
    )


async def test_register_and_get_client():
    _, prov = _provider()
    await prov.register_client(_client())
    got = await prov.get_client("c1")
    assert got is not None
    # Parse rather than startswith: "https://claude.ai.evil.com" would slip past a
    # prefix check, so assert scheme + host exactly (also silences CodeQL).
    parsed = up.urlparse(str(got.redirect_uris[0]))
    assert parsed.scheme == "https" and parsed.hostname == "claude.ai"
    assert await prov.get_client("nope") is None


async def test_authorize_creates_txn_and_redirect():
    store, prov = _provider()
    url = await prov.authorize(_client(), _params())
    assert url.startswith("https://web/oauth/identify?txn=")
    assert "return=" in url
    txn_id = up.parse_qs(up.urlparse(url).query)["txn"][0]
    txn = store.get_txn(txn_id)
    assert txn["code_challenge"] == "chal" and txn["state"] == "st"
    assert txn["client_id"] == "c1"


def _params_no_scope():
    return AuthorizationParams(
        state="st",
        scopes=None,  # client omitted scope at /authorize (the Claude.ai case)
        code_challenge="chal",
        redirect_uri=AnyUrl("https://claude.ai/cb"),
        redirect_uri_provided_explicitly=True,
        resource=None,
    )


async def test_authorize_without_scope_falls_back_to_registered_scope():
    # No scope at /authorize ⇒ grant the client's full *registered* scope, not a
    # hardcoded read-only default. This is what lets Claude.ai (which never names
    # a scope) reach write once it is registered for it.
    store, prov = _provider()
    client = OAuthClientInformationFull(
        client_id="c1", redirect_uris=[AnyUrl("https://claude.ai/cb")], scope="read write"
    )
    url = await prov.authorize(client, _params_no_scope())
    txn_id = up.parse_qs(up.urlparse(url).query)["txn"][0]
    assert store.get_txn(txn_id)["scopes"] == ["read", "write"]


async def test_authorize_without_scope_and_no_registration_uses_read_default():
    # Defensive fallback: a client with no registered scope at all (shouldn't
    # happen via DCR) stays read-only rather than silently widening.
    store, prov = _provider()
    client = OAuthClientInformationFull(
        client_id="c1", redirect_uris=[AnyUrl("https://claude.ai/cb")]
    )
    url = await prov.authorize(client, _params_no_scope())
    txn_id = up.parse_qs(up.urlparse(url).query)["txn"][0]
    assert store.get_txn(txn_id)["scopes"] == ["read"]


async def test_code_exchange_issues_tokens_and_consumes():
    store, prov = _provider()
    code = new_secret("ckoc_")
    store.save_code(
        code,
        {
            "client_id": "c1",
            "subject": "42",
            "code_challenge": "chal",
            "redirect_uri": "https://claude.ai/cb",
            "redirect_uri_provided_explicitly": True,
            "scopes": ["read"],
        },
    )
    loaded = await prov.load_authorization_code(_client(), code)
    assert loaded is not None and loaded.subject == "42" and loaded.code_challenge == "chal"
    tok = await prov.exchange_authorization_code(_client(), loaded)
    assert tok.access_token.startswith(ACCESS_PREFIX)
    assert tok.refresh_token.startswith(REFRESH_PREFIX)
    # code is single-use
    assert await prov.load_authorization_code(_client(), code) is None
    # issued access token resolves to the subject
    at = await prov.load_access_token(tok.access_token)
    assert at is not None and at.subject == "42"


async def test_wrong_client_cannot_load_code():
    store, prov = _provider()
    code = new_secret("ckoc_")
    store.save_code(
        code, {"client_id": "c1", "subject": "42", "redirect_uri": "https://claude.ai/cb"}
    )
    assert await prov.load_authorization_code(_client("other"), code) is None


async def test_load_access_token_pat_and_invalid():
    _, prov = _provider()
    at = await prov.load_access_token("ckmcp_good")
    assert at is not None and at.subject == "7" and at.client_id == "pat"
    assert await prov.load_access_token("ckmcp_bad") is None
    assert await prov.load_access_token("ckoat_nonexistent") is None


async def test_refresh_token_rotation():
    store, prov = _provider()
    code = new_secret("ckoc_")
    store.save_code(
        code,
        {
            "client_id": "c1",
            "subject": "42",
            "code_challenge": "c",
            "redirect_uri": "https://claude.ai/cb",
            "scopes": ["read"],
        },
    )
    loaded = await prov.load_authorization_code(_client(), code)
    tok = await prov.exchange_authorization_code(_client(), loaded)
    old_refresh = tok.refresh_token

    rt = await prov.load_refresh_token(_client(), old_refresh)
    assert rt is not None and rt.subject == "42"
    new_tok = await prov.exchange_refresh_token(_client(), rt, ["read"])
    assert new_tok.refresh_token != old_refresh  # rotated
    assert await prov.load_refresh_token(_client(), old_refresh) is None  # old revoked
    at = await prov.load_access_token(new_tok.access_token)
    assert at is not None and at.subject == "42"


def _saved_code(store, **over):
    code = new_secret("ckoc_")
    data = {
        "client_id": "c1",
        "subject": "42",
        "code_challenge": "c",
        "redirect_uri": "https://claude.ai/cb",
        "scopes": ["read"],
    }
    data.update(over)
    store.save_code(code, data)
    return code


async def test_authorization_code_replay_is_rejected():
    store, prov = _provider()
    code = _saved_code(store)
    loaded = await prov.load_authorization_code(_client(), code)
    await prov.exchange_authorization_code(_client(), loaded)  # first use consumes it
    with pytest.raises(TokenError) as ei:  # replaying the same code must not mint again
        await prov.exchange_authorization_code(_client(), loaded)
    assert ei.value.error == "invalid_grant"


async def test_refresh_token_replay_is_rejected():
    store, prov = _provider()
    code = _saved_code(store)
    loaded = await prov.load_authorization_code(_client(), code)
    tok = await prov.exchange_authorization_code(_client(), loaded)
    rt = await prov.load_refresh_token(_client(), tok.refresh_token)
    await prov.exchange_refresh_token(_client(), rt, ["read"])  # rotates + revokes rt
    with pytest.raises(TokenError) as ei:  # reusing the rotated refresh token
        await prov.exchange_refresh_token(_client(), rt, ["read"])
    assert ei.value.error == "invalid_grant"


async def test_refresh_cannot_widen_scope():
    store, prov = _provider()
    code = _saved_code(store, scopes=["read"])
    loaded = await prov.load_authorization_code(_client(), code)
    tok = await prov.exchange_authorization_code(_client(), loaded)
    rt = await prov.load_refresh_token(_client(), tok.refresh_token)
    with pytest.raises(TokenError) as ei:  # asking for a scope the grant never had
        await prov.exchange_refresh_token(_client(), rt, ["read", "write"])
    assert ei.value.error == "invalid_scope"
    # the failed attempt must not have consumed/revoked the still-valid token
    assert await prov.load_refresh_token(_client(), tok.refresh_token) is not None


# ---------------------------------------------------------------------------
# הטוקן נקשר לשרת הזה (RFC 8707 resource). עד שדרוג mcp 1.30.0 הספק קיבל כל
# ``resource`` ולא שמר אותו על הטוקנים, ולכן טוקן שהונפק דרכנו בשביל שרת אחר עבד
# גם מול ``/mcp`` שלנו. הנימוק המלא ב-docstring של ``mcp_server/oauth_provider.py``.
# ---------------------------------------------------------------------------


def _params_for(resource):
    return AuthorizationParams(
        state="st", scopes=["read"], code_challenge="chal",
        redirect_uri=AnyUrl("https://claude.ai/cb"), redirect_uri_provided_explicitly=True,
        resource=resource,
    )


def _txn_of(store, url):
    return store.get_txn(up.parse_qs(up.urlparse(url).query)["txn"][0])


@pytest.mark.parametrize("resource", [None, SERVER, f"{SERVER}/", f"{SERVER}/mcp", "HTTPS://MCP.TEST/mcp"])
async def test_authorize_binds_every_way_of_naming_this_server_to_its_canonical_url(resource):
    """בלי ``resource`` — השרת הזה; עם ``/mcp`` או בלוכסן — השרת הזה, ונשמרת הכתובת שלו ולא האיות של הלקוח.

    ה-SDK משווה ``AccessToken.resource`` לכתובת השרת בשוויון (חוץ מלוכסן בסוף), ולכן
    ``https://mcp.test/mcp`` שהיה נשמר כמו שהוא היה נדחה ב-``/mcp`` אחרי שהונפק.
    """
    store, prov = _provider()
    url = await prov.authorize(_client(), _params_for(resource))
    assert _txn_of(store, url)["resource"] == CANONICAL


@pytest.mark.parametrize("resource", [
    "https://evil.example/mcp",
    "https://mcp.test.evil.example",  # תחילית של השם אינה אותו host
    "http://mcp.test",  # אותו host בלי TLS אינו אותו שרת
    "https://mcp.test:8443",
    "not a url",
])
async def test_authorize_refuses_a_resource_that_is_not_this_server_and_stores_nothing(resource):
    store, prov = _provider()
    with pytest.raises(AuthorizeError) as ei:
        await prov.authorize(_client(), _params_for(resource))
    assert ei.value.error == "invalid_request"
    assert store._txns.count_documents({}) == 0, "nothing for another server may reach consent"


async def test_tokens_from_a_code_are_bound_to_this_server_and_refresh_keeps_the_binding():
    store, prov = _provider()
    loaded = await prov.load_authorization_code(_client(), _saved_code(store, resource=CANONICAL))
    tok = await prov.exchange_authorization_code(_client(), loaded)

    at = await prov.load_access_token(tok.access_token)
    assert at is not None and at.resource == CANONICAL
    rt = await prov.load_refresh_token(_client(), tok.refresh_token)
    assert rt is not None and rt.resource == CANONICAL
    # מה שבמסד, ולא רק מה שהספק מחזיר: זה מה שהקריאה הבאה תמצא.
    assert store.get_token(tok.access_token, kind="access")["resource"] == CANONICAL

    refreshed = await prov.exchange_refresh_token(_client(), rt, ["read"])
    again = await prov.load_access_token(refreshed.access_token)
    assert again is not None and again.resource == CANONICAL
    assert store.get_token(refreshed.refresh_token, kind="refresh")["resource"] == CANONICAL


async def test_a_code_without_resource_names_this_server():
    """קוד בלי ``resource``: הלקוח לא ביקש שרת מסוים, וזה השרת היחיד שהספק מנפיק בשבילו."""
    store, prov = _provider()
    loaded = await prov.load_authorization_code(_client(), _saved_code(store))
    tok = await prov.exchange_authorization_code(_client(), loaded)
    at = await prov.load_access_token(tok.access_token)
    assert at is not None and at.resource == CANONICAL


async def test_a_code_for_another_server_is_consumed_and_issues_nothing():
    """קוד מ-txn שנשמר לפני הקשירה, עם ה-``resource`` הגולמי של הלקוח."""
    store, prov = _provider()
    code = _saved_code(store, resource="https://evil.example/mcp")
    loaded = await prov.load_authorization_code(_client(), code)
    with pytest.raises(TokenError) as ei:
        await prov.exchange_authorization_code(_client(), loaded)
    assert ei.value.error == "invalid_grant"
    assert await prov.load_authorization_code(_client(), code) is None
    assert store._tokens.count_documents({}) == 0


@pytest.mark.parametrize("stored", [{}, {"resource": None}, {"resource": "https://evil.example/mcp"}])
async def test_an_access_token_not_bound_to_this_server_is_refused(stored):
    """טוקן מלפני הקשירה (בלי ``resource``) או של שרת אחר — ``None``, ולכן 401 בכל מסלול."""
    store, prov = _provider()
    token = new_secret(ACCESS_PREFIX)
    store.save_token(token, kind="access", data={"client_id": "c1", "subject": "42", "scopes": ["read"], **stored})
    assert await prov.load_access_token(token) is None


async def test_a_refresh_token_from_before_the_binding_is_refused_and_revoked():
    """אילו הרענון היה מנפיק זוג קשור, טוקן של שרת אחר היה הופך לטוקן של השרת הזה."""
    store, prov = _provider()
    token = new_secret(REFRESH_PREFIX)
    store.save_token(token, kind="refresh", data={"client_id": "c1", "subject": "42", "scopes": ["read"]})
    rt = await prov.load_refresh_token(_client(), token)
    assert rt is not None and rt.resource is None

    with pytest.raises(TokenError) as ei:
        await prov.exchange_refresh_token(_client(), rt, ["read"])
    assert ei.value.error == "invalid_grant"
    assert store.get_token(token, kind="refresh") is None, "revoked, so it no longer counts as a live token"
    assert store._tokens.count_documents({"kind": "access"}) == 0


async def test_a_personal_token_is_bound_to_this_server():
    """טוקן אישי מונפק בבוט לשרת הזה בלבד: הוא מקבל את הכתובת, ולא נפסל — גם אם הונפק מזמן."""
    _, prov = _provider()
    at = await prov.load_access_token("ckmcp_good")
    assert at is not None and at.resource == CANONICAL and at.client_id == "pat"


async def test_a_token_bound_to_the_previous_server_url_is_refused_after_the_url_changes():
    """שינוי של ``MCP_SERVER_URL`` מנתק את חיבורי ה-OAuth: הטוקנים קשורים לכתובת הקודמת."""
    store, prov = _provider()
    loaded = await prov.load_authorization_code(_client(), _saved_code(store))
    tok = await prov.exchange_authorization_code(_client(), loaded)
    moved = CodeKeeperOAuthProvider(store=store, pat_verify=_pat, identify_url="https://web/oauth/identify",
                                    consent_url="https://mcp/oauth/consent", resource_server_url="https://new.test")

    assert await prov.load_access_token(tok.access_token) is not None
    assert await moved.load_access_token(tok.access_token) is None
    assert (await moved.load_access_token("ckmcp_good")).resource == "https://new.test/"


# == הלוג של סירוב: ה-origin, ולא הערך שהלקוח שלח (K13) ==========================

_SECRET_RESOURCE = "https://user:s3cretpass@evil.example:8443/mcp?key=topsecretvalue#frag"


async def test_a_refused_authorize_logs_the_origin_and_never_the_raw_resource(caplog):
    _, prov = _provider()
    caplog.set_level("WARNING", logger="mcp_server.oauth_provider")
    with pytest.raises(AuthorizeError):
        await prov.authorize(_client(), _params_for(_SECRET_RESOURCE))

    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "'https://evil.example:8443'" in text
    for secret in ("s3cretpass", "user:", "topsecretvalue", "/mcp?", "frag"):
        assert secret not in text, (secret, text)


async def test_a_refused_code_exchange_logs_the_origin_and_never_the_raw_resource(caplog):
    store, prov = _provider()
    loaded = await prov.load_authorization_code(_client(), _saved_code(store, resource=_SECRET_RESOURCE))
    caplog.set_level("WARNING", logger="mcp_server.oauth_provider")
    with pytest.raises(TokenError):
        await prov.exchange_authorization_code(_client(), loaded)

    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "'https://evil.example:8443'" in text
    assert "s3cretpass" not in text and "topsecretvalue" not in text, text


@pytest.mark.parametrize("raw, logged", [
    ("https://[::1/x", "<not a URL>"),  # ``urlsplit`` זורק "Invalid IPv6 URL"
    ("https://evil.example:99999/", "<not a URL>"),  # ``port`` זורק על פורט מחוץ לטווח
    ("not a url", "<not a URL>"),
    ("https://EVIL.example/a?b=c", "https://evil.example"),
])
def test_the_origin_for_the_log_is_rebuilt_from_parts_and_fails_closed(raw, logged):
    from mcp_server.oauth_provider import _origin_for_log

    assert _origin_for_log(raw) == logged


# == רענון ישן שהביטול שלו לא קרה ==================================================


async def test_a_legacy_refresh_whose_revoke_did_not_happen_is_still_refused_and_says_so(caplog, monkeypatch):
    """``revoke_token`` מחזיר ``False`` גם כשהכתיבה נכשלה (הוא תופס את החריגה): הסירוב נשאר, והלוג אומר שלא בוטל."""
    store, prov = _provider()
    token = new_secret(REFRESH_PREFIX)
    store.save_token(token, kind="refresh", data={"client_id": "c1", "subject": "42", "scopes": ["read"]})
    rt = await prov.load_refresh_token(_client(), token)
    monkeypatch.setattr(store, "revoke_token", lambda _token: False)
    caplog.set_level("WARNING", logger="mcp_server.oauth_provider")

    with pytest.raises(TokenError) as ei:
        await prov.exchange_refresh_token(_client(), rt, ["read"])

    assert ei.value.error == "invalid_grant"
    assert store.get_token(token, kind="refresh") is not None, "the stand-in revoked nothing"
    assert any("revoked=False" in r.getMessage() and "was not revoked" in r.getMessage() for r in caplog.records)
