"""Confidential OIDC code flow. Only an opaque session handle survives sign-in."""

import hmac
import secrets
from datetime import datetime, timezone
from urllib.parse import quote_plus, urlsplit

import httpx
from authlib.common.errors import AuthlibBaseError
from authlib.oauth2.rfc6749.parameters import prepare_grant_uri, prepare_token_request
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from authlib.oidc.core import CodeIDToken
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from itsdangerous import BadData, URLSafeTimedSerializer
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from sqlalchemy import delete, func
from sqlalchemy.orm import Session

from ops_agent.actors import (
    SESSION_COOKIE, ActorDenied, authentication_required, check_origin, current_login,
    membership_actor, session_digest,
)
from ops_agent.models import LoginSession
from ops_agent.settings import Settings, is_https_endpoint

FLOW_COOKIE = "__Host-ops-login"
FLOW_SECONDS = 300
SESSION_SECONDS = 3600


def shared_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    if settings.auth_mode != "oidc" or settings.app_env != "shared":
        raise ActorDenied(404, "not_found", "Shared sign-in is disabled.")
    return settings


def flow_serializer(settings: Settings) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.session_secret.reveal(), salt="ops-oidc-login")


def provider_unavailable() -> ActorDenied:
    return ActorDenied(503, "identity_unavailable", "Identity provider unavailable or misconfigured.")


def provider_json(url: str) -> dict:
    try:
        response = httpx.get(url, timeout=5, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        data = response.json()
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        raise provider_unavailable() from None
    if not isinstance(data, dict):
        raise provider_unavailable()
    return data


def discover(settings: Settings) -> dict:
    metadata = provider_json(settings.oidc_issuer.rstrip("/") + "/.well-known/openid-configuration")
    if metadata.get("issuer") != settings.oidc_issuer:
        raise provider_unavailable()
    for name in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        endpoint = metadata.get(name)
        if not isinstance(endpoint, str) or not is_https_endpoint(endpoint):
            raise provider_unavailable()
    return metadata


def login(request: Request, workspace: str) -> RedirectResponse:
    settings = shared_settings(request)
    check_origin(request, settings)
    metadata = discover(settings)
    verifier = secrets.token_urlsafe(48)
    nonce = secrets.token_urlsafe(32)
    state = secrets.token_urlsafe(32)
    # form_post keeps the code out of request URLs and access logs.
    url = prepare_grant_uri(
        metadata["authorization_endpoint"], settings.oidc_client_id, "code", scope="openid",
        redirect_uri=settings.oidc_redirect_uri, state=state, nonce=nonce, response_mode="form_post",
        code_challenge=create_s256_code_challenge(verifier), code_challenge_method="S256",
    )
    flow = flow_serializer(settings).dumps({
        "console": request.query_params.get("return") == "console",
        "state": state, "nonce": nonce, "verifier": verifier, "workspace": workspace,
        "issuer": settings.oidc_issuer, "client": settings.oidc_client_id,
        "previous": session_digest(settings, request.cookies.get(SESSION_COOKIE, "")),
    })
    response = RedirectResponse(url, status_code=303)
    response.set_cookie(FLOW_COOKIE, flow, max_age=FLOW_SECONDS, secure=True, httponly=True, samesite="none")
    return response


def verified_identity(settings: Settings, flow: dict, code: str) -> tuple[str, int]:
    metadata = discover(settings)
    try:
        body = prepare_token_request("authorization_code", redirect_uri=settings.oidc_redirect_uri,
                                     code=code, code_verifier=flow["verifier"])
        response = httpx.post(
            metadata["token_endpoint"], content=body, headers={"Content-Type": "application/x-www-form-urlencoded"},
            auth=(quote_plus(settings.oidc_client_id), quote_plus(settings.oidc_client_secret.reveal())),
            timeout=5, trust_env=False, follow_redirects=False,
        )
        if response.status_code == 400:
            raise authentication_required()
        response.raise_for_status()
        token = response.json()
        if not isinstance(token, dict) or "error" in token or not token.get("access_token"):
            raise authentication_required()
        entries = provider_json(metadata["jwks_uri"]).get("keys")
        if not isinstance(entries, list) or not entries or not all(isinstance(k, dict) for k in entries):
            raise provider_unavailable()
        keys = KeySet.import_key_set({"keys": entries})
        signed = jwt.decode(token["id_token"], keys, algorithms=["RS256"])
        claims = CodeIDToken(
            signed.claims, signed.header,
            options={"iss": {"value": settings.oidc_issuer}, "aud": {"value": settings.oidc_client_id}},
            params={"nonce": flow["nonce"], "client_id": settings.oidc_client_id,
                    "access_token": token["access_token"]},
        )
        claims.validate()
        subject, expiry = claims["sub"], claims["exp"]
        if not isinstance(subject, str) or not 1 <= len(subject) <= 255 or not isinstance(expiry, int):
            raise authentication_required()
        return subject, expiry
    except (httpx.HTTPError, httpx.InvalidURL):
        raise provider_unavailable() from None
    except (AuthlibBaseError, JoseError, KeyError, ValueError, TypeError, OverflowError):
        raise authentication_required() from None


def callback(request: Request, session: Session, state: str, code: str) -> RedirectResponse:
    settings = shared_settings(request)
    origin = "https://" + urlsplit(settings.oidc_redirect_uri).netloc
    try:
        flow = flow_serializer(settings).loads(request.cookies.get(FLOW_COOKIE, ""), max_age=FLOW_SECONDS)
    except BadData:
        raise authentication_required() from None
    if (str(request.base_url).rstrip("/") != origin or flow["issuer"] != settings.oidc_issuer
            or flow["client"] != settings.oidc_client_id or not hmac.compare_digest(state.encode(), flow["state"].encode())):
        raise authentication_required()
    subject, expiry = verified_identity(settings, flow, code)
    now = int(datetime.now(timezone.utc).timestamp())
    lifetime = min(SESSION_SECONDS, expiry - now)
    if lifetime <= 0:
        raise authentication_required()
    membership_actor(session, settings.oidc_issuer, subject, flow["workspace"])
    handle = secrets.token_urlsafe(32)
    session.execute(delete(LoginSession).where(
        (LoginSession.digest == flow["previous"]) | (LoginSession.expires_at <= func.now())
    ))
    session.add(LoginSession(
        digest=session_digest(settings, handle), issuer=settings.oidc_issuer, subject=subject,
        workspace_id=flow["workspace"], expires_at=datetime.fromtimestamp(now + lifetime, timezone.utc),
    ))
    session.commit()
    response = RedirectResponse("/console/" if flow.get("console") else "/api/v1/me", status_code=303)
    response.delete_cookie(FLOW_COOKIE, secure=True, httponly=True, samesite="none")
    response.set_cookie(SESSION_COOKIE, handle, max_age=lifetime, secure=True, httponly=True, samesite="lax")
    return response


def logout(request: Request, session: Session) -> Response:
    shared_settings(request)
    session.delete(current_login(request, session, logout=True))
    session.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True, samesite="lax")
    response.delete_cookie(FLOW_COOKIE, secure=True, httponly=True, samesite="none")
    return response
