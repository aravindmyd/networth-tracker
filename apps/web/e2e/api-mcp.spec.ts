import {
  BASE_URL,
  E2E_EMAIL,
  E2E_MCP_TOKEN,
  expect,
  resolveKnownPassword,
  test,
  uniqueSuffix,
} from './support';

interface JsonRpcMessage {
  id?: number;
  result?: Record<string, unknown>;
  error?: { message?: string };
}

function parseMcpMessages(body: string, contentType: string): JsonRpcMessage[] {
  if (contentType.includes('text/event-stream')) {
    return body
      .split(/\r?\n/)
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trim())
      .filter((data) => data && data !== '[DONE]')
      .map((data) => JSON.parse(data) as JsonRpcMessage);
  }
  return [JSON.parse(body) as JsonRpcMessage];
}

test('health, OpenAPI, REST login, agent token lifecycle and MCP smoke', async ({
  page,
  playwright,
}) => {
  const health = await page.request.get(`${BASE_URL}/health`);
  expect(health.status()).toBe(200);
  const healthBody = (await health.json()) as { status: string; environment: string };
  expect(healthBody.status).toBe('ok');
  expect(healthBody.environment).toBe('development');

  const ready = await page.request.get(`${BASE_URL}/ready`, {
    headers: { 'X-Request-ID': 'e2e-ready-1' },
  });
  expect(ready.status()).toBe(200);
  expect(ready.headers()['x-request-id']).toBe('e2e-ready-1');
  expect(ready.headers()['cache-control']).toBe('no-store');
  const readyBody = (await ready.json()) as {
    status: string;
    checks: Record<string, string>;
  };
  expect(readyBody.status).toBe('ready');
  expect(readyBody.checks).toEqual({ database: 'ok', rate_limit_store: 'ok' });

  const docs = await page.request.get(`${BASE_URL}/docs`);
  expect(docs.status()).toBe(200);
  expect((await docs.text()).toLowerCase()).toContain('swagger');

  const openapi = await page.request.get(`${BASE_URL}/openapi.json`);
  expect(openapi.status()).toBe(200);
  const schema = (await openapi.json()) as { paths: Record<string, unknown> };
  expect(schema.paths['/api/v1/networth']).toBeTruthy();
  expect(schema.paths['/api/v1/agent-tokens']).toBeTruthy();

  const password = await resolveKnownPassword(playwright);
  const api = await playwright.request.newContext({ baseURL: BASE_URL });
  try {
    const login = await api.post('/api/v1/auth/login', {
      data: { email: E2E_EMAIL, password },
    });
    expect(login.status()).toBe(200);
    const auth = (await login.json()) as { user: { email: string } };
    expect(auth.user.email).toBe(E2E_EMAIL);
    const networth = await api.get('/api/v1/networth');
    expect(networth.status()).toBe(200);
    expect(networth.headers()['x-request-id']).toBeTruthy();
    const networthBody = (await networth.json()) as { net_worth_paise: number };
    expect(typeof networthBody.net_worth_paise).toBe('number');

    const probeId = `e2e-probe-${uniqueSuffix()}`;
    const missing = await api.get('/api/v1/assets/999999', {
      headers: { 'X-Request-ID': probeId },
    });
    expect(missing.status()).toBe(404);
    expect(missing.headers()['x-request-id']).toBe(probeId);
    const missingBody = (await missing.json()) as {
      error: { code: string; request_id: string; message: string };
      detail: string;
    };
    expect(missingBody.error.code).toBe('not_found');
    expect(missingBody.error.request_id).toBe(probeId);
    expect(missingBody.detail).toBe(missingBody.error.message);
  } finally {
    await api.dispose();
  }

  const tokenName = `E2E Agent ${uniqueSuffix()}`;
  await page.goto('/settings#agent');
  const agentSection = page.locator('#agent');
  await expect(page.locator('#agent-token-name')).toBeVisible();
  await page.locator('#agent-token-name').fill(tokenName);
  await agentSection.getByRole('button', { name: 'Create agent token' }).click();
  await expect(agentSection.locator('.notice')).toContainText(
    `Agent token “${tokenName}” created.`,
  );
  const tokenInput = page.getByLabel(`Token for ${tokenName}`);
  await expect(tokenInput).toBeVisible();
  const agentToken = await tokenInput.inputValue();
  expect(agentToken.startsWith('wt_agent_')).toBeTruthy();
  await agentSection.getByRole('button', { name: 'I have saved it' }).click();

  const agentApi = await playwright.request.newContext({ baseURL: BASE_URL });
  try {
    const bearerHeaders = { Authorization: `Bearer ${agentToken}` };
    const bearerNetworth = await agentApi.get('/api/v1/networth', {
      headers: bearerHeaders,
    });
    expect(bearerNetworth.status()).toBe(200);

    const deniedWrite = await agentApi.post('/api/v1/assets', {
      headers: bearerHeaders,
      data: { category: 'cash', name: 'Denied by read token' },
    });
    expect(deniedWrite.status()).toBe(403);
    const deniedBody = (await deniedWrite.json()) as {
      detail: string;
      error: { code: string; request_id: string };
    };
    expect(deniedBody.detail).toContain('wealth:write');
    expect(deniedBody.error.code).toBe('forbidden');
    expect(deniedWrite.headers()['x-request-id']).toBe(deniedBody.error.request_id);

    const revokeButton = page.getByRole('button', {
      name: `Revoke agent token ${tokenName}`,
    });
    await expect(revokeButton).toBeVisible();
    await revokeButton.click();
    const revokeHeading = agentSection.getByRole('heading', {
      name: `Revoke agent token “${tokenName}”?`,
    });
    await expect(revokeHeading).toBeFocused();
    await expect(agentSection).toContainText(`Revoke agent token “${tokenName}”?`);
    await page.keyboard.press('Escape');
    await expect(revokeHeading).toHaveCount(0);
    await expect(revokeButton).toBeFocused();
    await revokeButton.click();
    await expect(revokeHeading).toBeFocused();
    await agentSection.getByRole('button', { name: 'Revoke token', exact: true }).click();
    await expect(agentSection.locator('.notice')).toContainText(
      `Agent token “${tokenName}” revoked. Clients using it will receive 401.`,
    );

    const revoked = await agentApi.get('/api/v1/networth', { headers: bearerHeaders });
    expect(revoked.status()).toBe(401);
  } finally {
    await agentApi.dispose();
  }

  expect(E2E_MCP_TOKEN.length).toBeGreaterThanOrEqual(32);
  const mcp = await playwright.request.newContext({ baseURL: BASE_URL });
  try {
    const baseHeaders = {
      Accept: 'application/json, text/event-stream',
      'Content-Type': 'application/json',
    };
    const initializePayload = {
      jsonrpc: '2.0',
      id: 1,
      method: 'initialize',
      params: {
        protocolVersion: '2025-06-18',
        capabilities: {},
        clientInfo: { name: 'e2e-smoke', version: '0.1' },
      },
    };

    const unauthenticated = await mcp.post('/mcp/', {
      headers: baseHeaders,
      data: initializePayload,
    });
    expect(unauthenticated.status()).toBe(401);
    expect(unauthenticated.headers()['www-authenticate']).toContain('Bearer');
    expect(unauthenticated.headers()['x-request-id']).toBeTruthy();

    const authHeaders = {
      ...baseHeaders,
      Authorization: `Bearer ${E2E_MCP_TOKEN}`,
    };
    const initialized = await mcp.post('/mcp/', {
      headers: authHeaders,
      data: initializePayload,
    });
    expect(initialized.status()).toBe(200);
    const sessionId = initialized.headers()['mcp-session-id'];
    expect(sessionId).toBeTruthy();
    const initializeMessage = parseMcpMessages(
      await initialized.text(),
      initialized.headers()['content-type'] ?? '',
    ).find((message) => message.id === 1);
    expect(
      (initializeMessage?.result?.serverInfo as { name?: string } | undefined)?.name,
    ).toBe('wealth-tracker');

    const sessionHeaders = { ...authHeaders, 'mcp-session-id': sessionId };
    const listed = await mcp.post('/mcp/', {
      headers: sessionHeaders,
      data: { jsonrpc: '2.0', id: 2, method: 'tools/list' },
    });
    expect(listed.status()).toBe(200);
    const listMessage = parseMcpMessages(
      await listed.text(),
      listed.headers()['content-type'] ?? '',
    ).find((message) => message.id === 2);
    const tools = (listMessage?.result?.tools ?? []) as { name: string }[];
    const toolNames = tools.map((tool) => tool.name);
    expect(toolNames).toHaveLength(88);
    expect(toolNames).toEqual(
      expect.arrayContaining([
        'get_net_worth',
        'get_net_worth_history',
        'get_upcoming_obligations',
        'list_insurance_policies',
        'list_assets',
        'create_asset',
        'record_units_nav',
        'create_insurance_policy',
        'record_premium_payment',
        'update_monthly_income',
        'list_credit_cards',
        'list_credit_card_bills',
        'mark_credit_card_bill_paid',
        'list_goals',
        'get_goals_summary',
        'list_expenses',
        'create_expense',
        'list_expense_categories',
        'list_recurring_expenses',
        'log_recurring_expense',
        'list_income',
        'update_asset',
        'get_loan_schedule',
        'get_insurance_policy',
        'list_cash_transactions',
        'list_business_transactions',
        'list_investment_transactions',
        'get_latest_metal_rates',
        'record_metal_rates',
        'list_notifications',
        'get_household',
        'list_owners',
        'list_custom_views',
        'create_net_worth_snapshot',
        'list_income_entries',
        'create_income_entry',
      ]),
    );
    expect(toolNames.some((name) => name.includes('statement_password'))).toBe(false);

    const called = await mcp.post('/mcp/', {
      headers: sessionHeaders,
      data: {
        jsonrpc: '2.0',
        id: 3,
        method: 'tools/call',
        params: { name: 'get_net_worth', arguments: { household_id: 1 } },
      },
    });
    expect(called.status()).toBe(200);
    const callMessage = parseMcpMessages(
      await called.text(),
      called.headers()['content-type'] ?? '',
    ).find((message) => message.id === 3);
    expect(callMessage?.result?.isError).not.toBe(true);
    const content = (callMessage?.result?.content ?? []) as { text?: string }[];
    expect(content.length).toBeGreaterThan(0);
    expect(content[0].text ?? '').toContain('net_worth');
  } finally {
    await mcp.dispose();
  }
});
