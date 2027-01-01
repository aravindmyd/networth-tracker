"""MCP OAuth resource-server authentication and scope helpers.

The ASGI wrapper resolves either an OAuth 2.1 access token or the interim static
``WT_MCP_AUTH_TOKEN`` (or the development anonymous local mode), attaches the
authenticated principal to the ASGI scope state, and enforces per-tool scopes.
MCP handlers read the per-request principal from the Starlette request attached to
their request context (not a spawned-task contextvar).
"""

from __future__ import annotations

import hmac
import json
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from fastapi.responses import JSONResponse
from mcp.server.mcpserver.exceptions import ToolError

from wealthtracker.auth.rate_limit import (
    RateLimitUnavailableError,
    api_token_rate_limiter,
)
from wealthtracker.config import Settings
from wealthtracker.db import session_factory
from wealthtracker.oauth import (
    canonical_resource,
    protected_resource_metadata_url,
    scope_base_url,
    utcnow,
    validate_access_token,
)

_request_auth_var: ContextVar[MCPAuthContext | None] = ContextVar(
    "mcp_request_auth", default=None
)

READ_TOOL_NAMES = frozenset(
    {
        "get_net_worth",
        "get_net_worth_history",
        "get_upcoming_obligations",
        "list_assets",
        "get_asset",
        "list_loans",
        "get_loan",
        "list_insurance_policies",
        "list_transactions",
        "list_credit_cards",
        "list_credit_card_bills",
        "list_goals",
        "get_goals_summary",
        "get_goal",
        "list_expenses",
        "get_expense",
        "get_expense_summary",
        "list_expense_categories",
        "list_recurring_expenses",
        "list_income",
        "get_latest_income",
        "list_asset_valuations",
        "get_loan_schedule",
        "list_loan_payments",
        "get_insurance_policy",
        "list_cash_transactions",
        "list_business_transactions",
        "list_investment_transactions",
        "get_latest_metal_rates",
        "list_notifications",
        "get_household",
        "list_owners",
        "list_custom_views",
        "list_income_entries",
    }
)
WRITE_TOOL_NAMES = frozenset(
    {
        "create_asset",
        "record_valuation",
        "record_units_nav",
        "dispose_asset",
        "create_loan",
        "record_loan_payment",
        "record_prepayment",
        "close_loan",
        "create_insurance_policy",
        "record_premium_payment",
        "update_monthly_income",
        "create_credit_card",
        "update_credit_card",
        "delete_credit_card",
        "upsert_credit_card_bill",
        "mark_credit_card_bill_paid",
        "toggle_credit_card_bill_split",
        "delete_credit_card_bill",
        "create_goal",
        "update_goal",
        "delete_goal",
        "create_expense",
        "update_expense",
        "delete_expense",
        "create_expense_category",
        "update_expense_category",
        "delete_expense_category",
        "create_recurring_expense",
        "update_recurring_expense",
        "delete_recurring_expense",
        "log_recurring_expense",
        "update_asset",
        "update_loan",
        "update_insurance_policy",
        "delete_insurance_policy",
        "create_cash_transaction",
        "delete_cash_transaction",
        "create_business_transaction",
        "delete_business_transaction",
        "create_investment_transaction",
        "delete_investment_transaction",
        "record_metal_rates",
        "dismiss_notification",
        "dismiss_all_notifications",
        "restore_notification",
        "create_owner",
        "update_owner",
        "create_custom_view",
        "update_custom_view",
        "delete_custom_view",
        "create_net_worth_snapshot",
        "create_income_entry",
        "update_income_entry",
        "delete_income_entry",
    }
)
READ_MCP_METHODS = frozenset(
    {
        "resources/list",
        "resources/read",
        "resources/templates/list",
        "resources/subscribe",
        "resources/unsubscribe",
        "prompts/list",
        "prompts/get",
    }
)


@dataclass(frozen=True, slots=True)
class MCPAuthContext:
    mode: str  # oauth / static / anonymous
    scopes: frozenset[str]
    read_scope: str
    write_scope: str
    user_id: int | None = None
    household_id: int | None = None
    client_id: str | None = None
    client_name: str | None = None
    token_id: int | None = None

    @property
    def is_oauth(self) -> bool:
        return self.mode == "oauth"

    @property
    def actor(self) -> str | None:
        if self.is_oauth:
            return self.client_name or self.client_id
        return None


def legacy_auth_context(
    settings: Settings, mode: str = "anonymous"
) -> MCPAuthContext:
    read_scope = settings.mcp_read_scope
    write_scope = settings.mcp_write_scope
    return MCPAuthContext(
        mode=mode,
        scopes=frozenset({read_scope, write_scope}),
        read_scope=read_scope,
        write_scope=write_scope,
    )


def default_auth_context() -> MCPAuthContext:
    """Fail-closed principal when no per-request authentication context is present."""
    return MCPAuthContext(
        mode="deny",
        scopes=frozenset(),
        read_scope="wealth:read",
        write_scope="wealth:write",
    )


def required_scope_for_tool_name(
    name: str | None, read_scope: str, write_scope: str
) -> str:
    if name in READ_TOOL_NAMES:
        return read_scope
    # Unknown or write tools require the write scope (fail closed for new tools).
    return write_scope


def auth_from_request(request: Any) -> MCPAuthContext | None:
    if request is None:
        return None
    state = getattr(request, "state", None)
    if state is None:
        return None
    auth = getattr(state, "mcp_auth", None)
    return auth if isinstance(auth, MCPAuthContext) else None


def auth_from_context(ctx: Any = None) -> MCPAuthContext:
    request = None
    if ctx is not None:
        try:
            request_context = ctx.request_context
            request = request_context.request
        except Exception:
            request = None
    return (
        auth_from_request(request)
        or _request_auth_var.get()
        or default_auth_context()
    )


def require_tool_scope(ctx: Any, tool_name: str) -> MCPAuthContext:
    auth = auth_from_context(ctx)
    if auth.mode == "deny":
        raise ToolError("Authentication required")
    required = required_scope_for_tool_name(tool_name, auth.read_scope, auth.write_scope)
    if required not in auth.scopes:
        raise ToolError(f"Insufficient scope: {required}")
    return auth


def require_read_scope(ctx: Any = None) -> MCPAuthContext:
    auth = auth_from_context(ctx)
    if auth.mode == "deny":
        raise ToolError("Authentication required")
    if auth.read_scope not in auth.scopes:
        raise ToolError(f"Insufficient scope: {auth.read_scope}")
    return auth


def resolve_household_id(auth: MCPAuthContext, requested: int | None) -> int:
    if auth.mode == "deny":
        raise ToolError("Authentication required")
    if auth.is_oauth:
        if auth.household_id is None:
            raise ToolError("OAuth token is not bound to a household")
        if requested is not None and requested != auth.household_id:
            raise ToolError(
                "household_id does not match the authenticated token household"
            )
        return auth.household_id
    return requested if requested is not None else 1


def can_access_household(auth: MCPAuthContext, household_id: int) -> bool:
    if auth.mode == "deny":
        return False
    if not auth.is_oauth:
        return True
    return auth.household_id == household_id


def _www_authenticate(
    settings: Settings,
    base_url: str,
    *,
    error: str | None = None,
    description: str | None = None,
    scopes: list[str] | None = None,
) -> str:
    parts: list[str] = []
    if error:
        parts.append(f"error=\"{error}\"")
        if description:
            parts.append(f"error_description=\"{description}\"")
    parts.append(
        f"resource_metadata=\"{protected_resource_metadata_url(base_url)}\""
    )
    if scopes:
        joined = " ".join(scopes)
        parts.append(f"scope=\"{joined}\"")
    return "Bearer " + ", ".join(parts)


async def _enforce_mcp_token_rate_limit(
    scope: dict[str, Any],
    receive: Any,
    send: Any,
    settings: Settings,
    auth_ctx: MCPAuthContext,
) -> bool:
    """Apply the verified-credential bucket; disabled when max_requests is 0."""
    if settings.api_rate_limit_max_requests <= 0:
        return True
    if auth_ctx.mode not in {"oauth", "static"}:
        return True
    token_bucket_key = (
        f"oauth:{auth_ctx.token_id}" if auth_ctx.mode == "oauth" else "static"
    )
    try:
        token_decision = await api_token_rate_limiter.hit(
            token_bucket_key,
            max_requests=settings.api_rate_limit_max_requests,
            window_seconds=settings.api_rate_limit_window_seconds,
        )
    except RateLimitUnavailableError:
        await _send_json(
            scope,
            receive,
            send,
            503,
            {"detail": "Internal server error"},
            headers={"Retry-After": "1", "Cache-Control": "no-store"},
        )
        return False
    if not token_decision.allowed:
        await _send_json(
            scope,
            receive,
            send,
            429,
            {"detail": "Too many requests. Try again later."},
            headers={
                "Retry-After": str(token_decision.retry_after or 1),
                "Cache-Control": "no-store",
            },
        )
        return False
    return True


def _all_scopes(settings: Settings) -> list[str]:
    scopes: list[str] = []
    for raw in (settings.mcp_read_scope, settings.mcp_write_scope):
        scope = raw.strip()
        if scope and scope not in scopes:
            scopes.append(scope)
    return scopes


async def _send_json(
    scope: dict[str, Any],
    receive: Any,
    send: Any,
    status_code: int,
    payload: dict[str, Any],
    headers: dict[str, str] | None = None,
) -> None:
    response = JSONResponse(payload, status_code=status_code, headers=headers)
    await response(scope, receive, send)


async def _read_request_body(receive: Any) -> bytes | None:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message.get("type") == "http.disconnect":
            return None
        if message.get("type") != "http.request":
            continue
        chunks.append(message.get("body", b""))
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


def _required_scopes_for_payload(
    payload: Any, auth: MCPAuthContext
) -> set[str]:
    messages = payload if isinstance(payload, list) else [payload]
    required: set[str] = set()
    for message in messages:
        if not isinstance(message, dict):
            continue
        method = message.get("method")
        if method == "tools/call":
            params = message.get("params")
            name = params.get("name") if isinstance(params, dict) else None
            scope = required_scope_for_tool_name(
                name if isinstance(name, str) else None,
                auth.read_scope,
                auth.write_scope,
            )
            if scope:
                required.add(scope)
        elif method in READ_MCP_METHODS:
            required.add(auth.read_scope)
    return required


def _tool_scope_filter_middleware():
    async def middleware(ctx: Any, call_next: Any) -> Any:
        auth = auth_from_request(getattr(ctx, "request", None)) or default_auth_context()
        token = _request_auth_var.set(auth)
        try:
            result = await call_next(ctx)
            if getattr(ctx, "method", None) != "tools/list":
                return result
            if isinstance(result, dict):
                tools = result.get("tools")
                if not isinstance(tools, list):
                    return result
                allowed_dicts = [
                    tool
                    for tool in tools
                    if (
                        required_scope_for_tool_name(
                            tool.get("name") if isinstance(tool, dict) else None,
                            auth.read_scope,
                            auth.write_scope,
                        )
                        in (None, *auth.scopes)
                    )
                ]
                if len(allowed_dicts) != len(tools):
                    return {**result, "tools": allowed_dicts}
                return result
            tools = getattr(result, "tools", None)
            if not isinstance(tools, list):
                return result
            allowed = [
                tool
                for tool in tools
                if (
                    required_scope_for_tool_name(
                        getattr(tool, "name", None),
                        auth.read_scope,
                        auth.write_scope,
                    )
                    in (None, *auth.scopes)
                )
            ]
            if len(allowed) != len(tools):
                return result.model_copy(update={"tools": allowed})
            return result
        finally:
            _request_auth_var.reset(token)

    return middleware


FILTER_TOOLS_MIDDLEWARE = _tool_scope_filter_middleware()


def mcp_auth_app(inner: Any, settings: Settings):
    """ASGI wrapper enforcing OAuth/static auth, scopes and disable switch on /mcp."""

    async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await inner(scope, receive, send)
            return
        if not settings.mcp_enabled:
            await _send_json(
                scope,
                receive,
                send,
                404,
                {"detail": "MCP is disabled"},
                headers={"Cache-Control": "no-store"},
            )
            return

        base_url = scope_base_url(scope, settings)
        audience = canonical_resource(base_url)
        all_scopes = _all_scopes(settings)
        auth_headers = [
            value.decode("latin-1").strip()
            for key, value in (scope.get("headers") or [])
            if key.decode("latin-1").lower() == "authorization"
        ]
        if len(auth_headers) > 1:
            await _send_json(
                scope,
                receive,
                send,
                401,
                {"detail": "Multiple Authorization headers are not allowed"},
                headers={
                    "WWW-Authenticate": _www_authenticate(
                        settings,
                        base_url,
                        error="invalid_request",
                        description="Multiple Authorization headers are not allowed",
                        scopes=all_scopes,
                    ),
                    "Cache-Control": "no-store",
                },
            )
            return
        auth_header = auth_headers[0] if auth_headers else ""
        static_token = settings.mcp_auth_token.strip()
        auth_ctx: MCPAuthContext | None = None
        invalid_description: str | None = None
        token_rate_limit_checked = False

        if not auth_header:
            if static_token or settings.is_production:
                await _send_json(
                    scope,
                    receive,
                    send,
                    401,
                    {"detail": "MCP authentication required"},
                    headers={
                        "WWW-Authenticate": _www_authenticate(
                            settings, base_url, scopes=all_scopes
                        ),
                        "Cache-Control": "no-store",
                    },
                )
                return
            auth_ctx = legacy_auth_context(settings, "anonymous")
        else:
            scheme, _, credentials = auth_header.partition(" ")
            if scheme.lower() != "bearer" or not credentials.strip():
                invalid_description = "Authorization header must use Bearer"
            else:
                raw_token = credentials.strip()
                if static_token and hmac.compare_digest(
                    raw_token.encode("utf-8"), static_token.encode("utf-8")
                ):
                    auth_ctx = legacy_auth_context(settings, "static")
                elif raw_token.startswith("wt_at_"):
                    async with session_factory()() as session:
                        principal = await validate_access_token(
                            session, raw_token, audience
                        )
                        if principal is not None:
                            auth_ctx = MCPAuthContext(
                                mode="oauth",
                                scopes=frozenset(principal.token.scopes or []),
                                read_scope=settings.mcp_read_scope,
                                write_scope=settings.mcp_write_scope,
                                user_id=principal.user.id,
                                household_id=principal.token.household_id,
                                client_id=principal.client.client_id,
                                client_name=principal.client.client_name,
                                token_id=principal.token.id,
                            )
                            # Check the per-token bucket before stamping last_used_at/commit
                            # so rejected 429/503 requests do not mutate the token row.
                            if not await _enforce_mcp_token_rate_limit(
                                scope, receive, send, settings, auth_ctx
                            ):
                                return
                            token_rate_limit_checked = True
                            principal.token.last_used_at = utcnow()
                            await session.commit()
                if auth_ctx is None and invalid_description is None:
                    invalid_description = "The access token is invalid or expired"

            if auth_ctx is None:
                await _send_json(
                    scope,
                    receive,
                    send,
                    401,
                    {"detail": "MCP authentication required"},
                    headers={
                        "WWW-Authenticate": _www_authenticate(
                            settings,
                            base_url,
                            error="invalid_token",
                            description=invalid_description or "Invalid token",
                            scopes=all_scopes,
                        ),
                        "Cache-Control": "no-store",
                    },
                )
                return

        # Apply the per-token bucket only after OAuth/static credential verification; the
        # pre-auth IP bucket is enforced by the general middleware for every /mcp/ request.
        if not token_rate_limit_checked and not await _enforce_mcp_token_rate_limit(
            scope, receive, send, settings, auth_ctx
        ):
            return

        state = scope.get("state")
        if not isinstance(state, dict):
            state = {}
            scope["state"] = state
        state["mcp_auth"] = auth_ctx

        if scope.get("method", "").upper() == "POST":
            body = await _read_request_body(receive)
            if body is None:
                await _send_json(
                    scope,
                    receive,
                    send,
                    400,
                    {"detail": "Client disconnected"},
                    headers={"Cache-Control": "no-store"},
                )
                return
            if body:
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeDecodeError):
                    payload = None
                if payload is not None:
                    required_scopes = _required_scopes_for_payload(payload, auth_ctx)
                    missing = sorted(
                        required_scopes.difference(auth_ctx.scopes)
                    )
                    if missing:
                        required_scope = missing[0]
                        await _send_json(
                            scope,
                            receive,
                            send,
                            403,
                            {
                                "detail": "Insufficient scope",
                                "error": "insufficient_scope",
                                "required_scope": required_scope,
                            },
                            headers={
                                "WWW-Authenticate": _www_authenticate(
                                    settings,
                                    base_url,
                                    error="insufficient_scope",
                                    description=f"Required scope: {required_scope}",
                                    scopes=[required_scope],
                                ),
                                "Cache-Control": "no-store",
                            },
                        )
                        return
            body_sent = False

            async def replay_receive() -> dict[str, Any]:
                nonlocal body_sent
                if not body_sent:
                    body_sent = True
                    return {
                        "type": "http.request",
                        "body": body,
                        "more_body": False,
                    }
                return await receive()

            await inner(scope, replay_receive, send)
            return

        await inner(scope, receive, send)

    return app
