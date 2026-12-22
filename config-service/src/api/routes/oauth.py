"""
OAuth flows for integration connections.

Implements the standard OAuth 2.0 Authorization Code flow:
1. GET  /start/{provider}    → redirect user to provider consent page
2. GET  /callback/{provider} → receive code, exchange for token, save integration

No auth required on these endpoints — they're browser redirects,
not API calls. Team ID uses the default (single-tenant MVP).
"""

import base64
import secrets
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.settings import settings
from src.db.database import get_db
from src.db.models import Integration, IntegrationStatus, IntegrationType
from fastapi import Depends

router = APIRouter()

DEFAULT_TEAM_ID = "00000000-0000-0000-0000-000000000002"

_oauth_states: dict[str, dict] = {}


def _web_ui_url() -> str:
    return settings.web_ui_url.rstrip("/")


# =============================================================================
# Notion OAuth
# =============================================================================

@router.get("/start/notion")
async def notion_oauth_start():
    """Redirect to Notion's OAuth consent page."""
    if not settings.notion_oauth_client_id:
        raise HTTPException(400, "Notion OAuth not configured. Set NOTION_OAUTH_CLIENT_ID.")

    state = secrets.token_urlsafe(32)
    _oauth_states[state] = {"provider": "notion", "team_id": DEFAULT_TEAM_ID}

    params = {
        "client_id": settings.notion_oauth_client_id,
        "response_type": "code",
        "owner": "user",
        "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/notion",
        "state": state,
    }

    return RedirectResponse(
        f"https://api.notion.com/v1/oauth/authorize?{urlencode(params)}"
    )


@router.get("/callback/notion")
async def notion_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Handle Notion OAuth callback: exchange code for token, save integration."""
    stored = _oauth_states.pop(state, None)
    if not stored or stored["provider"] != "notion":
        raise HTTPException(400, "Invalid or expired OAuth state")

    team_id = stored["team_id"]

    credentials = base64.b64encode(
        f"{settings.notion_oauth_client_id}:{settings.notion_oauth_client_secret}".encode()
    ).decode()

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://api.notion.com/v1/oauth/token",
            headers={
                "Authorization": f"Basic {credentials}",
                "Content-Type": "application/json",
            },
            json={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/notion",
            },
        )

    if resp.status_code != 200:
        error_detail = resp.text[:200]
        return RedirectResponse(
            f"{_web_ui_url()}/integrations?error=notion_auth_failed&detail={error_detail}"
        )

    token_data = resp.json()
    access_token = token_data.get("access_token", "")
    workspace_name = token_data.get("workspace_name", "")
    workspace_id = token_data.get("workspace_id", "")
    bot_id = token_data.get("bot_id", "")

    existing = await db.execute(
        select(Integration).where(
            Integration.team_id == team_id,
            Integration.type == IntegrationType.notion,
        )
    )
    integration = existing.scalar_one_or_none()

    config = {
        "api_key": access_token,
        "workspace_name": workspace_name,
        "workspace_id": workspace_id,
        "bot_id": bot_id,
        "auth_method": "oauth",
    }

    if integration:
        integration.config_enc = config
        integration.status = IntegrationStatus.active
        integration.error_message = None
        integration.error_at = None
    else:
        integration = Integration(
            team_id=team_id,
            type=IntegrationType.notion,
            config_enc=config,
            status=IntegrationStatus.active,
        )
        db.add(integration)

    await db.commit()

    return RedirectResponse(f"{_web_ui_url()}/integrations?connected=notion")


# =============================================================================
# GitHub OAuth
# =============================================================================

@router.get("/start/github")
async def github_oauth_start():
    """Redirect to GitHub's OAuth consent page."""
    if not settings.github_oauth_client_id:
        raise HTTPException(400, "GitHub OAuth not configured. Set GITHUB_OAUTH_CLIENT_ID.")

    state = secrets.token_urlsafe(32)
    _oauth_states[state] = {"provider": "github", "team_id": DEFAULT_TEAM_ID}

    params = {
        "client_id": settings.github_oauth_client_id,
        "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/github",
        "scope": "repo read:org",
        "state": state,
    }

    return RedirectResponse(
        f"https://github.com/login/oauth/authorize?{urlencode(params)}"
    )


@router.get("/callback/github")
async def github_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Handle GitHub OAuth callback: exchange code for token, save integration."""
    stored = _oauth_states.pop(state, None)
    if not stored or stored["provider"] != "github":
        raise HTTPException(400, "Invalid or expired OAuth state")

    team_id = stored["team_id"]

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://github.com/login/oauth/access_token",
            headers={"Accept": "application/json"},
            json={
                "client_id": settings.github_oauth_client_id,
                "client_secret": settings.github_oauth_client_secret,
                "code": code,
                "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/github",
            },
        )

    if resp.status_code != 200:
        return RedirectResponse(
            f"{_web_ui_url()}/integrations?error=github_auth_failed"
        )

    token_data = resp.json()
    access_token = token_data.get("access_token", "")

    if not access_token:
        error = token_data.get("error_description", token_data.get("error", "unknown"))
        return RedirectResponse(
            f"{_web_ui_url()}/integrations?error=github_auth_failed&detail={error}"
        )

    async with httpx.AsyncClient(timeout=10.0) as client:
        user_resp = await client.get(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Accept": "application/vnd.github.v3+json",
            },
        )
        user_data = user_resp.json() if user_resp.status_code == 200 else {}

    github_login = user_data.get("login", "")
    scope = token_data.get("scope", "")

    existing = await db.execute(
        select(Integration).where(
            Integration.team_id == team_id,
            Integration.type == IntegrationType.github,
        )
    )
    integration = existing.scalar_one_or_none()

    config = {
        "token": access_token,
        "github_login": github_login,
        "scope": scope,
        "auth_method": "oauth",
    }

    if integration:
        integration.config_enc = {**integration.config_enc, **config}
        integration.status = IntegrationStatus.active
        integration.error_message = None
        integration.error_at = None
    else:
        integration = Integration(
            team_id=team_id,
            type=IntegrationType.github,
            config_enc=config,
            status=IntegrationStatus.active,
        )
        db.add(integration)

    await db.commit()

    return RedirectResponse(f"{_web_ui_url()}/integrations?connected=github")


# =============================================================================
# Google OAuth
# =============================================================================

GOOGLE_SCOPES = "https://www.googleapis.com/auth/drive.readonly https://www.googleapis.com/auth/documents.readonly"


@router.get("/start/google")
async def google_oauth_start():
    """Redirect to Google's OAuth consent page."""
    if not settings.google_oauth_client_id:
        raise HTTPException(400, "Google OAuth not configured. Set GOOGLE_OAUTH_CLIENT_ID.")

    state = secrets.token_urlsafe(32)
    _oauth_states[state] = {"provider": "google", "team_id": DEFAULT_TEAM_ID}

    params = {
        "client_id": settings.google_oauth_client_id,
        "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/google",
        "response_type": "code",
        "scope": GOOGLE_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }

    return RedirectResponse(
        f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"
    )


@router.get("/callback/google")
async def google_oauth_callback(
    code: str = Query(...),
    state: str = Query(...),
    db: AsyncSession = Depends(get_db),
):
    """Handle Google OAuth callback: exchange code for token, save integration."""
    stored = _oauth_states.pop(state, None)
    if not stored or stored["provider"] != "google":
        raise HTTPException(400, "Invalid or expired OAuth state")

    team_id = stored["team_id"]

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "code": code,
                "client_id": settings.google_oauth_client_id,
                "client_secret": settings.google_oauth_client_secret,
                "redirect_uri": f"{_web_ui_url()}/api/oauth/callback/google",
                "grant_type": "authorization_code",
            },
        )

    if resp.status_code != 200:
        error_detail = resp.text[:200]
        return RedirectResponse(
            f"{_web_ui_url()}/integrations?error=google_auth_failed&detail={error_detail}"
        )

    token_data = resp.json()
    access_token = token_data.get("access_token", "")
    refresh_token = token_data.get("refresh_token", "")

    async with httpx.AsyncClient(timeout=10.0) as client:
        user_resp = await client.get(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        user_data = user_resp.json() if user_resp.status_code == 200 else {}

    email = user_data.get("email", "")

    existing = await db.execute(
        select(Integration).where(
            Integration.team_id == team_id,
            Integration.type == IntegrationType.google_drive,
        )
    )
    integration = existing.scalar_one_or_none()

    config = {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "email": email,
        "auth_method": "oauth",
    }

    if integration:
        integration.config_enc = config
        integration.status = IntegrationStatus.active
        integration.error_message = None
        integration.error_at = None
    else:
        integration = Integration(
            team_id=team_id,
            type=IntegrationType.google_drive,
            config_enc=config,
            status=IntegrationStatus.active,
        )
        db.add(integration)

    await db.commit()

    return RedirectResponse(f"{_web_ui_url()}/integrations?connected=google_drive")


# =============================================================================
# Status endpoint
# =============================================================================

@router.get("/providers")
async def list_oauth_providers():
    """List which OAuth providers are configured."""
    return {
        "success": True,
        "result": {
            "notion": {
                "configured": bool(settings.notion_oauth_client_id),
                "start_url": "/api/v1/oauth/start/notion",
            },
            "github": {
                "configured": bool(settings.github_oauth_client_id),
                "start_url": "/api/v1/oauth/start/github",
            },
            "google_drive": {
                "configured": bool(settings.google_oauth_client_id),
                "start_url": "/api/v1/oauth/start/google",
            },
        },
    }
