"""Unit tests for MCP parity tools, resources, prompts, and scope classification."""

from __future__ import annotations

from wealthtracker.mcp.auth import READ_TOOL_NAMES, WRITE_TOOL_NAMES
from wealthtracker.mcp.server import (
    insurance_renewal_review,
    loan_payment_plan,
    monthly_net_worth_review,
    server,
)

CASHFLOW_READ_TOOLS = {
    "list_expenses",
    "get_expense",
    "get_expense_summary",
    "list_expense_categories",
    "list_recurring_expenses",
    "list_income",
    "get_latest_income",
}
CASHFLOW_WRITE_TOOLS = {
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
}
LEDGER_READ_TOOLS = {
    "list_asset_valuations",
    "get_loan_schedule",
    "list_loan_payments",
    "get_insurance_policy",
    "list_cash_transactions",
    "list_business_transactions",
    "list_investment_transactions",
    "get_latest_metal_rates",
}
LEDGER_WRITE_TOOLS = {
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
}
ADMIN_INCOME_READ_TOOLS = {
    "list_notifications",
    "get_household",
    "list_owners",
    "list_custom_views",
    "list_income_entries",
}
ADMIN_INCOME_WRITE_TOOLS = {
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


def test_mcp_parity_scopes_registered() -> None:
    assert READ_TOOL_NAMES.isdisjoint(WRITE_TOOL_NAMES)
    assert {
        "get_net_worth_history",
        "get_upcoming_obligations",
        "list_insurance_policies",
        "list_credit_cards",
        "list_credit_card_bills",
        "list_goals",
        "get_goals_summary",
        "get_goal",
    } <= READ_TOOL_NAMES
    assert CASHFLOW_READ_TOOLS <= READ_TOOL_NAMES
    assert LEDGER_READ_TOOLS <= READ_TOOL_NAMES
    assert ADMIN_INCOME_READ_TOOLS <= READ_TOOL_NAMES
    assert {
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
    } <= WRITE_TOOL_NAMES
    assert CASHFLOW_WRITE_TOOLS <= WRITE_TOOL_NAMES
    assert LEDGER_WRITE_TOOLS <= WRITE_TOOL_NAMES
    assert ADMIN_INCOME_WRITE_TOOLS <= WRITE_TOOL_NAMES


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
        "list_credit_cards",
        "create_credit_card",
        "update_credit_card",
        "delete_credit_card",
        "list_credit_card_bills",
        "upsert_credit_card_bill",
        "mark_credit_card_bill_paid",
        "toggle_credit_card_bill_split",
        "delete_credit_card_bill",
        "list_goals",
        "get_goals_summary",
        "get_goal",
        "create_goal",
        "update_goal",
        "delete_goal",
    } <= tool_names
    assert tool_names >= (CASHFLOW_READ_TOOLS | CASHFLOW_WRITE_TOOLS)
    assert tool_names >= (LEDGER_READ_TOOLS | LEDGER_WRITE_TOOLS)
    assert tool_names >= (ADMIN_INCOME_READ_TOOLS | ADMIN_INCOME_WRITE_TOOLS)
    # Every registered tool must be disjointly classified in READ_TOOL_NAMES or WRITE_TOOL_NAMES.
    assert READ_TOOL_NAMES.isdisjoint(WRITE_TOOL_NAMES)
    assert tool_names == (READ_TOOL_NAMES | WRITE_TOOL_NAMES)
    assert tool_names == (READ_TOOL_NAMES ^ WRITE_TOOL_NAMES)
    # Statement password reveal MUST remain interactive browser session-only.
    assert not any("statement_password" in name for name in tool_names)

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
