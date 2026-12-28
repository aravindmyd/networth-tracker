import {
  AUTH_STATE_PATH,
  E2E_NAME,
  assertNoHorizontalOverflow,
  expect,
  expectNoPageDiagnostics,
  openFreshPage,
  test,
  uniqueSuffix,
} from './support';

test('owner invites a member, member gets separate login, owner deactivates them', async ({
  page,
  browser,
}) => {
  const suffix = uniqueSuffix();
  const inviteeEmail = `member-${suffix}@example.com`;
  const memberName = `Priya ${suffix}`;
  const memberPassword = 'LedgerVault#2026';
  const revokeEmail = `revoke-${suffix}@example.com`;

  await page.goto('/settings#members');
  const members = page.locator('#members');
  await expect(members.getByRole('heading', { name: 'Members & access' })).toBeVisible();
  await expect(members).toContainText('Household users');

  await page.locator('#member-invite-email').fill(inviteeEmail);
  await page.locator('#member-invite-role').selectOption('member');
  await members.getByRole('button', { name: 'Create invite' }).click();
  await expect(members.locator('.notice')).toContainText(`Invite created for ${inviteeEmail}`);
  await expect(members).toContainText(`One-time invite link for ${inviteeEmail}`);
  const inviteLink = await members
    .getByRole('textbox', { name: `One-time invite link for ${inviteeEmail}` })
    .inputValue();
  expect(inviteLink).toContain('/accept-invite#token=');
  expect(inviteLink).not.toContain('?token=');
  await expect(members.locator('.invites-list')).toContainText(inviteeEmail);

  const fresh = await openFreshPage(browser);
  try {
    await fresh.page.goto(inviteLink.replace(/^https?:\/\/[^/]+/, ''));
    await expect(fresh.page.getByRole('heading', { name: 'Accept invitation' })).toBeVisible();
    await fresh.page.locator('#accept-name').fill(memberName);
    await fresh.page.locator('#accept-password').fill(memberPassword);
    await fresh.page.locator('#accept-confirm-password').fill('Mismatch#2026');
    await fresh.page.getByRole('button', { name: 'Create account' }).click();
    await expect(fresh.page.getByRole('alert')).toHaveText(
      'The password and confirmation do not match.',
    );
    await fresh.page.locator('#accept-password').fill(memberPassword);
    await fresh.page.locator('#accept-confirm-password').fill(memberPassword);
    await fresh.page.getByRole('button', { name: 'Create account' }).click();
    await expect(fresh.page).toHaveURL(/\/$/);
    await expect(fresh.page.getByRole('heading', { name: 'Dashboard' })).toBeVisible();
    await expect(fresh.page.locator('.sidebar-name')).toHaveText(memberName);

    // Member can use the shared ledger but sees no admin controls in Settings.
    await fresh.page.goto('/assets');
    await expect(fresh.page.getByRole('heading', { name: 'Assets' })).toBeVisible();
    await fresh.page.goto('/settings#members');
    const memberSettings = fresh.page.locator('#members');
    await expect(memberSettings).toContainText('Only household admins can invite users');
    await expect(memberSettings.getByRole('button', { name: 'Create invite' })).toHaveCount(0);

    await fresh.page.goto('/settings#owners');
    await expect(
      fresh.page.locator('#owners').getByRole('button', { name: 'Add family member' }),
    ).toHaveCount(0);

    await fresh.page.goto('/settings#import-export');
    await expect(fresh.page.locator('#import-export')).toContainText(
      'Only household admins can export backups or import data.',
    );

    await fresh.page.goto('/settings#agent');
    await expect(fresh.page.locator('#agent')).toContainText(
      'REST agent tokens can be created and managed by household admins only.',
    );
    expectNoPageDiagnostics(fresh.diagnostics, 'member accept flow');

    // Owner reloads Settings to pick up the accepted member, then deactivates them; the
    // member's existing session is invalidated.
    await page.goto('/settings#members');
    await page.reload();
    const ownerMembers = page.locator('#members');
    await expect(ownerMembers.locator('.members-list')).toContainText(inviteeEmail);
    const deactivateButton = ownerMembers.getByRole('button', {
      name: `Deactivate ${inviteeEmail}`,
    });
    await deactivateButton.click();
    const deactivateHeading = ownerMembers.getByRole('heading', {
      name: `Deactivate ${inviteeEmail}?`,
    });
    await expect(deactivateHeading).toBeFocused();
    await expect(ownerMembers.locator('.confirm-panel')).toContainText(
      `Deactivate ${inviteeEmail}?`,
    );
    await page.keyboard.press('Escape');
    await expect(deactivateHeading).toHaveCount(0);
    await expect(deactivateButton).toBeFocused();
    await deactivateButton.click();
    await expect(deactivateHeading).toBeFocused();
    await ownerMembers
      .locator('.confirm-panel')
      .getByRole('button', { name: 'Deactivate' })
      .click();
    await expect(ownerMembers.locator('.notice')).toContainText(
      `${inviteeEmail} deactivated and signed out.`,
    );
    await expect(ownerMembers.locator('.members-list')).toContainText(inviteeEmail);
    await expect(ownerMembers.locator('.members-list')).toContainText('Inactive');

    await fresh.page.goto('/assets');
    await expect(fresh.page).toHaveURL(/\/login$/);
    await expect(fresh.page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  } finally {
    await fresh.close();
  }

  // Creating and revoking a pending invite works from Settings.
  await page.locator('#member-invite-email').fill(revokeEmail);
  await members.getByRole('button', { name: 'Create invite' }).click();
  await expect(members.locator('.notice')).toContainText(`Invite created for ${revokeEmail}`);
  await expect(members.locator('.invites-list')).toContainText(revokeEmail);
  const revokeInviteButton = members.getByRole('button', {
    name: `Revoke invite for ${revokeEmail}`,
  });
  await revokeInviteButton.click();
  const revokeInviteHeading = members.getByRole('heading', {
    name: `Revoke invite for ${revokeEmail}?`,
  });
  await expect(revokeInviteHeading).toBeFocused();
  await expect(members.locator('.confirm-panel')).toContainText(
    `Revoke invite for ${revokeEmail}?`,
  );
  await page.keyboard.press('Escape');
  await expect(revokeInviteHeading).toHaveCount(0);
  await expect(revokeInviteButton).toBeFocused();
  await revokeInviteButton.click();
  await expect(revokeInviteHeading).toBeFocused();
  await members
    .locator('.confirm-panel')
    .getByRole('button', { name: 'Revoke invite' })
    .click();
  await expect(members.locator('.notice')).toContainText(`Invite for ${revokeEmail} revoked.`);
  await expect(members.getByText('No pending invites.')).toBeVisible();
  await expect(members).not.toContainText(`One-time invite link for ${revokeEmail}`);
});

test('members section fits a 390px mobile viewport without overflow', async ({ browser }) => {
  const fresh = await openFreshPage(browser, {
    viewport: { width: 390, height: 844 },
    storageState: AUTH_STATE_PATH,
  });
  try {
    await fresh.page.goto('/settings#members');
    const members = fresh.page.locator('#members');
    await expect(members.getByRole('heading', { name: 'Members & access' })).toBeVisible();
    await expect(fresh.page.locator('#member-invite-email')).toBeVisible();
    await expect(members.getByRole('button', { name: 'Create invite' })).toBeVisible();
    await assertNoHorizontalOverflow(fresh.page, 'members settings 390px');
    await expect(fresh.page.locator('.sidebar-name')).toContainText(E2E_NAME);
    expectNoPageDiagnostics(fresh.diagnostics, 'members 390px');
  } finally {
    await fresh.close();
  }
});
