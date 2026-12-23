"""Resolve the current principal and its live permissions in the business transaction."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ops_agent.demo import DEMO_CUSTOMER_ID, LOCAL_DEMO_WORKSPACE
from ops_agent.models import Customer, LoginSession, Membership
from ops_agent.settings import LOOPBACK_HOSTS, Settings

EVIDENCE = "read_evidence"
HISTORY = "read_history"
PROPOSE = "propose"
REVIEW = "review"
CAPABILITIES = {
    "analyst": frozenset({EVIDENCE, HISTORY, PROPOSE}),
    "reviewer": frozenset({EVIDENCE, HISTORY, REVIEW}),
    "auditor": frozenset({HISTORY}),
    "worker": frozenset({EVIDENCE, PROPOSE}),
}
SESSION_COOKIE = "__Host-ops-session"


@dataclass(frozen=True)
class Actor:
    actor_type: str
    actor_id: str
    workspace: str
    role: str
    local: bool = False

    @property
    def capabilities(self) -> frozenset[str]:
        return CAPABILITIES[self.role]

    def can(self, capability: str) -> bool:
        return capability in self.capabilities


    def require(self, capability: str) -> None:
        if not self.can(capability):
            raise ActorDenied(403, "capability_denied", "This action is not permitted.")

    def customer_scope(self):
        scope = Customer.workspace_id == self.workspace
        return scope & (Customer.id == DEMO_CUSTOMER_ID) if self.local else scope


class ActorDenied(Exception):
    def __init__(self, status_code: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason
        self.message = message


def authentication_required() -> ActorDenied:
    return ActorDenied(401, "authentication_required", "A valid identity is required.")


def session_digest(settings: Settings, handle: str) -> str:
    return hmac.new(settings.session_secret.reveal().encode(), handle.encode(), "sha256").hexdigest()


def csrf_token(settings: Settings, handle: str) -> str:
    return hmac.new(settings.session_secret.reveal().encode(), b"csrf:" + handle.encode(), "sha256").hexdigest()


def shared_origin_allowed(request: Request, settings: Settings) -> bool:
    """Use the socket peer, never an address or host supplied in a forwarding header."""
    host = urlsplit(settings.oidc_redirect_uri).netloc
    if request.headers.getlist("host") != [host]:
        return False
    if request.scope["scheme"] == "https":
        return True
    peer = request.client.host if request.client else None
    if (request.scope["scheme"] == "http" and peer in settings.trusted_proxy_ips
            and request.headers.getlist("x-forwarded-proto") == ["https"]):
        # Uvicorn proxy handling stays off. Only the scheme is delegated.
        request.scope["scheme"] = "https"
        return True
    return False


def check_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    allowed = "https://" + urlsplit(settings.oidc_redirect_uri).netloc
    if (str(request.base_url).rstrip("/") != allowed or (origin is not None and origin != allowed)
            or (request.method not in ("GET", "HEAD") and not origin)):
        raise ActorDenied(403, "origin_denied", "Same-origin HTTPS is required.")


def membership_actor(session: Session, issuer: str, subject: str, workspace: str) -> Actor:
    # Hold a shared lock through the effect (or replay) so revocation serializes with it.
    role = session.scalar(select(Membership.role).where(
        Membership.issuer == issuer, Membership.subject == subject, Membership.workspace_id == workspace,
    ).with_for_update(read=True))
    if role not in ("analyst", "reviewer", "auditor"):
        raise ActorDenied(403, "membership_required", "Workspace access is not permitted.")
    identity = json.dumps([issuer, subject], separators=(",", ":")).encode()
    return Actor("human", "oidc:" + hashlib.sha256(identity).hexdigest(), workspace, role)


def current_login(request: Request, session: Session, *, logout: bool = False) -> LoginSession:
    settings: Settings = request.app.state.settings
    handle = request.cookies.get(SESSION_COOKIE)
    if (settings.app_env != "shared" or settings.auth_mode != "oidc"
            or not handle or "X-Demo-Persona" in request.headers):
        raise authentication_required()
    check_origin(request, settings)
    login = session.scalar(select(LoginSession).where(
        LoginSession.digest == session_digest(settings, handle),
        LoginSession.issuer == settings.oidc_issuer, LoginSession.expires_at > func.now(),
    ).with_for_update(read=not logout))
    if login is None:
        raise authentication_required()
    if request.method not in ("GET", "HEAD"):
        supplied = request.headers.get("X-CSRF-Token", "")
        if not hmac.compare_digest(supplied.encode(), csrf_token(settings, handle).encode()):
            raise ActorDenied(403, "csrf_required", "A valid CSRF token is required.")
    return login


def resolve_actor(request: Request, session: Session) -> Actor:
    settings: Settings = request.app.state.settings
    if settings.auth_mode == "local_demo" and settings.app_env in ("local", "test"):
        peer = request.client.host if request.client else None
        in_process = peer == "testclient" and request.url.hostname == "testserver"
        if not in_process and (peer not in ("127.0.0.1", "::1") or request.url.hostname not in LOOPBACK_HOSTS):
            raise ActorDenied(403, "local_demo_loopback_only", "Demo personas require loopback.")
        origin = request.headers.get("origin")
        if origin is not None and origin != str(request.base_url).rstrip("/"):
            raise ActorDenied(403, "origin_denied", "Cross-origin demo requests are not permitted.")
        persona = request.headers.get("X-Demo-Persona")
        if not persona or persona not in CAPABILITIES:
            raise authentication_required()
        kind = "worker" if persona == "worker" else "human"
        return Actor(kind, f"local-demo:{persona}", LOCAL_DEMO_WORKSPACE, persona, local=True)
    login = current_login(request, session)
    return membership_actor(session, login.issuer, login.subject, login.workspace_id)
