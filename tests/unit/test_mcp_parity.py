"""Unit tests for MCP parity tools, resources, prompts, and scope classification."""

from __future__ import annotations

from wealthtracker.mcp.auth import READ_TOOL_NAMES, WRITE_TOOL_NAMES
from wealthtracker.mcp.server import (
    insurance_renewal_review,
    loan_payment_plan,
    monthly_net_worth_review,
    server,
)


def test_mcp_parity_scopes_registered() -> None:
    assert {
        "get_net_worth_history",
        "get_upcoming_obligations",
        "list_insurance_policies",
    } <= READ_TOOL_NAMES
    assert {
        "create_insurance_policy",
        "record_premium_payment",
        "update_monthly_income",
    } <= WRITE_TOOL_NAMES


async def test_mcp_parity_tools_resources_and_prompts_exposed() -> None:
    tools = await server.list_tools()
    tool_names = {tool.name for tool in tools}
    assert {
        "get_net_worth_history",
        "get_upcoming_obligations",
        "list_insurance_policies",
        "create_insurance_policy",
        "record_premium_payment",
        "update_monthly_income",
    } <= tool_names

    resources = await server.list_resources()
    resource_uris = {str(res.uri) for res in resources}
    assert {
        "wealth://household/summary",
        "wealth://networth/history",
        "wealth://activity/recent",
    } <= resource_uris

    templates = await server.list_resource_templates()
    template_uris = {str(tpl.uri_template) for tpl in templates}
    assert {
        "wealth://assets/{asset_id}",
        "wealth://loans/{loan_id}",
        "wealth://insurance/{policy_id}",
    } <= template_uris

    prompts = await server.list_prompts()
    prompt_names = {prompt.name for prompt in prompts}
    assert {
        "monthly_net_worth_review",
        "loan_payment_plan",
        "insurance_renewal_review",
    } <= prompt_names


def test_mcp_prompt_text() -> None:
    assert "2026-12" in monthly_net_worth_review("2026-12")
    assert "500000" in loan_payment_plan(500000)
    assert "45 days" in insurance_renewal_review(45)
