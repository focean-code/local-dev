"""Hosted SaaS auth and tenant context scaffolding.

This module keeps external provider wiring explicit and isolated:
- Supabase JWT verification (tenant/workspace context)
- GitHub App token generation for per-installation access
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from typing import Any


@dataclasses.dataclass
class TenantContext:
    tenant_id: str
    workspace_id: str
    user_id: str
    email: str
    roles: list[str]


class SupabaseTenantAuth:
    def __init__(self, jwt_secret: str):
        self.jwt_secret = jwt_secret

    def verify_token(self, token: str) -> TenantContext:
        """Verify Supabase JWT and map it into tenant context.

        Notes:
        - If python-jose is installed, JWT signature verification is enforced.
        - Without jose, this raises a clear runtime error.
        """
        try:
            from jose import jwt  # type: ignore
        except Exception as e:
            raise RuntimeError("python-jose is required for JWT verification") from e

        payload = jwt.decode(token, self.jwt_secret, algorithms=["HS256"], options={"verify_aud": False})
        app_meta = payload.get("app_metadata", {}) or {}
        user_meta = payload.get("user_metadata", {}) or {}
        tenant_id = str(app_meta.get("tenant_id") or user_meta.get("tenant_id") or "default")
        workspace_id = str(app_meta.get("workspace_id") or user_meta.get("workspace_id") or tenant_id)
        roles = list(app_meta.get("roles") or ["member"])
        return TenantContext(
            tenant_id=tenant_id,
            workspace_id=workspace_id,
            user_id=str(payload.get("sub", "")),
            email=str(payload.get("email", "")),
            roles=[str(r) for r in roles],
        )


class GitHubAppAuth:
    """GitHub App auth scaffolding for installation access tokens."""

    def __init__(self, app_id: str, private_key_pem: str):
        self.app_id = app_id
        self.private_key_pem = private_key_pem

    def create_app_jwt(self, ttl_seconds: int = 540) -> str:
        try:
            import jwt as pyjwt  # type: ignore
        except Exception as e:
            raise RuntimeError("PyJWT is required for GitHub App JWT generation") from e

        now = int(time.time())
        payload = {"iat": now - 30, "exp": now + ttl_seconds, "iss": self.app_id}
        token = pyjwt.encode(payload, self.private_key_pem, algorithm="RS256")
        return token if isinstance(token, str) else token.decode("utf-8")

    def installation_token_request(
        self,
        installation_id: str,
        app_jwt: str,
        repositories: list[str] | None = None,
    ) -> dict[str, Any]:
        """Build request components for installation token call.

        Caller can execute this request in whichever HTTP client is approved.
        """
        body: dict[str, Any] = {}
        if repositories:
            body["repositories"] = repositories
        return {
            "url": f"https://api.github.com/app/installations/{installation_id}/access_tokens",
            "headers": {
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {app_jwt}",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            "json": body,
        }


def make_idempotency_key(tenant_id: str, event_type: str, payload: dict[str, Any]) -> str:
    raw = json.dumps({"t": tenant_id, "e": event_type, "p": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
