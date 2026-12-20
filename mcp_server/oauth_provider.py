"""OAuth 2.1 authorization-server provider (implements the MCP SDK contract).

The MCP SDK mounts the protocol endpoints (``/.well-known/*``, ``/authorize``,
``/token``, ``/register``, ``/revoke``) and verifies PKCE. This class supplies the
storage + issuance logic those endpoints call into.

Identity bridge: ``authorize()`` does not log the user in itself (the Telegram
login widget is bound to the webapp's domain). Instead it stores a pending
transaction and redirects the browser to the webapp's identity endpoint, which
authenticates via Telegram and bounces back to our ``/oauth/consent`` route with
a signed ``user_id`` assertion; that route mints the authorization code.

``load_access_token`` is unified: it accepts both a Personal Access Token
(``ckmcp_…`` — from the bot's ``/connect_claude``; for Claude Code when it is not
signed in with a claude.ai account) and an OAuth access token (``ckoat_…`` — the
Claude.ai connector, which also reaches Claude Desktop and Claude Code signed in
with the same account), so every tool call flows through one verification path.

**Every token names the server it was issued for (``AccessToken.resource``).** The
SDK carries the client's RFC 8707 ``resource`` from ``/authorize`` into the
authorization code, and leaves it to the provider to bind the tokens to it. Until
the mcp 1.30.0 upgrade this provider dropped it: any ``resource`` was accepted, and
the issued tokens did not record one. A malicious MCP server that names this server
as its authorization server could then send a client through our consent screen,
receive a token meant for itself, and replay it against our ``/mcp``. A token being
in our database proves that we issued it, not that we issued it for this server.
Now ``authorize`` refuses a ``resource`` that is not this server, ``_issue`` writes
the server's own canonical URL (never the client's spelling, so the SDK's equality
check with ``validate_token_resource`` holds), and ``load_access_token`` hands back
only tokens bound to it. OAuth tokens issued before the fix carry no ``resource`` and
are refused, together with their refresh: the client authorizes once more. A PAT is
minted by the bot for this server alone, so it is bound by construction.
"""

from __future__ import annotations

import logging
from datetime import datetime, UTC
from typing import Any
from collections.abc import Callable
from urllib.parse import quote, urlsplit

import anyio
from pydantic import AnyHttpUrl, AnyUrl

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    AuthorizeError,
    RefreshToken,
    TokenError,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from mcp.shared.auth_utils import check_resource_allowed

from .oauth_store import (
    ACCESS_PREFIX,
    ACCESS_TTL_SECONDS,
    REFRESH_PREFIX,
    OAuthStore,
    new_secret,
)
from .token_store import TOKEN_PREFIX

logger = logging.getLogger(__name__)

# Callable that verifies a raw PAT -> {"user_id", "scopes"} | None
PatVerify = Callable[[str], "dict[str, Any] | None"]


def _origin_for_log(resource: str | None) -> str:
    """What a log line may hold of a ``resource`` a client sent: its scheme, host and port.

    The value is client input, and its user name, password, path or query may carry a
    secret (K13), so a refusal never logs it raw. The origin is what tells an operator
    which server the client asked for. It is rebuilt from parsed parts, never cut from
    the string, and anything ``urlsplit`` cannot take apart is a fixed placeholder, the
    way ``why_not_usable`` (``mcp_server/public_url.py``) logs a reason and not a value.
    """
    try:
        parts = urlsplit(resource or "")
        host = parts.hostname
        port = parts.port
    except ValueError:
        return "<not a URL>"
    if not parts.scheme or not host:
        return "<not a URL>"
    return f"{parts.scheme.lower()}://{host}" + (f":{port}" if port is not None else "")


def _epoch(dt: Any) -> int | None:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return int(dt.timestamp())


class CodeKeeperOAuthProvider:
    """Implements mcp.server.auth.provider.OAuthAuthorizationServerProvider."""

    def __init__(
        self,
        *,
        store: OAuthStore,
        pat_verify: PatVerify,
        identify_url: str,
        consent_url: str,
        resource_server_url: str,
        default_scopes: tuple[str, ...] = ("read",),
    ) -> None:
        self._store = store
        self._pat_verify = pat_verify
        self._identify_url = identify_url
        self._consent_url = consent_url
        # The value ``AuthSettings.resource_server_url`` holds, spelled the way pydantic
        # spells it there: the SDK compares the two as ``AnyHttpUrl`` strings, so the
        # resource written on a token and the one it is checked against are one string.
        self._resource = str(AnyHttpUrl(resource_server_url))
        self._default_scopes = list(default_scopes)

    def _is_this_server(self, resource: str) -> bool:
        """The one comparison of a ``resource`` with this server, after normalizing it.

        The value is spelled the way pydantic spells ``AnyHttpUrl`` — the spelling of
        ``self._resource`` — before the SDK's ``check_resource_allowed`` sees it, because that
        function compares the raw ``netloc`` and ``scheme`` strings: ``https://host:443/mcp``
        would not match ``https://host``, and ``https://HOST`` only by its ``.lower()``.
        Normalizing drops a default port and lowercases the host; a user name or another
        port survives it, and still does not match. And ``check_resource_allowed`` parses
        with ``urlparse``, which raises ``ValueError`` on what it cannot take apart — with the
        netloc quoted in the message, password included (``https://user:pass℀@x/``: NFKC
        of ``℀`` holds a ``/``). Out of ``authorize`` that was a ``server_error`` and a
        traceback in the SDK's log. pydantic refuses the same values with its
        ``ValidationError``, a ``ValueError``, caught here: not a URL is not this server.
        """
        try:
            canonical = str(AnyHttpUrl(resource))
        except ValueError:
            return False
        return check_resource_allowed(canonical, self._resource)

    def _names_this_server(self, resource: str | None) -> bool:
        """Whether a ``resource`` a client asked for (at ``/authorize``, or carried by a code) is this server.

        ``None`` is this server: the client asked for no particular resource, and this
        authorization server issues tokens for one resource only (RFC 8707 §2 lets it
        apply a default). Otherwise :meth:`_is_this_server`: the SDK's own rule,
        ``check_resource_allowed`` (``mcp/shared/auth_utils.py``), on the normalized value —
        same scheme, host and port, and a path at or below this server's. Another host
        never names this server.

        **Which paths do depends on this server's URL being its origin**, and here it is:
        ``resource_server_url`` is ``MCP_SERVER_URL``, which is also the OAuth issuer, and
        the SDK advertises the OAuth endpoints as the issuer plus ``/authorize`` and
        ``/token`` (``build_metadata`` in ``mcp/server/auth/routes.py``) while mounting
        them at the root of the app. A path in ``MCP_SERVER_URL`` would advertise endpoints
        nothing serves, so no working OAuth setup has one. With the origin as the URL,
        ``https://host``, ``https://host/``, ``https://host:443/mcp`` and ``https://host/mcp``
        all name this server.
        """
        return resource is None or self._is_this_server(resource)

    def _bound_to_this_server(self, resource: object) -> bool:
        """Whether a stored token was issued for this server. Unlike a request, no ``resource`` is no.

        ``_issue`` writes this server's URL on every token, so a token without one was
        issued before the binding existed, for a ``resource`` nobody recorded, and nothing
        tells a token meant for this server apart from one meant for another.
        """
        return isinstance(resource, str) and self._is_this_server(resource)

    # -- clients -----------------------------------------------------------
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        doc = await anyio.to_thread.run_sync(self._store.get_client, client_id)
        return OAuthClientInformationFull(**doc) if doc else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        data = client_info.model_dump(mode="json", exclude_none=True)
        await anyio.to_thread.run_sync(self._store.save_client, data)

    # -- authorize ---------------------------------------------------------
    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        # Refused before anything is stored: a token for another server is never minted,
        # and the SDK turns ``AuthorizeError`` into an error redirect to the client
        # (``AuthorizationHandler`` in ``mcp/server/auth/handlers/authorize.py``). Its error
        # codes have no ``invalid_target`` (RFC 8707 §2), so ``invalid_request``.
        if not self._names_this_server(params.resource):
            logger.warning(
                "oauth authorize refused: the requested resource (origin %r) is not this server "
                "(%s), client_id=%s",
                _origin_for_log(params.resource),
                self._resource,
                client.client_id,
            )
            raise AuthorizeError(
                "invalid_request", f"resource must be this server ({self._resource})"
            )
        # Scope resolution. If the client narrowed scope at /authorize, honor it
        # (the SDK already validated it ⊆ the client's registered scope). If it
        # omitted scope — as Claude.ai does — grant the client's full *registered*
        # scope, so the DCR default (ClientRegistrationOptions.default_scopes) is
        # the single source of truth instead of a second default hardcoded here
        # that silently capped every scope-less authorize at read. Consent still
        # shows and gates whatever scopes land here.
        scopes = list(params.scopes) if params.scopes else None
        if scopes is None:
            registered = (getattr(client, "scope", None) or "").split()
            scopes = registered or list(self._default_scopes)
        txn = {
            "client_id": client.client_id,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": bool(params.redirect_uri_provided_explicitly),
            "code_challenge": params.code_challenge,
            "scopes": scopes,
            "state": params.state,
            # This server's URL, not the client's spelling of it: the consent route copies
            # it into the code, and ``_issue`` writes it on the tokens.
            "resource": self._resource,
        }
        txn_id = await anyio.to_thread.run_sync(self._store.create_txn, txn)
        # Bounce to the webapp for Telegram login; it returns to /oauth/consent
        # with a signed user_id, which mints the authorization code.
        return f"{self._identify_url}?txn={quote(txn_id)}&return={quote(self._consent_url)}"

    # -- authorization codes ----------------------------------------------
    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        doc = await anyio.to_thread.run_sync(self._store.get_code, authorization_code)
        if not doc or doc.get("client_id") != client.client_id:
            return None
        return AuthorizationCode(
            code=authorization_code,
            scopes=list(doc.get("scopes") or []),
            expires_at=float(_epoch(doc.get("expires_at")) or 0),
            client_id=client.client_id,
            code_challenge=doc.get("code_challenge") or "",
            redirect_uri=AnyUrl(doc["redirect_uri"]),
            redirect_uri_provided_explicitly=bool(
                doc.get("redirect_uri_provided_explicitly", True)
            ),
            resource=doc.get("resource"),
            subject=doc.get("subject"),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        # Consume the code *first* and only issue if this call actually removed
        # it. That makes the exchange atomic: a concurrent/replayed request for
        # the same code deletes nothing and is rejected instead of minting a
        # second token pair.
        consumed = await anyio.to_thread.run_sync(self._store.delete_code, authorization_code.code)
        if not consumed:
            raise TokenError("invalid_grant", "authorization code already used or expired")
        # A code minted from a transaction stored before the binding carries the client's
        # raw ``resource``. ``authorize`` refuses another server, and a code for one is
        # refused here by the same rule: the code is consumed and nothing is issued.
        if not self._names_this_server(authorization_code.resource):
            logger.warning(
                "oauth code exchange refused: the code's resource (origin %r) is not this server "
                "(%s), client_id=%s",
                _origin_for_log(authorization_code.resource),
                self._resource,
                client.client_id,
            )
            raise TokenError("invalid_grant", "authorization code was not issued for this server")
        return await anyio.to_thread.run_sync(
            self._issue,
            client.client_id,
            authorization_code.subject,
            list(authorization_code.scopes),
        )

    # -- refresh tokens ----------------------------------------------------
    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        doc = await anyio.to_thread.run_sync(
            lambda: self._store.get_token(refresh_token, kind="refresh")
        )
        if not doc or doc.get("client_id") != client.client_id:
            return None
        return RefreshToken(
            token=refresh_token,
            client_id=client.client_id,
            scopes=list(doc.get("scopes") or []),
            expires_at=_epoch(doc.get("expires_at")),
            resource=doc.get("resource"),
            subject=doc.get("subject"),
        )

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        # A refresh must never widen scope: the requested set has to be a subset
        # of what the refresh token already carries (RFC 6749 §6).
        granted = set(refresh_token.scopes or [])
        requested = set(scopes or [])
        if not requested <= granted:
            raise TokenError("invalid_scope", "requested scopes exceed the granted scopes")
        # A refresh token from before the binding cannot mint a bound pair: what it was
        # issued for is unknown, and issuing this server's URL now would turn a token meant
        # for another server into one meant for this one. The client authorizes again.
        if not self._bound_to_this_server(refresh_token.resource):
            # Revoked as it is refused, since no later call can use it. Housekeeping, not what
            # keeps it out: every use is refused here, and ``subject_has_live_token`` (the
            # "first steps" checklist) does not count a token without a ``resource``.
            # ``revoke_token`` answers ``False`` both when no live row matched and when the
            # write raised (it catches the error), so the log says which it was not.
            revoked = await anyio.to_thread.run_sync(self._store.revoke_token, refresh_token.token)
            logger.warning(
                "oauth refresh refused: refresh token carries no resource of this server "
                "(issued before the binding), client_id=%s, revoked=%s — the client must "
                "authorize again%s",
                client.client_id,
                revoked,
                "" if revoked else "; it was not revoked (already revoked, or the write "
                "failed) and stays refused until it expires",
            )
            raise TokenError(
                "invalid_grant", "refresh token was not issued for this server; authorize again"
            )
        # Rotate: revoke the presented refresh token, and only issue a fresh pair
        # if *this* call revoked a live token. A replayed (already-rotated) token
        # revokes nothing and is rejected — detecting refresh-token reuse.
        rotated = await anyio.to_thread.run_sync(self._store.revoke_token, refresh_token.token)
        if not rotated:
            raise TokenError("invalid_grant", "refresh token already used or revoked")
        use_scopes = list(scopes or refresh_token.scopes)
        return await anyio.to_thread.run_sync(
            self._issue, client.client_id, refresh_token.subject, use_scopes
        )

    # -- access tokens (verification on every tool call) -------------------
    async def load_access_token(self, token: str) -> AccessToken | None:
        if token.startswith(TOKEN_PREFIX):
            principal = await anyio.to_thread.run_sync(self._pat_verify, token)
            if not principal:
                return None
            # The bot's ``/connect_claude`` mints a PAT for this server and no other, so its
            # resource is this server's by construction — existing PATs included.
            return AccessToken(
                token=token,
                client_id="pat",
                scopes=list(principal.get("scopes") or []),
                expires_at=None,
                resource=self._resource,
                subject=str(principal["user_id"]),
            )
        doc = await anyio.to_thread.run_sync(lambda: self._store.get_token(token, kind="access"))
        if not doc:
            return None
        # Checked here and not only by the SDK (``validate_token_resource``): the routes
        # that authenticate inside their own handler — primer, upload, download — call this
        # method directly, and the SDK's check guards ``/mcp`` alone.
        if not self._bound_to_this_server(doc.get("resource")):
            logger.warning(
                "oauth access token refused: it carries no resource of this server "
                "(issued before the binding, or for another server), client_id=%s",
                doc.get("client_id"),
            )
            return None
        return AccessToken(
            token=token,
            client_id=doc.get("client_id") or "",
            scopes=list(doc.get("scopes") or []),
            expires_at=_epoch(doc.get("expires_at")),
            resource=self._resource,
            subject=doc.get("subject"),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        await anyio.to_thread.run_sync(self._store.revoke_token, token.token)

    # -- helpers -----------------------------------------------------------
    def _issue(self, client_id: str, subject: str | None, scopes: list[str]) -> OAuthToken:
        access = new_secret(ACCESS_PREFIX)
        refresh = new_secret(REFRESH_PREFIX)
        # The one place tokens are minted (``OAuthStore.save_token`` has no other caller):
        # the code exchange and the refresh both land here, after each checked that what it
        # was handed names this server.
        data = {
            "client_id": client_id,
            "subject": subject,
            "scopes": list(scopes),
            "resource": self._resource,
        }
        self._store.save_token(access, kind="access", data=data)
        self._store.save_token(refresh, kind="refresh", data=data)
        return OAuthToken(
            access_token=access,
            token_type="Bearer",
            expires_in=ACCESS_TTL_SECONDS,
            refresh_token=refresh,
            scope=" ".join(scopes) if scopes else None,
        )
