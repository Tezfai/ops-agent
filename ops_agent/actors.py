"""Server-resolved actor context for review actions.

The actor is always determined by the server. Headers, cookies and request
bodies cannot set or change the actor, its role or its workspace.

Feature 4 replaces `resolve_reviewer` for shared mode with server-verified
OIDC identity; the `Actor` shape and the `review` capability stay the same.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

LOCAL_DEMO_WORKSPACE = "local-demo"
REVIEW = "review"
# Starlette's TestClient reports this host; it never arrives over a network.
LOCAL_CLIENT_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


@dataclass(frozen=True)
class Actor:
    actor_type: str
    actor_id: str
    workspace: str
    capabilities: frozenset[str]

    def can(self, capability: str) -> bool:
        return capability in self.capabilities


# Local demo persona. This is not authentication: it only exists in AUTH_MODE=local_demo on loopback.
LOCAL_REVIEWER = Actor("human", "local-demo:reviewer", LOCAL_DEMO_WORKSPACE, frozenset({REVIEW}))


class ActorDenied(Exception):
    def __init__(self, status_code: int, reason: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.reason = reason
        self.message = message


def resolve_reviewer(request: Request) -> Actor:
    auth_mode = getattr(request.app.state, "auth_mode", None)
    if auth_mode != "local_demo":
        raise ActorDenied(401, "authentication_required",
                          "Server-verified reviewer identity is required and is not configured yet.")
    host = request.client.host if request.client else None
    if host not in LOCAL_CLIENT_HOSTS:
        raise ActorDenied(403, "local_demo_loopback_only", "The local demo reviewer is only available on loopback.")
    actor = LOCAL_REVIEWER
    if not actor.can(REVIEW):
        raise ActorDenied(403, "capability_denied", "This actor cannot review proposals.")
    return actor
