import {
  apiPost,
  assertNoHorizontalOverflow,
  assertNoStatCardOverflow,
  BASE_URL,
  E2E_NAME,
  expect,
  getCsrfToken,
  test,
  uniqueSuffix,
} from './support';

interface CreatedId {
  id: number;
}

interface GoalListItem {
  id: number;
  name: string;
}

async function createCashAsset(page: Parameters<typeof apiPost>[0], name: string, paise: number) {
  const response = await apiPost(page, '/api/v1/assets', {
    category: 'cash',
    name,
    invested_paise: paise,
    current_value_paise: paise,
    owner_allocations: { [E2E_NAME]: 100 },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()) as CreatedId;
}

async function createGoal(page: Parameters<typeof apiPost>[0], data: Record<string, unknown>) {
  const response = await apiPost(page, '/api/v1/goals', data);
  expect(response.ok(), await response.text()).toBeTruthy();
  return (await response.json()) as CreatedId;
}

async function cleanupGoals(page: Parameters<typeof apiPost>[0], names: string[]) {
  if (names.length === 0) return;
  const response = await page.request.get(`${BASE_URL}/api/v1/goals`);
  if (!response.ok()) return;
  const body = (await response.json()) as { items: GoalListItem[] };
  const csrf = await getCsrfToken(page);
  for (const goal of body.items) {
    if (!names.includes(goal.name)) continue;
    const deleted = await page.request.delete(`${BASE_URL}/api/v1/goals/${goal.id}`, {
      headers: { 'X-CSRF-Token': csrf },
    });
    expect(deleted.ok() || deleted.status() === 404, await deleted.text()).toBeTruthy();
  }
}

async function archiveAssets(page: Parameters<typeof apiPost>[0], ids: number[]) {
  if (ids.length === 0) return;
  const csrf = await getCsrfToken(page);
  for (const id of ids) {
    const archived = await page.request.patch(`${BASE_URL}/api/v1/assets/${id}`, {
      headers: { 'X-CSRF-Token': csrf },
      data: { status: 'archived' },
    });
    expect(archived.ok(), await archived.text()).toBeTruthy();
  }
}

function statusGroup(page: Parameters<typeof apiPost>[0]) {
  return page.getByRole('group', { name: 'Goal status' });
}

test('desktop create flow validates empty fields, builds a goal card and aligns cards', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Goal Asset ${suffix}`;
  const goalName = `E2E Emergency Fund ${suffix}`;
  const secondGoalName = `E2E Home Reserve ${suffix}`;
  const goalNames = [goalName, secondGoalName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);

    await page.goto('/goals');
    await expect(page.getByRole('heading', { name: 'Goals', exact: true })).toBeVisible();
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(statusGroup(page).getByRole('button', { name: 'Active' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );

    const addGoal = page.locator('.pagehead').getByRole('button', { name: 'Add goal' });
    await addGoal.click();
    const dialog = page.getByRole('dialog', { name: 'Add goal' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Add goal', exact: true })).toBeFocused();

    await dialog.getByRole('button', { name: 'Add goal' }).click();
    await expect(dialog.locator('.form-error-summary')).toContainText('highlighted fields');
    await expect(dialog.locator('#goal-name')).toBeFocused();
    await expect(dialog.locator('#goal-name')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#goal-name')).toHaveAttribute(
      'aria-describedby',
      'goal-name-error',
    );
    await expect(dialog.locator('#goal-name-error')).toHaveText('Enter a goal name.');
    await expect(dialog.locator('#goal-target')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#goal-target')).toHaveAttribute(
      'aria-describedby',
      'goal-target-error',
    );
    await expect(dialog.locator('#goal-target-error')).toHaveText(
      'Enter a target amount greater than zero.',
    );

    await dialog.locator('#goal-name').fill(goalName);
    await dialog.locator('#goal-target').fill('100000');
    await dialog.locator('#goal-date').fill('2027-12-31');
    await dialog.locator('#goal-owner').selectOption(E2E_NAME);
    await dialog.locator('#goal-status').selectOption('active');
    await dialog.getByRole('button', { name: 'Add link' }).click();
    await expect(dialog.locator('.goal-link-row')).toHaveCount(1);
    await dialog.locator('#goal-link-target-0').selectOption(String(asset.id));
    await expect(dialog.locator('#goal-link-pct-0')).toHaveValue('100');
    await dialog.getByRole('button', { name: 'Add goal' }).click();
    await expect(dialog).toBeHidden();

    await expect(page.locator('.notice')).toContainText('Goal added.');
    const card = page.locator('.goal-card', { hasText: goalName });
    await expect(card).toBeVisible();
    await expect(card.locator('h2')).toHaveText(goalName);
    await expect(card.locator('.status-pill')).toContainText('Active');
    await expect(card.locator('.goal-meta')).toContainText('Target 31 Dec 2027');
    await expect(card.locator('.goal-meta')).toContainText(E2E_NAME);
    await expect(card.locator('.goal-amounts')).toContainText('₹50,000 of ₹1,00,000');
    await expect(card.locator('.goal-progress-pct')).toHaveText('50.0% funded');
    await expect(card.locator('.goal-metric').filter({ hasText: 'Remaining' })).toContainText(
      '₹50,000',
    );
    await expect(card.locator('.goal-metric').filter({ hasText: 'Time left' })).toContainText(
      /months left/,
    );
    await expect(card.locator('.goal-link-chip')).toContainText(assetName);
    await expect(card.locator('.goal-link-chip')).toContainText('100%');

    const summary = page.locator('.goal-summary');
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '₹1,00,000',
    );
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '1 active goal',
    );
    await expect(summary.locator('.stat-card', { hasText: 'Funded' })).toContainText('50.0% of target');
    await assertNoStatCardOverflow(page, 'desktop goals create');

    await createGoal(page, {
      name: secondGoalName,
      target_amount_paise: 20_000_000,
      status: 'active',
      links: [],
    });
    await page.goto('/goals');
    await expect(page.locator('.goal-card')).toHaveCount(2);
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '₹3,00,000',
    );
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '2 active goals',
    );
    await assertNoStatCardOverflow(page, 'desktop goals two cards');

    const layout = await page.evaluate(() => {
      const cards = [...document.querySelectorAll<HTMLElement>('.goal-card')].map((card) => {
        const box = card.getBoundingClientRect();
        const metrics = [...card.querySelectorAll<HTMLElement>('.goal-metric')].map((metric) => {
          const rect = metric.getBoundingClientRect();
          return { left: rect.left, width: rect.width };
        });
        return { left: box.left, top: box.top, width: box.width, metrics };
      });
      return cards;
    });
    expect(layout).toHaveLength(2);
    expect(Math.abs(layout[0].top - layout[1].top)).toBeLessThanOrEqual(1);
    expect(Math.abs(layout[0].width - layout[1].width)).toBeLessThanOrEqual(1);
    expect(layout[1].left).toBeGreaterThan(layout[0].left);
    for (let index = 0; index < 3; index += 1) {
      expect(Math.abs(layout[0].metrics[index].width - layout[1].metrics[index].width)).toBeLessThanOrEqual(1);
    }
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('goal form validates links inline and keeps values after a server error', async ({ page }) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Validation Asset ${suffix}`;
  const goalName = `E2E Validated Goal ${suffix}`;
  const goalNames = [goalName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);

    await page.goto('/goals');
    await page.locator('.pagehead').getByRole('button', { name: 'Add goal' }).click();
    const dialog = page.getByRole('dialog', { name: 'Add goal' });
    await expect(dialog).toBeVisible();
    await dialog.locator('#goal-name').fill(goalName);
    await dialog.locator('#goal-target').fill('100000');
    await dialog.getByRole('button', { name: 'Add link' }).click();
    await dialog.locator('#goal-link-pct-0').fill('101');
    await dialog.getByRole('button', { name: 'Add goal' }).click();

    await expect(dialog).toBeVisible();
    await expect(dialog.locator('.form-error-summary')).toContainText('2 highlighted fields');
    await expect(dialog.locator('#goal-link-target-0')).toBeFocused();
    await expect(dialog.locator('#goal-link-target-0')).toHaveAttribute(
      'aria-invalid',
      'true',
    );
    await expect(dialog.locator('#goal-link-target-0')).toHaveAttribute(
      'aria-describedby',
      'goal-link-target-0-error',
    );
    await expect(dialog.locator('#goal-link-target-0-error')).toHaveText(
      'Choose an asset or category.',
    );
    await expect(dialog.locator('#goal-link-pct-0')).toHaveAttribute('aria-invalid', 'true');
    await expect(dialog.locator('#goal-link-pct-0')).toHaveAttribute(
      'aria-describedby',
      'goal-link-pct-0-error',
    );
    await expect(dialog.locator('#goal-link-pct-0-error')).toHaveText(
      'Enter a whole number from 1 to 100.',
    );
    await expect(dialog.locator('#goal-name')).toHaveValue(goalName);
    await expect(dialog.locator('#goal-target')).toHaveValue('100000');
    await expect(dialog.locator('#goal-link-pct-0')).toHaveValue('101');

    await dialog.locator('#goal-link-target-0').selectOption(String(asset.id));
    await dialog.locator('#goal-link-pct-0').fill('100');
    await dialog.getByRole('button', { name: 'Add link' }).click();
    await expect(dialog.locator('.goal-link-row')).toHaveCount(2);
    await dialog.locator('#goal-link-target-1').selectOption(String(asset.id));
    await dialog.getByRole('button', { name: 'Add goal' }).click();
    await expect(dialog.locator('#goal-link-target-1')).toBeFocused();
    await expect(dialog.locator('#goal-link-target-1-error')).toHaveText(
      'Already linked in another row.',
    );

    await dialog.getByRole('button', { name: 'Remove funding link 2' }).click();
    await expect(dialog.locator('.goal-link-row')).toHaveCount(1);
    await expect(dialog.locator('#goal-link-target-1-error')).toHaveCount(0);

    let serverFailed = false;
    await page.route(/\/api\/v1\/goals$/, async (route) => {
      if (route.request().method() !== 'POST' || serverFailed) {
        await route.continue();
        return;
      }
      serverFailed = true;
      await route.fulfill({
        status: 422,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Goal could not be saved.' }),
      });
    });
    await dialog.getByRole('button', { name: 'Add goal' }).click();
    await expect(dialog.locator('.form-error')).toHaveText('Goal could not be saved.');
    await expect(dialog).toBeVisible();
    await expect(dialog.locator('#goal-name')).toHaveValue(goalName);
    await expect(dialog.locator('#goal-target')).toHaveValue('100000');
    await expect(dialog.getByRole('button', { name: 'Add goal' })).toBeEnabled();
    await expect(dialog.getByRole('button', { name: 'Close dialog' })).toBeEnabled();
    await page.unroute(/\/api\/v1\/goals$/);

    await dialog.getByRole('button', { name: 'Add goal' }).click();
    await expect(dialog).toBeHidden();
    await expect(page.locator('.notice')).toContainText('Goal added.');
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('edit and remove update summary, restore focus and return to Add goal when empty', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Edit Asset ${suffix}`;
  const goalAName = `E2E Goal A ${suffix}`;
  const goalBName = `E2E Goal B ${suffix}`;
  const goalNames = [goalAName, goalBName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);
    await createGoal(page, {
      name: goalAName,
      target_amount_paise: 20_000_000,
      status: 'active',
      links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 50 }],
    });
    await createGoal(page, {
      name: goalBName,
      target_amount_paise: 30_000_000,
      status: 'active',
      links: [],
    });

    await page.goto('/goals');
    const summary = page.locator('.goal-summary');
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '₹5,00,000',
    );
    const cardA = page.locator('.goal-card', { hasText: goalAName });
    await expect(cardA.locator('.goal-progress-pct')).toHaveText('12.5% funded');

    await page.getByRole('button', { name: `Edit ${goalAName}` }).click();
    const editDialog = page.getByRole('dialog', { name: 'Edit goal' });
    await expect(editDialog).toBeVisible();
    await expect(editDialog.locator('#goal-target')).toHaveValue('200000');
    await expect(editDialog.locator('#goal-link-pct-0')).toHaveValue('50');
    await editDialog.locator('#goal-target').fill('100000');
    await editDialog.locator('#goal-link-pct-0').fill('100');
    await editDialog.getByRole('button', { name: 'Save changes' }).click();
    await expect(editDialog).toBeHidden();

    await expect(page.locator('.notice')).toContainText('Goal updated.');
    await expect(cardA.locator('.goal-amounts')).toContainText('₹50,000 of ₹1,00,000');
    await expect(cardA.locator('.goal-progress-pct')).toHaveText('50.0% funded');
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '₹4,00,000',
    );

    const removeA = page.getByRole('button', { name: `Remove ${goalAName}` });
    await removeA.click();
    const confirmHeading = page.getByRole('heading', { name: 'Remove this goal?' });
    await expect(confirmHeading).toBeFocused();
    await expect(page.locator('.confirm-panel')).toContainText('This cannot be undone.');
    await page.keyboard.press('Escape');
    await expect(confirmHeading).toHaveCount(0);
    await expect(removeA).toBeFocused();

    await removeA.click();
    await expect(confirmHeading).toBeFocused();
    await page
      .locator('.confirm-panel')
      .getByRole('button', { name: 'Remove goal', exact: true })
      .click();
    await expect(page.locator('.notice')).toContainText('Goal removed.');
    await expect(cardA).toHaveCount(0);
    await expect(page.getByRole('button', { name: `Edit ${goalBName}` })).toBeFocused();

    await page.getByRole('button', { name: `Remove ${goalBName}` }).click();
    await expect(confirmHeading).toBeFocused();
    await page
      .locator('.confirm-panel')
      .getByRole('button', { name: 'Remove goal', exact: true })
      .click();
    await expect(page.locator('.goal-card')).toHaveCount(0);
    await expect(page.locator('.empty-card')).toContainText('No active goals yet');
    await expect(
      page.locator('.pagehead').getByRole('button', { name: 'Add goal' }),
    ).toBeFocused();
    await expect(summary.locator('.stat-card', { hasText: 'Target corpus' })).toContainText(
      '₹0',
    );
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('status filters, empty states, loading, retries and summary failures stay distinct', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const goalName = `E2E Filter Goal ${suffix}`;
  const goalNames = [goalName];
  const gates: { releaseList: (() => void) | null; releaseAchieved: (() => void) | null } = {
    releaseList: null,
    releaseAchieved: null,
  };

  try {
    await createGoal(page, {
      name: goalName,
      target_amount_paise: 10_000_000,
      status: 'active',
      links: [],
    });
    await page.goto('/goals');
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();

    await statusGroup(page).getByRole('button', { name: 'Achieved' }).click();
    const emptyCard = page.locator('.card.empty-card');
    await expect(emptyCard).toBeVisible();
    await expect(emptyCard).toContainText('No achieved goals');
    await expect(emptyCard.getByRole('button', { name: 'Add goal' })).toHaveCount(0);
    await emptyCard.getByRole('button', { name: 'Show active goals' }).click();
    await expect(statusGroup(page).getByRole('button', { name: 'Active' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();

    await cleanupGoals(page, goalNames);
    await page.goto('/goals');
    await expect(page.locator('.card.empty-card')).toContainText('No active goals yet');
    await expect(
      page.locator('.card.empty-card').getByRole('button', { name: 'Add goal' }),
    ).toBeVisible();

    const listGate = new Promise<void>((resolve) => {
      gates.releaseList = resolve;
    });
    await page.route(/\/api\/v1\/goals\?/, async (route) => {
      await listGate;
      await route.continue();
    });
    await page.goto('/goals', { waitUntil: 'domcontentloaded' });
    await expect(page.getByText('Loading goals…')).toBeVisible();
    await expect(page.locator('.stat-card')).toHaveCount(0);
    gates.releaseList?.();
    gates.releaseList = null;
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(page.locator('.card.empty-card')).toContainText('No active goals yet');
    await page.unroute(/\/api\/v1\/goals\?/);

    let listFailed = false;
    await page.route(/\/api\/v1\/goals\?/, async (route) => {
      if (listFailed) {
        await route.continue();
        return;
      }
      listFailed = true;
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Could not load goals.' }),
      });
    });
    await page.goto('/goals');
    await expect(page.getByText('Could not load goals.')).toBeVisible();
    await expect(page.locator('.stat-card')).toHaveCount(0);
    await page.getByRole('button', { name: 'Try again' }).click();
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(page.locator('.card.empty-card')).toContainText('No active goals yet');
    await page.unroute(/\/api\/v1\/goals\?/);

    await createGoal(page, {
      name: goalName,
      target_amount_paise: 10_000_000,
      status: 'active',
      links: [],
    });
    let summaryFailed = false;
    await page.route('**/api/v1/goals/summary**', async (route) => {
      if (summaryFailed) {
        await route.continue();
        return;
      }
      summaryFailed = true;
      await route.fulfill({
        status: 400,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Summary unavailable.' }),
      });
    });
    await page.goto('/goals');
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();
    const summary = page.locator('.goal-summary');
    await expect(summary.locator('.stat-card-value').first()).toHaveText('…');
    await expect(summary.locator('.stat-card-hint').first()).toHaveText('Not available');
    await page.unroute('**/api/v1/goals/summary**');

    const achievedGate = new Promise<void>((resolve) => {
      gates.releaseAchieved = resolve;
    });
    await page.route(/\/api\/v1\/goals\?status=achieved/, async (route) => {
      await achievedGate;
      await route.continue();
    });
    await statusGroup(page).getByRole('button', { name: 'Achieved' }).click();
    await expect(page.getByText('Loading goals…')).toBeVisible();
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(statusGroup(page)).toBeVisible();
    gates.releaseAchieved?.();
    gates.releaseAchieved = null;
    await expect(page.locator('.card.empty-card')).toContainText('No achieved goals');
    await page.unroute(/\/api\/v1\/goals\?status=achieved/);
  } finally {
    gates.releaseList?.();
    gates.releaseAchieved?.();
    await page.unrouteAll({ behavior: 'ignoreErrors' }).catch(() => undefined);
    await cleanupGoals(page, goalNames);
  }
});

test('overlap warning explains category links across active goals', async ({ page }) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Overlap Asset ${suffix}`;
  const goalNamesToCreate = [`E2E Overlap A ${suffix}`, `E2E Overlap B ${suffix}`];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 10_000_000);
    assetIds.push(asset.id);
    for (const name of goalNamesToCreate) {
      await createGoal(page, {
        name,
        target_amount_paise: 10_000_000,
        status: 'active',
        links: [{ link_type: 'category', category: 'cash', allocation_pct: 60 }],
      });
    }

    await page.goto('/goals');
    const warning = page.locator('.goal-overlap-notice');
    await expect(warning).toBeVisible();
    await expect(warning).toContainText(
      'Some assets are linked to active goals above their total allocation. Review the linked goals to avoid double counting.',
    );
    await statusGroup(page).getByRole('button', { name: 'Achieved' }).click();
    await expect(warning).toBeVisible();
    await expect(page.locator('.card.empty-card')).toContainText('No achieved goals');
  } finally {
    await cleanupGoals(page, goalNamesToCreate);
    await archiveAssets(page, assetIds);
  }
});

test('mobile 390px layout keeps cards, long text and edit link rows aligned', async ({ page }) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Very Long Cash Reserve Account Name ${suffix}`;
  const goalName = `E2E Very Long Emergency Fund Goal Name ${suffix}`;
  const goalNames = [goalName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);
    await createGoal(page, {
      name: goalName,
      target_amount_paise: 10_000_000,
      target_date: '2028-12-31',
      status: 'active',
      links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 100 }],
    });

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/goals');
    await expect(page.getByRole('heading', { name: 'Goals', exact: true })).toBeVisible();
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();
    await assertNoHorizontalOverflow(page, 'mobile goals');
    await assertNoStatCardOverflow(page, 'mobile goals 390px');

    const grid = await page.evaluate(() => {
      const columns = (selector: string) => {
        const element = document.querySelector<HTMLElement>(selector);
        if (!element) return [];
        return getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).filter(Boolean);
      };
      const lastMetric = document.querySelector<HTMLElement>('.goal-metrics .goal-metric:last-child');
      const lastStyle = lastMetric ? getComputedStyle(lastMetric) : null;
      const cardName = document.querySelector<HTMLElement>('.goal-card-name');
      const card = document.querySelector<HTMLElement>('.goal-card');
      const title = document.querySelector<HTMLElement>('.goal-card-title');
      const actions = document.querySelector<HTMLElement>('.goal-card-actions');
      const chip = document.querySelector<HTMLElement>('.goal-link-chip');
      const actionButtons = [...document.querySelectorAll<HTMLElement>('.goal-card-actions .goal-icon-btn')].map(
        (button) => {
          const box = button.getBoundingClientRect();
          return { width: box.width, height: box.height };
        },
      );
      const rect = (element: HTMLElement | null) => {
        if (!element) return null;
        const box = element.getBoundingClientRect();
        return { left: box.left, right: box.right, top: box.top, bottom: box.bottom, width: box.width, height: box.height };
      };
      const titleRect = rect(title);
      const actionsRect = rect(actions);
      const overlap =
        Boolean(titleRect && actionsRect) &&
        !(
          titleRect!.right <= actionsRect!.left ||
          actionsRect!.right <= titleRect!.left ||
          titleRect!.bottom <= actionsRect!.top ||
          actionsRect!.bottom <= titleRect!.top
        );
      const nameLineHeight = cardName ? parseFloat(getComputedStyle(cardName).lineHeight) : 0;
      const nameRect = rect(cardName);
      const cardRect = rect(card);
      const chipRect = rect(chip);
      const pageElements = [...document.querySelectorAll<HTMLElement>('.goals-page *')].filter(
        (element) => element.getClientRects().length > 0,
      );
      return {
        summaryColumns: columns('.goal-summary'),
        metricColumns: columns('.goal-metrics'),
        lastMetricStart: lastStyle?.gridColumnStart ?? '',
        lastMetricEnd: lastStyle?.gridColumnEnd ?? '',
        actionButtons,
        overlap,
        nameWraps: Boolean(nameRect && nameLineHeight && nameRect.height > nameLineHeight * 1.5),
        nameClipped: Boolean(cardName && cardName.scrollWidth > cardName.clientWidth + 1),
        nameInsideCard: Boolean(cardRect && nameRect && nameRect.right <= cardRect.right + 1),
        chipInsideCard: Boolean(cardRect && chipRect && chipRect.right <= cardRect.right + 1),
        chipClipped: Boolean(chip && chip.scrollWidth > chip.clientWidth + 1),
        offscreen: pageElements
          .filter((element) => {
            const box = element.getBoundingClientRect();
            return box.right > window.innerWidth + 1 || box.left < -1;
          })
          .map((element) => `${element.tagName}.${element.className}`)
          .slice(0, 5),
      };
    });

    expect(grid.summaryColumns).toHaveLength(2);
    expect(grid.metricColumns).toHaveLength(2);
    expect(grid.lastMetricStart).toBe('1');
    expect(grid.lastMetricEnd).toBe('-1');
    expect(grid.actionButtons).toHaveLength(2);
    for (const button of grid.actionButtons) {
      expect(button.width).toBeGreaterThanOrEqual(40);
      expect(button.height).toBeGreaterThanOrEqual(40);
    }
    expect(grid.overlap).toBe(false);
    expect(grid.nameWraps).toBe(true);
    expect(grid.nameClipped).toBe(false);
    expect(grid.nameInsideCard).toBe(true);
    expect(grid.chipInsideCard).toBe(true);
    expect(grid.chipClipped).toBe(false);
    expect(grid.offscreen).toEqual([]);

    const headerAdd = page.locator('.pagehead').getByRole('button', { name: 'Add goal' });
    await expect(headerAdd).toBeVisible();
    const headerBox = await headerAdd.boundingBox();
    expect(headerBox?.height ?? 0).toBeGreaterThanOrEqual(40);

    await page.getByRole('button', { name: `Edit ${goalName}` }).click();
    const dialog = page.getByRole('dialog', { name: 'Edit goal' });
    await expect(dialog).toBeVisible();
    const dialogBox = await dialog.boundingBox();
    expect(dialogBox).not.toBeNull();
    expect(dialogBox!.width).toBeGreaterThanOrEqual(389);
    expect(dialogBox!.height).toBeGreaterThanOrEqual(843);

    const linksSection = dialog.locator('.goal-links-section');
    await linksSection.scrollIntoViewIfNeeded();
    await expect(linksSection).toBeVisible();

    const linkRowMetrics = await dialog.locator('.goal-link-row').first().evaluate((row) => {
      const fields = [...row.querySelectorAll<HTMLElement>('.field')];
      const remove = row.querySelector<HTMLElement>('.goal-link-remove');
      const pctInput = row.querySelector<HTMLElement>('#goal-link-pct-0');
      const rowBox = row.getBoundingClientRect();
      const box = (element: Element | null) => {
        if (!element) return null;
        const rect = element.getBoundingClientRect();
        return { left: rect.left, right: rect.right, top: rect.top, bottom: rect.bottom, width: rect.width, height: rect.height };
      };
      return {
        fieldBoxes: fields.map((field) => box(field)!),
        removeBox: box(remove),
        pctInputBox: box(pctInput),
        rowBox: { left: rowBox.left, right: rowBox.right, width: rowBox.width },
        scrollWidth: row.scrollWidth,
        clientWidth: row.clientWidth,
        addLink: box(row.closest('.goal-links-section')?.querySelector('.goal-add-link') ?? null),
      };
    });

    expect(linkRowMetrics.fieldBoxes).toHaveLength(3);
    expect(linkRowMetrics.fieldBoxes[0].top).toBeLessThan(linkRowMetrics.fieldBoxes[1].top);
    expect(linkRowMetrics.fieldBoxes[1].top).toBeLessThan(linkRowMetrics.fieldBoxes[2].top);
    expect(linkRowMetrics.fieldBoxes[0].width).toBeCloseTo(linkRowMetrics.fieldBoxes[1].width, 0);
    expect(linkRowMetrics.scrollWidth).toBeLessThanOrEqual(linkRowMetrics.clientWidth + 1);
    expect(linkRowMetrics.removeBox).not.toBeNull();
    expect(linkRowMetrics.pctInputBox).not.toBeNull();
    expect(linkRowMetrics.removeBox!.width).toBeGreaterThanOrEqual(40);
    expect(linkRowMetrics.removeBox!.height).toBeGreaterThanOrEqual(40);
    expect(
      Math.abs(linkRowMetrics.removeBox!.top - linkRowMetrics.pctInputBox!.top),
    ).toBeLessThanOrEqual(2);
    expect(linkRowMetrics.removeBox!.left).toBeGreaterThanOrEqual(
      linkRowMetrics.pctInputBox!.right - 1,
    );
    for (const fieldBox of linkRowMetrics.fieldBoxes) {
      expect(fieldBox.left).toBeGreaterThanOrEqual(linkRowMetrics.rowBox.left);
      expect(fieldBox.right).toBeLessThanOrEqual(linkRowMetrics.rowBox.right + 1);
    }
    expect(linkRowMetrics.addLink).not.toBeNull();
    expect(linkRowMetrics.addLink!.height).toBeGreaterThanOrEqual(40);

    const inputHeights = await dialog
      .locator(
        '#goal-link-type-0, #goal-link-target-0, #goal-link-pct-0',
      )
      .evaluateAll((elements) =>
        elements.map((element) => element.getBoundingClientRect().height),
      );
    expect(inputHeights).toHaveLength(3);
    for (const height of inputHeights) expect(height).toBeGreaterThanOrEqual(40);

    const footer = dialog.locator('.sheet-side-footer');
    await expect(footer).toBeVisible();
    const footerButtons = footer.locator('button');
    await expect(footerButtons).toHaveCount(2);
    for (const button of await footerButtons.all()) {
      const box = await button.boundingBox();
      expect(box).not.toBeNull();
      expect(box!.y + box!.height).toBeLessThanOrEqual(845);
      expect(box!.height).toBeGreaterThanOrEqual(44);
    }
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('tablet 768px uses 2x2 summary, 3-column metrics and 4-column link rows', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Tablet Asset ${suffix}`;
  const goalName = `E2E Tablet Goal ${suffix}`;
  const goalNames = [goalName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);
    await createGoal(page, {
      name: goalName,
      target_amount_paise: 10_000_000,
      status: 'active',
      links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 100 }],
    });

    await page.setViewportSize({ width: 768, height: 1000 });
    await page.goto('/goals');
    await expect(page.locator('.goal-summary .stat-card')).toHaveCount(4);
    await expect(page.locator('.goal-card', { hasText: goalName })).toBeVisible();
    await assertNoHorizontalOverflow(page, 'tablet goals');
    await assertNoStatCardOverflow(page, 'tablet goals 768px');

    const layout = await page.evaluate(() => {
      const columns = (selector: string) => {
        const element = document.querySelector<HTMLElement>(selector);
        return element
          ? getComputedStyle(element).gridTemplateColumns.trim().split(/\s+/).filter(Boolean)
          : [];
      };
      return {
        summaryColumns: columns('.goal-summary'),
        metricColumns: columns('.goal-metrics'),
      };
    });
    expect(layout.summaryColumns).toHaveLength(2);
    expect(layout.metricColumns).toHaveLength(3);

    await page.getByRole('button', { name: `Edit ${goalName}` }).click();
    const dialog = page.getByRole('dialog', { name: 'Edit goal' });
    await expect(dialog).toBeVisible();
    const formMetrics = await page.evaluate(() => {
      const formGrid = document.querySelector<HTMLElement>('.goal-form .form-grid');
      const name = document.querySelector<HTMLElement>('#goal-name')?.getBoundingClientRect();
      const target = document.querySelector<HTMLElement>('#goal-target')?.getBoundingClientRect();
      const row = document.querySelector<HTMLElement>('.goal-link-row');
      const pctInput = document.querySelector<HTMLElement>('#goal-link-pct-0')?.getBoundingClientRect();
      const remove = document
        .querySelector<HTMLElement>('.goal-link-remove')
        ?.getBoundingClientRect();
      return {
        formColumns: formGrid
          ? getComputedStyle(formGrid).gridTemplateColumns.trim().split(/\s+/).filter(Boolean)
          : [],
        nameBottom: name?.bottom ?? 0,
        targetTop: target?.top ?? 0,
        rowColumns: row
          ? getComputedStyle(row).gridTemplateColumns.trim().split(/\s+/).filter(Boolean)
          : [],
        pctTop: pctInput?.top ?? 0,
        removeTop: remove?.top ?? 0,
      };
    });
    expect(formMetrics.formColumns).toHaveLength(1);
    expect(formMetrics.targetTop).toBeGreaterThanOrEqual(formMetrics.nameBottom);
    expect(formMetrics.rowColumns).toHaveLength(4);
    expect(Math.abs(formMetrics.removeTop - formMetrics.pctTop)).toBeLessThanOrEqual(2);
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('keyboard order, progress semantics and ?new=1 focus restore work on Goals', async ({
  page,
}) => {
  const suffix = uniqueSuffix();
  const assetName = `E2E Keyboard Asset ${suffix}`;
  const goalAName = `E2E Keyboard A ${suffix}`;
  const goalBName = `E2E Keyboard B ${suffix}`;
  const goalNames = [goalAName, goalBName];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 5_000_000);
    assetIds.push(asset.id);
    for (const name of [goalAName, goalBName]) {
      await createGoal(page, {
        name,
        target_amount_paise: 10_000_000,
        target_date: '2028-12-31',
        status: 'active',
        links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 50 }],
      });
    }

    await page.goto('/goals');
    const progress = page.getByRole('progressbar', { name: `${goalAName} funding progress` });
    await expect(progress).toHaveAttribute('aria-valuemin', '0');
    await expect(progress).toHaveAttribute('aria-valuemax', '100');
    await expect(progress).toHaveAttribute('aria-valuenow', '25');
    await expect(progress).toHaveAttribute('aria-valuetext', '25.0% funded');

    const editA = page.getByRole('button', { name: `Edit ${goalAName}` });
    const removeA = page.getByRole('button', { name: `Remove ${goalAName}` });
    const editB = page.getByRole('button', { name: `Edit ${goalBName}` });
    const removeB = page.getByRole('button', { name: `Remove ${goalBName}` });
    await editA.focus();
    await expect(editA).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(removeA).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(editB).toBeFocused();
    await page.keyboard.press('Tab');
    await expect(removeB).toBeFocused();

    const headerAdd = page.locator('.pagehead').getByRole('button', { name: 'Add goal' });
    await headerAdd.focus();
    await page.keyboard.press('Enter');
    const dialog = page.getByRole('dialog', { name: 'Add goal' });
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('heading', { name: 'Add goal', exact: true })).toBeFocused();
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(headerAdd).toBeFocused();

    await page.goto('/goals?new=1');
    const directDialog = page.getByRole('dialog', { name: 'Add goal' });
    await expect(directDialog).toBeVisible();
    await expect(
      directDialog.getByRole('heading', { name: 'Add goal', exact: true }),
    ).toBeFocused();
    await expect(page).not.toHaveURL(/new=1/);
    await page.keyboard.press('Escape');
    await expect(directDialog).toBeHidden();
    await expect(headerAdd).toBeFocused();
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('per-member goals summary renders, filters on click and stays overflow-free', async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  const suffix = uniqueSuffix();
  const assetName = `E2E Member Summary Asset ${suffix}`;
  const memberGoal = `E2E Member Goal ${suffix}`;
  const sharedGoal = `E2E Shared Goal ${suffix}`;
  const goalNames = [memberGoal, sharedGoal];
  const assetIds: number[] = [];

  try {
    const asset = await createCashAsset(page, assetName, 10_000_000);
    assetIds.push(asset.id);
    await createGoal(page, {
      name: memberGoal,
      target_amount_paise: 10_000_000,
      owner: E2E_NAME,
      status: 'active',
      links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 50 }],
    });
    await createGoal(page, {
      name: sharedGoal,
      target_amount_paise: 20_000_000,
      owner: null,
      status: 'active',
      links: [{ link_type: 'asset', asset_id: asset.id, allocation_pct: 50 }],
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/goals');
    const summaryCard = page.locator('.goal-member-card');
    await expect(summaryCard).toBeVisible();
    await expect(summaryCard.getByRole('heading', { name: 'By member' })).toBeVisible();
    await expect(summaryCard).toContainText(E2E_NAME);
    await expect(summaryCard).toContainText('Shared');
    await assertNoHorizontalOverflow(page, 'desktop goals member summary');

    // Mobile viewport check and touch target height >= 40px
    await page.setViewportSize({ width: 390, height: 844 });
    await expect(summaryCard).toBeVisible();
    await assertNoHorizontalOverflow(page, 'mobile goals member summary');
    const memberBtn = summaryCard.getByRole('button', { name: new RegExp(E2E_NAME) });
    const btnBox = await memberBtn.boundingBox();
    expect(btnBox?.height ?? 0).toBeGreaterThanOrEqual(40);

    // Clicking a member filters Goals and hides the household-only breakdown card
    await memberBtn.click();
    await expect(summaryCard).toBeHidden();
    await expect(page.getByRole('heading', { name: memberGoal })).toBeVisible();
    await expect(page.getByRole('heading', { name: sharedGoal })).toBeHidden();

    // Reset owner filter back to Household so subsequent tests start cleanly
    await page.evaluate(() => {
      for (const key of Object.keys(window.localStorage)) {
        if (key.startsWith('wt.ownerFilter.')) window.localStorage.removeItem(key);
      }
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    expect(consoleErrors).toEqual([]);
  } finally {
    await cleanupGoals(page, goalNames);
    await archiveAssets(page, assetIds);
  }
});

test('history member share shows fallback when empty and stacked bar when scoped data exists', async ({
  page,
}) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  const baseSnapshots = [
    {
      id: 9001,
      month: '2026-08',
      source: 'manual',
      assets_paise: 100_000_000,
      liabilities_paise: 0,
      net_worth_paise: 100_000_000,
      invested_paise: 80_000_000,
      note: null,
      locked: false,
    },
    {
      id: 9002,
      month: '2026-09',
      source: 'manual',
      assets_paise: 120_000_000,
      liabilities_paise: 20_000_000,
      net_worth_paise: 100_000_000,
      invested_paise: 85_000_000,
      note: null,
      locked: false,
    },
  ];
  const mockOwners = [
    { id: 1, name: 'Aravind', active: true },
    { id: 2, name: 'Priya', active: true },
  ];

  // 1) Empty owner-breakdown state
  await page.route('**/api/v1/owners', async (route) => {
    await route.fulfill({ json: mockOwners });
  });
  await page.route('**/api/v1/history*', async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.has('owner')) {
      await route.fulfill({ json: [] });
    } else {
      await route.fulfill({ json: baseSnapshots });
    }
  });

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/history');
  const shareCard = page.locator('.member-share-card');
  await expect(shareCard).toBeVisible();
  await expect(shareCard).toContainText('Member share appears after the next monthly snapshot.');
  await assertNoHorizontalOverflow(page, 'desktop history member share empty');

  // 2) Populated owner-breakdown state
  await page.unroute('**/api/v1/history*');
  await page.route('**/api/v1/history*', async (route) => {
    const url = new URL(route.request().url());
    const owner = url.searchParams.get('owner');
    if (owner === 'Aravind') {
      await route.fulfill({
        json: [{ ...baseSnapshots[1], net_worth_paise: 70_000_000 }],
      });
    } else if (owner === 'Priya') {
      await route.fulfill({
        json: [{ ...baseSnapshots[1], net_worth_paise: 30_000_000 }],
      });
    } else {
      await route.fulfill({ json: baseSnapshots });
    }
  });

  await page.reload();
  await expect(shareCard).toBeVisible();
  await expect(shareCard.locator('.member-share-bar')).toBeVisible();
  await expect(shareCard).toContainText('Aravind');
  await expect(shareCard).toContainText('70.0%');
  await expect(shareCard).toContainText('Priya');
  await expect(shareCard).toContainText('30.0%');
  await assertNoHorizontalOverflow(page, 'desktop history member share populated');

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(shareCard).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile history member share populated');

  await page.unroute('**/api/v1/history*');
  await page.unroute('**/api/v1/owners');
  await page.setViewportSize({ width: 1440, height: 900 });
  expect(consoleErrors).toEqual([]);
});

test('emergency fund runway card displays coverage months and status pill', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(new Date());
  const monthKey = today.slice(0, 7);
  await page.route('**/api/v1/assets?status=active', (route) =>
    route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify([
        {
          id: 9991,
          category: 'bank',
          name: 'Savings Reserve',
          status: 'active',
          invested_paise: 30_000_000,
          current_value_paise: 30_000_000,
          current_value_available: true,
          owner_allocations: {},
          details: {},
          acquired_on: null,
        },
      ]),
    }),
  );
  await page.route('**/api/v1/expenses/summary**', (route) => {
    const url = new URL(route.request().url());
    const isTarget = url.searchParams.get('month') === monthKey;
    return route.fulfill({
      contentType: 'application/json',
      body: JSON.stringify({
        month: url.searchParams.get('month'),
        income_paise: 0,
        spent_paise: isTarget ? 5_000_000 : 0,
        needs_paise: isTarget ? 5_000_000 : 0,
        wants_paise: 0,
        uncategorized_paise: 0,
        cash_in_hand_paise: 0,
        cash_in_hand_pct: null,
        invested_paise: 0,
        invested_pct: null,
        loan_repayment_paise: 0,
        loan_repayment_pct: null,
        insurance_paise: 0,
        insurance_pct: null,
        excluded_investment_paise: 0,
        excluded_loan_paise: 0,
        excluded_other_paise: 0,
        expense_count: isTarget ? 1 : 0,
        by_category: [],
        top_categories: [],
      }),
    });
  });
  await page.goto('/goals');
  const runwayCard = page.locator('.goal-runway-card');
  await expect(runwayCard).toBeVisible();
  await expect(runwayCard.getByRole('heading', { name: 'Emergency fund runway' })).toBeVisible();
  await expect(runwayCard).toContainText('6.0 months');
  await expect(runwayCard.locator('.status-pill')).toHaveText('Strong');
  await assertNoHorizontalOverflow(page, 'desktop goals runway');

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(runwayCard).toBeVisible();
  await assertNoHorizontalOverflow(page, 'mobile goals runway');
});
