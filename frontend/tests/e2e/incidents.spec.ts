import { expect, test } from '@playwright/test';
import { analyst, detail, employee, first, identity, second } from '../support/incidents';
import { auditIncidents } from '../support/accessibility';

test.beforeEach(async ({ page }) => {
  await identity(page);
  await page.route('**/ai/incidents/*/assessment', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Synthetic assessment outage' } }),
  );
});

test('lands on personal incidents, preserves nulls and offers account navigation', async ({
  page,
}) => {
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({ json: { incidents: [first], next_cursor: null } }),
  );
  await page.goto('/');
  await expect(page).toHaveURL('/incidents');
  await expect(page.getByRole('heading', { name: 'My incidents' })).toBeVisible();
  await expect(page.getByText(first.title)).toBeVisible();
  await expect(page.getByText('Not assessed', { exact: true })).toBeVisible();
  await expect(page.getByRole('columnheader', { name: 'Severity' })).toHaveCount(0);
  await expect(page.getByText('1 incident loaded · Newest first')).toBeVisible();
  await page.getByRole('link', { name: 'Account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'You’re signed in.' })).toBeVisible();
});

test('loads notifications directly and persists read/unread actions across reloads', async ({
  page,
}) => {
  const id = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc';
  let read = false;
  await page.route('**/api/notifications', (route) =>
    route.fulfill({
      json: {
        notifications: [
          {
            id,
            incident_id: first.id,
            event_type: 'incident_claimed',
            message: 'Synthetic notification.',
            created_at: first.created_at,
            read_at: read ? first.created_at : null,
          },
        ],
      },
    }),
  );
  await page.route(`**/api/notifications/${id}/*`, (route) => {
    expect(route.request().method()).toBe('POST');
    read = new URL(route.request().url()).pathname.endsWith('/read');
    return route.fulfill({ json: { updated: true } });
  });
  await page.goto('/notifications');
  await expect(page.getByText('Synthetic notification.', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Mark read', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Mark unread' })).toBeVisible();
  await page.reload();
  await page.getByRole('button', { name: 'Mark unread' }).click();
  await expect(
    page.getByRole('button', { name: 'Mark read', exact: true }),
  ).toBeVisible();
  expect(read).toBe(false);
});

test('gates administration by role and keeps the expanded mobile navigation reachable', async ({
  page,
}) => {
  const reads = new Set<string>();
  page.on('request', (request) => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/admin/')) reads.add(path);
  });
  await page.goto('/admin');
  await expect(page.getByRole('alert')).toHaveText('Administrator access required.');
  expect(reads.size).toBe(0);
  await expect(page.getByRole('link', { name: 'Admin', exact: true })).toHaveCount(0);
  await identity(page, { ...analyst, role: 'admin' });
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto('/admin');
  await expect(page.getByRole('heading', { name: 'Users & Access' })).toBeVisible();
  await expect
    .poll(() => [...reads].sort())
    .toEqual([
      '/api/admin/audit',
      '/api/admin/demo-incidents',
      '/api/admin/ownership',
      '/api/admin/users',
    ]);
  await expect(page.getByRole('heading', { name: 'Demo data' })).toHaveCount(0);
  await expect(page.getByRole('link', { name: 'Admin', exact: true })).toBeInViewport();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(320);
  await page.getByRole('link', { name: 'Audit Log' }).click();
  await expect(page.getByRole('heading', { name: 'Audit Log' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Manage users' })).toBeHidden();
  await page.getByRole('link', { name: 'Users & Access' }).click();
  await expect(page.getByRole('heading', { name: 'Manage users' })).toBeVisible();

  const notifications = page.getByRole('link', { name: 'Notifications', exact: true });
  for (const width of [481, 500]) {
    await page.setViewportSize({ width, height: 568 });
    expect(
      await notifications.evaluate((link) => {
        const contents = document.createRange();
        contents.selectNodeContents(link);
        const bounds = link.getBoundingClientRect();
        return Array.from(contents.getClientRects()).every(
          (rect) => rect.left >= bounds.left && rect.right <= bounds.right,
        );
      }),
    ).toBe(true);
  }
});

test('adds one incident, a full and a partial demo batch and stays exhausted after reload', async ({
  page,
}) => {
  await identity(page, { ...analyst, role: 'admin' });
  let posts = 0;
  let remaining = 16;
  await page.route('**/api/admin/demo-incidents', (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({ json: { enabled: true, remaining } });
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual(posts === 0 ? { count: 1 } : {});
    ++posts;
    const created = Math.min(posts === 1 ? 1 : 10, remaining);
    remaining -= created;
    return route.fulfill({ status: 201, json: { created, remaining } });
  });
  await page.goto('/admin');
  page.once('dialog', (dialog) => dialog.accept());
  await page.getByRole('button', { name: 'Add 1 incident' }).click();
  await expect(page.getByRole('status')).toHaveText(
    '1 demo incident added and queued for AI assessment.',
  );
  for (const count of [10, 5]) {
    page.once('dialog', async (dialog) => {
      expect(dialog.message()).toContain(`Add up to ${count} synthetic incidents`);
      await dialog.accept();
    });
    await page.getByRole('button', { name: `Add ${count} demo incidents` }).click();
    await expect(page.getByRole('status')).toHaveText(
      `${count} demo incidents added and queued for AI assessment.`,
    );
  }
  const exhausted = page.getByText(/no unused demo scenarios remain/i);
  await expect(exhausted).toBeVisible();
  await page.reload();
  await expect(exhausted).toBeVisible();
  await expect(page.getByRole('button', { name: /Add \d+ demo incident/ })).toHaveCount(
    0,
  );
  expect(posts).toBe(3);
});

test('creates employees and confirms the owner’s own password change', async ({
  page,
}) => {
  const admin = { ...analyst, role: 'admin' as const };
  await identity(page, admin);
  await page.route('**/api/admin/ownership', (route) =>
    route.fulfill({ json: { owner_id: admin.id } }),
  );
  await page.route('**/api/admin/users', (route) => {
    if (route.request().method() === 'GET') {
      return route.fulfill({ json: { users: [{ ...admin, is_blocked: false }] } });
    }
    expect(route.request().postDataJSON()).toEqual({
      username: 'new-employee',
      password: 'synthetic new account password',
    });
    return route.fulfill({ status: 201, json: {} });
  });
  await page.route(`**/api/admin/users/${admin.id}/password`, (route) => {
    expect(route.request().postDataJSON()).toEqual({
      password: 'synthetic replacement password',
      current_password: ' synthetic current password ',
      reason: '',
    });
    return route.fulfill({ json: { updated: true } });
  });
  await page.goto('/admin');
  await expect(page.getByRole('combobox', { name: 'Role', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'Create user', exact: true }).click();
  await page.getByLabel('Username').fill('new-employee');
  await page.getByLabel('Initial password').fill('synthetic new account password');
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page.getByRole('status')).toHaveText('User created.');

  await page.getByRole('button', { name: `Actions for ${admin.username}` }).click();
  await page
    .getByRole('button', { name: `Reset password for ${admin.username}` })
    .click();
  const current = page.getByLabel(`Current password for ${admin.username}`);
  await expect(current).toHaveAttribute('type', 'password');
  await current.fill(' synthetic current password ');
  await page
    .getByLabel(`New password for ${admin.username}`)
    .fill('synthetic replacement password');
  await page.getByRole('button', { name: 'Confirm password reset' }).click();
  await expect(page.getByRole('status')).toHaveText('Password reset.');
  await expect(current).toHaveCount(0);
});

test('uses opaque cursors and restarts traversal when filters change', async ({
  page,
}) => {
  const queries: string[] = [];
  await page.route('**/api/incidents?*', (route) => {
    const url = new URL(route.request().url());
    queries.push(url.search);
    return route.fulfill({
      json: {
        incidents: url.searchParams.has('cursor') ? [second] : [first],
        next_cursor: url.searchParams.has('cursor') ? null : 'opaque-cursor',
      },
    });
  });
  await page.goto('/incidents');
  await page.getByRole('button', { name: 'Load more', exact: true }).click();
  await expect(page.getByText(second.title)).toBeVisible();
  expect(queries.at(-1)).toContain('cursor=opaque-cursor');
  await page.getByLabel('Status', { exact: true }).selectOption('submitted');
  await expect(page.getByText(second.title)).toHaveCount(0);
  await expect.poll(() => queries.at(-1)).toContain('status=submitted');
  expect(queries.at(-1)).not.toContain('cursor');
  await expect(
    page.getByRole('button', { name: 'Load more', exact: true }),
  ).toBeEnabled();
  await page.getByLabel('Category', { exact: true }).selectOption('phishing');
  await expect.poll(() => queries.at(-1)).toContain('category=phishing');
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(page).toHaveURL('/incidents');
});

test('keeps the no-recommendation filter through pagination and detail navigation', async ({
  page,
}) => {
  await identity(page, analyst);
  const queries: URLSearchParams[] = [];
  await page.route('**/api/incidents?*', (route) => {
    const params = new URL(route.request().url()).searchParams;
    queries.push(params);
    const filtered = params.get('ai_recommendation') === 'none';
    const hasCursor = params.has('cursor');
    return route.fulfill({
      json: {
        incidents: !filtered || hasCursor ? [first] : [second],
        next_cursor: filtered && !hasCursor ? 'filtered-next' : null,
      },
    });
  });
  await page.route(`**/api/incidents/${second.id}`, (route) =>
    route.fulfill({ json: { incident: { ...detail, ...second } } }),
  );

  await page.goto('/incidents?status=submitted');
  await expect(page.getByRole('link', { name: first.title })).toBeVisible();
  await page.setViewportSize({ width: 320, height: 667 });
  await page.getByRole('button', { name: 'Filters 1' }).click();
  await page.getByLabel('AI recommendation').selectOption('none');
  await expect(page.getByRole('button', { name: 'Filters 2' })).toBeVisible();
  await expect(page.getByRole('link', { name: second.title })).toBeVisible();
  await expect(page.getByRole('link', { name: first.title })).toHaveCount(0);
  await expect(page).toHaveURL('/incidents?status=submitted&ai_recommendation=none');
  expect(Object.fromEntries(queries.at(-1)!)).toEqual({
    limit: '20',
    status: 'submitted',
    ai_recommendation: 'none',
  });
  await page.getByRole('button', { name: 'Load more', exact: true }).click();
  await expect(page.getByRole('link', { name: first.title })).toBeVisible();
  expect(Object.fromEntries(queries.at(-1)!)).toEqual({
    limit: '20',
    status: 'submitted',
    ai_recommendation: 'none',
    cursor: 'filtered-next',
  });
  await page.getByRole('link', { name: second.title }).click();
  await page.getByRole('link', { name: 'Back to incidents' }).click();
  await expect(page).toHaveURL('/incidents?status=submitted&ai_recommendation=none');
  await expect(page.getByRole('link', { name: second.title })).toBeVisible();
  expect(queries.at(-1)?.has('cursor')).toBe(false);
});

test('does not request an AI recommendation filter for an employee deep link', async ({
  page,
}) => {
  let requests = 0;
  await page.route('**/api/incidents?*', (route) => {
    requests++;
    return route.fulfill({ json: { incidents: [], next_cursor: null } });
  });
  await page.goto('/incidents?ai_recommendation=none');
  await expect(page.getByRole('heading', { name: 'Unsupported filters' })).toBeVisible();
  await expect(page.getByLabel('AI recommendation')).toHaveCount(0);
  expect(requests).toBe(0);
});

test('lets employees filter by the Action needed status shown on their reports', async ({
  page,
}) => {
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({
      json: { incidents: [{ ...first, status: 'awaiting_reporter' }], next_cursor: null },
    }),
  );

  await page.goto('/incidents');
  await expect(page.getByRole('cell', { name: 'Action needed' })).toBeVisible();
  await page
    .getByLabel('Status', { exact: true })
    .selectOption({ label: 'Action needed' });
  await expect(page).toHaveURL('/incidents?status=awaiting_reporter');
});

test('keeps mobile filters collapsed and shows when a filter is applied', async ({
  page,
}) => {
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({ json: { incidents: [first], next_cursor: null } }),
  );
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto('/incidents');
  const disclosure = page.getByRole('button', { name: /^Filters(?: 1)?$/ });
  const status = page.getByLabel('Status', { exact: true });
  await expect(disclosure).toHaveAttribute('aria-expanded', 'false');
  await expect(status).toBeHidden();
  await expect(page.getByRole('link', { name: first.title })).toBeInViewport();
  await disclosure.press('Enter');
  await expect(disclosure).toHaveAttribute('aria-expanded', 'true');
  await status.selectOption('submitted');
  await expect(page).toHaveURL('/incidents?status=submitted');
  await disclosure.click();
  await expect(disclosure).toHaveAccessibleName('Filters 1');
  await expect(status).toBeHidden();
  await page.reload();
  await expect(disclosure).toHaveAccessibleName('Filters 1');
  await disclosure.click();
  await expect(status).toHaveValue('submitted');
});

test('ignores an obsolete filter response and clears previous rows while loading', async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/incidents?*', async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get('status') === 'submitted') {
      await gate;
      await route
        .fulfill({ json: { incidents: [first], next_cursor: null } })
        .catch(() => {});
    } else await route.fulfill({ json: { incidents: [second], next_cursor: null } });
  });
  await page.goto('/incidents');
  await expect(page.getByText(second.title)).toBeVisible();
  await page.getByLabel('Status', { exact: true }).selectOption('submitted');
  await expect(page.getByText(second.title)).toHaveCount(0);
  await page.getByLabel('Status', { exact: true }).selectOption('resolved');
  await expect(page.getByText(second.title)).toBeVisible();
  release();
  await expect(page.getByText(first.title)).toHaveCount(0);
});

test('keeps already-loaded records after a pagination outage and allows retry', async ({
  page,
}) => {
  let fail = true;
  await page.route('**/api/incidents?*', (route) => {
    if (new URL(route.request().url()).searchParams.has('cursor'))
      return fail
        ? route.fulfill({
            status: 503,
            json: { error: { code: 'incidents_unavailable' } },
          })
        : route.fulfill({ json: { incidents: [second], next_cursor: null } });
    return route.fulfill({ json: { incidents: [first], next_cursor: 'next' } });
  });
  await page.goto('/incidents');
  await page.getByRole('button', { name: 'Load more', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('temporarily unavailable');
  await expect(page.getByText(first.title)).toBeVisible();
  fail = false;
  await page.getByRole('button', { name: 'Load more', exact: true }).click();
  await expect(page.getByText(second.title)).toBeVisible();
});

test('rejects unknown filters instead of silently requesting an unrestricted queue', async ({
  page,
}) => {
  let requests = 0;
  await page.route('**/api/incidents?*', (route) => {
    requests++;
    return route.fulfill({ json: { incidents: [], next_cursor: null } });
  });
  await page.goto('/incidents?severity=high');
  await expect(page.getByRole('heading', { name: 'Unsupported filters' })).toBeVisible();
  expect(requests).toBe(0);
  await page.getByRole('button', { name: 'Clear filters' }).click();
  await expect(page.getByRole('heading', { name: 'No reports yet' })).toBeVisible();
});

test('shows staff severity and labels AI status on mobile for their own reports', async ({
  page,
}) => {
  await identity(page, analyst);
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({
      json: {
        incidents: [
          { ...first, severity: 'high' },
          {
            ...second,
            reporter_id: analyst.id,
            severity: 'critical',
            ai_assessment_status: 'completed',
          },
          { ...first, id: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc', severity: 'medium' },
          { ...first, id: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd', severity: 'low' },
        ],
        next_cursor: null,
      },
    }),
  );
  await page.goto('/incidents');
  await expect(page.getByRole('heading', { name: 'Analyst queue' })).toBeVisible();
  for (const badge of ['P1 · Critical', 'P2 · High', 'P3 · Medium', 'P4 · Low']) {
    await expect(page.getByText(badge, { exact: true })).toBeVisible();
  }
  await expect(page.getByText('Reporter view', { exact: true })).toHaveCount(0);
  await expect(
    page.getByRole('button', { name: /assign|classify|resolve/i }),
  ).toHaveCount(0);
  await expect(page.getByRole('columnheader', { name: 'AI assessment' })).toBeVisible();
  const ownReport = page.getByRole('row').filter({ hasText: second.title });
  const mobileLabel = ownReport.getByText('AI assessment:', { exact: true });
  await expect(mobileLabel).toBeHidden();
  await page.setViewportSize({ width: 375, height: 667 });
  await expect(mobileLabel).toBeVisible();
  await expect(ownReport.getByRole('cell', { name: 'Complete' })).toBeVisible();
});

test('treats incident 401 as expired identity, but 503 as a retryable feature failure', async ({
  page,
}) => {
  let status = 503;
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({
      status,
      json: {
        error: {
          code: status === 401 ? 'authentication_required' : 'incidents_unavailable',
        },
      },
    }),
  );
  await page.goto('/incidents');
  await expect(
    page.getByRole('heading', { name: 'Unable to load incidents' }),
  ).toBeVisible();
  await expect(page.getByRole('navigation', { name: 'Workspace' })).toBeVisible();
  status = 401;
  await page.getByRole('button', { name: 'Try again', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Welcome back' })).toBeVisible();
});

test('discards previous account rows when a shared-cookie identity changes', async ({
  page,
}) => {
  let user = employee;
  await page.route('**/api/auth/me', (route) => route.fulfill({ json: { user } }));
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({
      json: { incidents: user.id === employee.id ? [first] : [], next_cursor: null },
    }),
  );
  await page.goto('/incidents');
  await expect(page.getByText(first.title)).toBeVisible();
  user = {
    ...employee,
    id: '33333333-3333-4333-8333-333333333333',
    username: 'employee_b',
  };
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.getByRole('heading', { name: 'No reports yet' })).toBeVisible();
  await expect(page.getByText(first.title)).toHaveCount(0);
});

test('recovers a canceled list read after logout fails without reusing its late data', async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  let calls = 0;
  let signingOut = false;
  await page.route('**/api/incidents?*', async (route) => {
    calls++;
    if (!signingOut) {
      await gate;
      await route
        .fulfill({ json: { incidents: [first], next_cursor: null } })
        .catch(() => {});
    } else await route.fulfill({ json: { incidents: [second], next_cursor: null } });
  });
  await page.route('**/api/auth/logout', (route) => {
    signingOut = true;
    return route.fulfill({ status: 503, json: { error: { code: 'auth_unavailable' } } });
  });
  await page.goto('/incidents');
  await expect.poll(() => calls).toBeGreaterThan(0);
  await page.getByRole('button', { name: 'Sign out', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText(
    'Your session may still be active.',
  );
  await expect(page.getByText(second.title)).toBeVisible();
  release();
  await expect(page.getByText(first.title)).toHaveCount(0);
});

for (const colorScheme of ['light', 'dark'] as const) {
  test(`list is accessible and has no page-level horizontal overflow in ${colorScheme} mode`, async ({
    page,
    browserName,
    baseURL,
  }) => {
    await page.emulateMedia({ colorScheme });
    await page.route('**/api/incidents?*', (route) =>
      route.fulfill({
        json: {
          incidents: [{ ...first, title: 'A very long incident title '.repeat(7) }],
          next_cursor: null,
        },
      }),
    );
    for (const [width, height] of [
      [1280, 720],
      [375, 667],
      [320, 568],
    ] as const) {
      await test.step(`${width} × ${height}`, async () => {
        await page.setViewportSize({ width, height });
        await page.goto('/incidents');
        await expect(page.getByText('1 incident loaded · Newest first')).toBeVisible();
        expect(
          await page.evaluate(() => document.documentElement.scrollWidth),
        ).toBeLessThanOrEqual(width);
      });
    }
    expect(await auditIncidents(browserName, baseURL!, colorScheme)).toEqual([]);
  });
}

test('opens read-only detail and returns to the same list filters', async ({ page }) => {
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({ json: { incidents: [first], next_cursor: null } }),
  );
  await page.route(`**/api/incidents/${first.id}`, (route) => {
    expect(new URL(route.request().url()).search).toBe('');
    return route.fulfill({ json: { incident: { ...detail, severity: 'high' } } });
  });
  await page.goto('/incidents?status=submitted');
  await page.getByRole('link', { name: first.title }).click();
  await expect(page.getByRole('heading', { name: first.title })).toBeVisible();
  expect(await page.locator('.incident-description').textContent()).toBe(
    detail.description,
  );
  await expect(page.locator('.incident-heading-meta')).toContainText('Unassigned');
  await expect(page.getByText('No resolution has been recorded.')).toBeVisible();
  await expect(page.locator('.incident-heading-badges')).not.toContainText('P2 · High');
  await page.getByRole('link', { name: 'Discussion', exact: true }).click();
  await page.reload();
  await expect(page.getByRole('heading', { name: first.title })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Public discussion' })).toBeVisible();
  await page.getByRole('link', { name: 'Back to incidents' }).click();
  await expect(page).toHaveURL('/incidents?status=submitted');
});

test('keeps Overview compact and makes the reporter sections directly reachable', async ({
  page,
}) => {
  await page.route(`**/api/incidents/${first.id}`, (route) =>
    route.fulfill({ json: { incident: detail } }),
  );
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`/incidents/${first.id}`);
  const nav = page.getByRole('navigation', { name: 'Incident sections' });
  const original = page.getByRole('region', { name: 'Original report' });
  const facts = page.getByRole('region', { name: 'Confirmed incident details' });
  const actions = page.getByRole('region', { name: 'Next steps' });
  await expect(original).toBeInViewport();
  const desktopReport = (await original.boundingBox())!;
  const desktopRail = (await actions.boundingBox())!;
  expect(desktopRail.x).toBeGreaterThan(desktopReport.x);
  expect(desktopRail.y).toBeCloseTo(desktopReport.y, 0);
  await expect(nav.getByRole('link')).toHaveText(['Overview', 'Discussion', 'History']);
  await expect(page.getByRole('heading', { name: 'Status history' })).toHaveCount(0);
  await page.setViewportSize({ width: 375, height: 667 });
  expect((await facts.boundingBox())!.y).toBeGreaterThan(
    (await original.boundingBox())!.y,
  );
  expect((await actions.boundingBox())!.y).toBeLessThan(
    (await original.boundingBox())!.y,
  );
  await nav.getByRole('link', { name: 'Discussion' }).press('Enter');
  await expect(page).toHaveURL(/\?tab=discussion$/);
  await expect(page.getByRole('heading', { name: 'Public discussion' })).toBeVisible();
  await page.getByRole('link', { name: 'Jump to reply' }).click();
  await expect(page.getByLabel('Your message')).toBeFocused();
  await expect(original).toBeHidden();
  await expect(nav.getByRole('link', { name: 'Discussion' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await page.goBack();
  await page.goBack();
  await expect(original).toBeVisible();
});

test('updates the incident status and reporter timeline after a public reply', async ({
  page,
}) => {
  let replied = false;
  const incidentPath = `/api/incidents/${first.id}`;
  await page.route(`**${incidentPath}`, (route) =>
    route.fulfill({
      json: {
        incident: {
          ...detail,
          status: replied ? 'investigating' : 'awaiting_reporter',
        },
      },
    }),
  );
  await page.route(
    (url) => url.pathname === `${incidentPath}/timeline`,
    (route) => {
      const awaiting = { status: 'awaiting_reporter', occurred_at: first.updated_at };
      return route.fulfill({
        json: {
          events: replied
            ? [{ status: 'investigating', occurred_at: '2026-11-09T10:01:00Z' }, awaiting]
            : [awaiting],
          next_cursor: null,
        },
      });
    },
  );
  await page.route(`**${incidentPath}/comments`, (route) => {
    if (route.request().method() === 'POST') {
      replied = true;
      return route.fulfill({ status: 201, json: { saved: true } });
    }
    return route.fulfill({ json: { comments: [] } });
  });

  await page.goto(`/incidents/${first.id}`);
  await expect(page.locator('.incident-header').getByText('Action needed')).toBeVisible();
  const historyTab = page.getByRole('link', { name: 'History', exact: true });
  await historyTab.click();
  const events = page
    .getByRole('region', { name: 'Status history' })
    .getByRole('listitem');
  await expect(events).toHaveText([/^Awaiting reporter/]);
  await page.getByRole('link', { name: 'Go to discussion' }).click();
  await expect(page).toHaveURL(/#incident-message$/);
  await expect(page.getByLabel('Your message')).toBeFocused();
  await page.getByLabel('Your message').fill('Synthetic follow-up');
  await page.getByRole('button', { name: 'Post comment' }).click();
  await expect(
    page.locator('.incident-header').getByText('Investigating', { exact: true }),
  ).toBeVisible();
  await historyTab.click();
  await expect(events).toHaveText([/^Investigating/, /^Awaiting reporter/]);
  await expect(page.getByRole('link', { name: 'Go to discussion' })).toHaveCount(0);
});

test('confirms a public reply without assuming it resumed the investigation', async ({
  page,
}) => {
  let status = 'awaiting_reporter';
  const incidentPath = `/api/incidents/${first.id}`;
  await page.route(`**${incidentPath}`, (route) =>
    route.fulfill({ json: { incident: { ...detail, status } } }),
  );
  await page.route(`**${incidentPath}/comments`, (route) =>
    route.request().method() === 'POST'
      ? route.fulfill({ status: 201, json: { id: second.id, visibility: 'public' } })
      : route.fulfill({ json: { comments: [] } }),
  );

  await page.goto(`/incidents/${first.id}?tab=discussion`);
  await expect(
    page.getByText('Your public reply will resume the investigation.'),
  ).toBeVisible();
  // Another reply already resumed the investigation while this view was open.
  status = 'investigating';
  await page.getByLabel('Your message').fill('Another detail about the incident');
  await page.getByRole('button', { name: 'Post comment' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'posted' })).toHaveText(
    'Public comment posted.',
  );
  await expect(page.locator('.incident-header').getByText('Investigating')).toBeVisible();
});

test('keeps Discussion drafts scoped to their audience after claiming an incident', async ({
  page,
}) => {
  await identity(page, analyst);
  let claimed = false;
  const incidentPath = `/api/incidents/${first.id}`;
  await page.route(`**${incidentPath}`, (route) =>
    route.fulfill({
      json: {
        incident: {
          ...detail,
          status: claimed ? 'triage' : 'submitted',
          assigned_analyst_id: claimed ? analyst.id : null,
          assigned_analyst: claimed ? analyst : null,
        },
      },
    }),
  );
  await page.route(`**${incidentPath}/claim`, (route) => {
    claimed = true;
    return route.fulfill({ json: { status: 'triage', assigned_analyst_id: analyst.id } });
  });

  await page.goto(`/incidents/${first.id}?tab=discussion`);
  const visibility = page.getByLabel('Visibility');
  const message = page.getByLabel('Your message');
  await expect(visibility).toHaveValue('internal');
  await message.fill('Internal draft');
  await page.getByRole('button', { name: 'Claim incident' }).click();
  await expect(visibility.getByRole('option', { name: /^Public/ })).toBeEnabled();
  await expect(visibility).toHaveValue('internal');
  await expect(message).toHaveValue('Internal draft');
  await visibility.selectOption('public');
  await expect(message).toHaveValue('');
  await message.fill('Public draft');
  await visibility.selectOption('internal');
  await expect(message).toHaveValue('Internal draft');
  await visibility.selectOption('public');
  await expect(message).toHaveValue('Public draft');
});

test('focuses a linked incident section once the report loads', async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/incidents/${first.id}`, async (route) => {
    await gate;
    return route.fulfill({
      json: { incident: { ...detail, status: 'awaiting_reporter' } },
    });
  });

  await page.goto(`/incidents/${first.id}#comments-heading`);
  await expect(page.getByText('Loading incident…')).toBeVisible();
  release();
  await expect(page.getByLabel('Your message')).toBeFocused();
});

test('keeps workflow prerequisites and drafts reachable on mobile', async ({ page }) => {
  await identity(page, analyst);
  await page.setViewportSize({ width: 375, height: 667 });
  await page.route(`**/api/incidents/${first.id}`, (route) =>
    route.fulfill({
      json: {
        incident: {
          ...detail,
          status: 'investigating',
          assigned_analyst_id: analyst.id,
          assigned_analyst: analyst,
        },
      },
    }),
  );
  await page.route(`**/api/incidents/${first.id}/transition`, (route) =>
    route.fulfill({ status: 409, json: { error: { code: 'conflict' } } }),
  );
  await page.goto(`/incidents/${first.id}`);
  await expect(page.getByRole('button', { name: 'Mark resolved' })).toBeDisabled();
  await expect(
    page.getByText('Save a resolution note before resolving the incident.'),
  ).toBeVisible();
  const action = page.getByRole('button', {
    name: 'Request reporter reply',
    exact: true,
  });
  await action.click();
  const sheet = page.getByRole('dialog', { name: 'Request reporter reply' });
  await expect(sheet).toBeVisible();
  expect((await sheet.boundingBox())?.width).toBe(375);
  await sheet.getByLabel('Reason (optional)').fill('Waiting for a copy of the email');
  await sheet.getByRole('button', { name: 'Request reporter reply' }).click();
  await expect(sheet.getByRole('alert')).toContainText('unanswered public question');
  await sheet.getByRole('link', { name: 'Discussion' }).click();
  await expect(sheet).toBeHidden();
  await expect(page.getByLabel('Your message')).toBeFocused();
  await action.click();
  await expect(sheet.getByLabel('Reason (optional)')).toHaveValue(
    'Waiting for a copy of the email',
  );
});

test('does not reuse a start-investigation reason when reopening a false positive', async ({
  page,
}) => {
  await identity(page, { ...analyst, role: 'admin' });
  let status = 'triage';
  const incidentPath = `/api/incidents/${first.id}`;
  await page.route(`**${incidentPath}`, (route) =>
    route.fulfill({
      json: { incident: { ...detail, status, category: 'other', severity: 'low' } },
    }),
  );
  await page.route(`**${incidentPath}/transition`, (route) => {
    status = route.request().postDataJSON().status;
    return route.fulfill({ json: { status } });
  });

  await page.goto(`/incidents/${first.id}`);
  const dialog = page.getByRole('dialog');
  await page.getByRole('button', { name: 'Start investigation' }).click();
  await dialog.getByLabel('Reason (optional)').fill('Initial investigation draft');
  await dialog.getByRole('button', { name: 'Close action' }).click();
  await page.getByRole('button', { name: 'Mark false positive' }).click();
  await dialog.getByLabel('Reason (required)').fill('Benign activity confirmed');
  await dialog.getByRole('button', { name: 'Mark false positive' }).click();
  await page.getByRole('button', { name: 'Reopen investigation' }).click();
  await expect(dialog.getByLabel('Reason (required)')).toHaveValue('');
  await expect(
    dialog.getByRole('button', { name: 'Reopen investigation' }),
  ).toBeDisabled();
});

for (const [status, label] of [
  ['closed', 'Closed'],
  ['investigating', 'Investigating'],
] as const) {
  test(`keeps the reporter's transition confirmation after the incident becomes ${status}`, async ({
    page,
  }) => {
    const incidentPath = `/api/incidents/${first.id}`;
    let currentStatus = 'resolved';
    await page.route(`**${incidentPath}`, (route) =>
      route.fulfill({
        json: {
          incident: {
            ...detail,
            status: currentStatus,
            resolution_note: 'Service restored.',
          },
        },
      }),
    );
    await page.route(`**${incidentPath}/transition`, (route) => {
      expect(route.request().postDataJSON().status).toBe(status);
      currentStatus = status;
      return route.fulfill({ json: { status } });
    });

    await page.goto(`/incidents/${first.id}`);
    await page.getByRole('link', { name: 'Review options' }).click();
    const action = status === 'closed' ? 'Confirm and close' : 'Request another review';
    await page.getByRole('button', { name: action, exact: true }).click();
    const dialog = page.getByRole('dialog', { name: action });
    if (status === 'investigating') {
      await page.getByLabel('Reason (required)', { exact: true }).fill('Still affected');
    }
    await dialog.getByRole('button', { name: action, exact: true }).press('Enter');
    await expect(
      page.locator('.incident-header').getByText(label, { exact: true }),
    ).toBeVisible();
    await expect(dialog).toBeHidden();
    await expect(page.getByRole('button', { name: action, exact: true })).toHaveCount(0);
    const confirmation = page.getByRole('status').filter({
      hasText: 'Incident status updated.',
    });
    await expect(confirmation).toBeVisible();
    await expect(confirmation).toBeFocused();
  });
}

for (const role of ['analyst', 'admin'] as const) {
  test(`respects ${role} professional and own-reporter projections`, async ({ page }) => {
    const user = { ...analyst, role };
    await identity(page, user);
    await page.route('**/api/incidents/*', (route) =>
      route.fulfill({
        json: {
          incident: new URL(route.request().url()).pathname.endsWith(first.id)
            ? {
                ...detail,
                severity: 'high',
                resolution_note: 'Full reporter-facing outcome.',
                assigned_analyst_id: analyst.id,
                assigned_analyst: { id: analyst.id, username: null },
              }
            : { ...detail, id: second.id, reporter_id: user.id, severity: 'critical' },
        },
      }),
    );
    await page.goto(`/incidents/${first.id}`);
    const badges = page.locator('.incident-heading-badges');
    await expect(badges.getByText('Submitted', { exact: true })).toBeVisible();
    await expect(badges.getByText('P2 · High', { exact: true })).toBeVisible();
    await expect(page.locator('.incident-heading-meta')).toContainText(
      'Analyst account unavailable',
    );
    await expect(
      page
        .getByRole('region', { name: 'Resolution' })
        .getByText('Full reporter-facing outcome.', {
          exact: true,
        }),
    ).toBeVisible();
    await page.goto(`/incidents/${second.id}`);
    await expect(page.getByRole('heading', { name: first.title })).toBeVisible();
    await expect(badges.getByText('Submitted', { exact: true })).toBeVisible();
    await expect(badges.getByText('P1 · Critical', { exact: true })).toBeVisible();
    await page.getByRole('link', { name: 'History', exact: true }).click();
    await expect(page.getByRole('heading', { name: 'Status history' })).toBeVisible();
    await page.getByRole('link', { name: 'Staff audit' }).click();
    await expect(
      page.getByRole('heading', { name: 'Staff audit history' }),
    ).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Status history' })).toBeHidden();
  });
}

test('shows both names and copyable IDs in the open incident Details panel', async ({
  page,
}) => {
  await identity(page, analyst);
  await page.route(`**/api/incidents/${first.id}`, (route) =>
    route.fulfill({
      json: {
        incident: {
          ...detail,
          reporter_username: employee.username,
          assigned_analyst_id: analyst.id,
          assigned_analyst: analyst,
        },
      },
    }),
  );
  await page.goto(`/incidents/${first.id}`);
  const details = page.getByRole('region', { name: 'Details', exact: true });
  const reporterID = details.getByRole('textbox', {
    name: `Reporter ID ${employee.username}`,
  });
  const analystID = details.getByRole('textbox', {
    name: `Assigned analyst ID ${analyst.username}`,
  });
  await expect(reporterID).toBeVisible();
  await expect(reporterID).toHaveValue(employee.id);
  await expect(analystID).toBeVisible();
  await expect(analystID).toHaveValue(analyst.id);
  await expect(details.getByRole('button', { name: 'Copy Reporter ID' })).toBeVisible();
  await expect(
    details.getByRole('button', { name: 'Copy Assigned analyst ID' }),
  ).toBeVisible();
  await details.getByText('Details', { exact: true }).click();
  await expect(reporterID).toBeHidden();
});

test('wraps long account names in the report and discussion on mobile', async ({
  page,
}) => {
  await identity(page, analyst);
  await page.setViewportSize({ width: 320, height: 667 });
  const reporterUsername = 'w'.repeat(64);
  const assignedAnalyst = {
    id: '33333333-3333-4333-8333-333333333333',
    username: 'm'.repeat(64),
  };
  const incidentPath = `/api/incidents/${first.id}`;
  await page.route(`**${incidentPath}`, (route) =>
    route.fulfill({
      json: {
        incident: {
          ...detail,
          reporter_username: reporterUsername,
          assigned_analyst_id: assignedAnalyst.id,
          assigned_analyst: assignedAnalyst,
        },
      },
    }),
  );
  await page.route(`**${incidentPath}/comments`, (route) =>
    route.fulfill({
      json: {
        comments: [
          {
            id: second.id,
            author_id: assignedAnalyst.id,
            text: 'Synthetic comment',
            visibility: 'public',
            created_at: first.created_at,
          },
        ],
      },
    }),
  );

  await page.goto(`/incidents/${first.id}`);
  await expect(
    page.getByRole('region', { name: 'Original report' }).getByText(reporterUsername),
  ).toBeVisible();
  expect(await page.locator('html').evaluate((element) => element.scrollWidth)).toBe(320);
  await page.getByRole('link', { name: 'Discussion', exact: true }).click();
  await expect(
    page.getByRole('listitem').getByText(assignedAnalyst.username, { exact: true }),
  ).toBeVisible();
  expect(await page.locator('html').evaluate((element) => element.scrollWidth)).toBe(320);
});

test('uses the same concealed not-found state for invalid and inaccessible IDs', async ({
  page,
}) => {
  await page.route('**/api/incidents/*', (route) =>
    route.fulfill({ status: 404, json: { error: { code: 'not_found' } } }),
  );
  for (const id of ['not-a-uuid', first.id]) {
    await page.goto(`/incidents/${id}`);
    await expect(page.getByRole('heading', { name: 'Incident not found' })).toBeVisible();
    await expect(
      page.getByText('This report does not exist or is not available to you.'),
    ).toBeVisible();
    await expect(page.getByText(detail.description, { exact: true })).toHaveCount(0);
  }
});

test('searches and pages active analysts without discarding incident drafts', async ({
  page,
}) => {
  await identity(page, { ...employee, role: 'admin' });
  const queries: Record<string, string>[] = [];
  const firstAnalyst = { ...analyst, username: 'sam_1', is_blocked: false };
  const laterAnalyst = { ...firstAnalyst, id: second.id, username: 'sam_2' };
  await page.route('**/api/admin/users?*', (r) => {
    const params = Object.fromEntries(new URL(r.request().url()).searchParams);
    queries.push(params);
    return r.fulfill({
      json:
        params.q !== 'sam'
          ? { users: [], next_cursor: null }
          : params.cursor
            ? { users: [laterAnalyst], next_cursor: null }
            : { users: [firstAnalyst], next_cursor: 'sam_1' },
    });
  });
  let assigned = false;
  await page.route(`**/api/incidents/${first.id}`, (r) =>
    r.fulfill({
      json: {
        incident: {
          ...detail,
          assigned_analyst: assigned ? laterAnalyst : null,
          assigned_analyst_id: assigned ? laterAnalyst.id : null,
        },
      },
    }),
  );
  await page.route('**/api/incidents/*/assign', (r) => {
    expect(r.request().postDataJSON()).toEqual({ analyst_id: laterAnalyst.id });
    assigned = true;
    return r.fulfill({ json: { updated: true } });
  });
  await page.goto(`/incidents/${first.id}`);
  const edit = page.getByRole('button', { name: 'Edit confirmed fields' });
  const assign = page.getByRole('button', { name: 'Assign / reassign' });
  const close = page.getByRole('button', { name: 'Close action' });
  await edit.click();
  await page.getByLabel('Resolution note').fill('Unsubmitted note');
  await close.click();
  await expect(page.getByLabel('Archive reason')).toBeHidden();
  await page.getByText('More actions', { exact: true }).click();
  const archive = page.getByRole('button', { name: 'Archive incident', exact: true });
  await archive.click();
  await page.getByLabel('Archive reason').fill('Unsubmitted reason');
  await close.click();
  await assign.click();
  await expect(page.getByText('No matching active analysts.')).toBeVisible();
  await page.getByLabel('Username prefix').fill('sam');
  await page.getByRole('button', { name: 'Search analysts' }).click();
  await page.getByRole('button', { name: 'Next analysts' }).click();
  await page.getByLabel('Active analyst').selectOption(laterAnalyst.id);
  await page.getByRole('button', { name: 'Save assignment' }).click();
  await expect(page.locator('.incident-heading-meta')).toContainText('sam_2');
  expect(queries.slice(-2)).toEqual([
    { eligible: 'analyst', limit: '50', q: 'sam' },
    { eligible: 'analyst', limit: '50', q: 'sam', cursor: 'sam_1' },
  ]);
  await archive.click();
  await expect(page.getByLabel('Archive reason')).toHaveValue('Unsubmitted reason');
  await close.click();
  await edit.click();
  await expect(page.getByLabel('Resolution note')).toHaveValue('Unsubmitted note');
  await close.click();
  await assign.click();
  await page.getByLabel('Username prefix').fill('alex');
  await page.getByRole('button', { name: 'Search analysts' }).click();
  await expect(page.getByText('No matching active analysts.')).toBeVisible();
  expect(queries.at(-1)).toEqual({ eligible: 'analyst', limit: '50', q: 'alex' });
});

test('discards staff drafts and internal activity on a shared-cookie role change', async ({
  page,
}) => {
  let user = { ...employee, role: 'admin' as 'admin' | 'employee' };
  await page.route('**/api/auth/me', (r) => r.fulfill({ json: { user } }));
  await page.route(`**/api/incidents/${first.id}`, (r) =>
    r.fulfill({
      json: {
        incident: {
          ...detail,
          status: user.role === 'employee' ? 'awaiting_reporter' : 'resolved',
        },
      },
    }),
  );
  await page.route('**/api/incidents/*/comments', (r) =>
    r.fulfill({
      json: {
        comments: [
          {
            id: second.id,
            author_id: analyst.id,
            text: 'Internal staff note',
            visibility: 'internal',
            created_at: first.created_at,
          },
        ],
      },
    }),
  );
  await page.goto(`/incidents/${first.id}?tab=discussion`);
  await expect(page.getByText('Internal staff note')).toBeVisible();
  await expect(
    page.getByText('Your public reply will reopen the investigation.'),
  ).toBeVisible();
  await page.getByLabel('Visibility').selectOption('internal');
  await expect(
    page.getByText('Your internal note will not change the incident status.'),
  ).toBeVisible();
  await page.getByLabel('Your message').fill('Private draft');
  user = { ...user, role: 'employee' };
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect(page.getByLabel('Visibility')).toHaveCount(0);
  await expect(page.getByLabel('Your message')).toHaveValue('');
  await expect(
    page.getByText('Your public reply will resume the investigation.'),
  ).toBeVisible();
  await expect(page.getByText('Internal staff note')).toHaveCount(0);
  await expect(page.getByTestId('assessment-panel')).toHaveCount(0);
});

test('removes the previously loaded incident and its drafts when revalidation denies access', async ({
  page,
}) => {
  let allowed = true;
  await page.route(`**/api/incidents/${first.id}`, (r) =>
    allowed
      ? r.fulfill({ json: { incident: detail } })
      : r.fulfill({ status: 404, json: { error: { code: 'not_found' } } }),
  );
  await page.route('**/api/incidents/*/comments', (r) => {
    if (r.request().method() === 'POST') {
      allowed = false;
      return r.fulfill({ status: 201, json: { saved: true } });
    }
    return r.fulfill({ json: { comments: [] } });
  });
  await page.goto(`/incidents/${first.id}?tab=discussion`);
  await page.getByLabel('Your message').fill('Follow-up');
  await page.getByRole('button', { name: 'Post comment' }).click();
  await expect(page.getByRole('heading', { name: 'Incident not found' })).toBeVisible();
  await expect(page.getByRole('heading', { name: first.title })).toHaveCount(0);
  await expect(page.getByLabel('Your message')).toHaveCount(0);
});

test('does not partially return a report on dependency failure and supports retry', async ({
  page,
}) => {
  let unavailable = true;
  await page.route('**/api/incidents/*', (route) =>
    unavailable
      ? route.fulfill({ status: 503, json: { error: { code: 'incidents_unavailable' } } })
      : route.fulfill({ json: { incident: detail } }),
  );
  await page.goto(`/incidents/${first.id}`);
  await expect(
    page.getByRole('heading', { name: 'Unable to load incident' }),
  ).toBeVisible();
  await expect(page.locator('.incident-description')).toHaveCount(0);
  unavailable = false;
  await page.getByRole('button', { name: 'Try again', exact: true }).click();
  await expect(page.getByRole('heading', { name: first.title })).toBeVisible();
});

test('renders hostile report text literally rather than as markup', async ({ page }) => {
  const description =
    '<img id="injected-content" src=x onerror="alert(1)">\n\n  Original whitespace 🔒  ';
  await page.route('**/api/incidents/*', (route) =>
    route.fulfill({ json: { incident: { ...detail, description } } }),
  );
  await page.goto(`/incidents/${first.id}`);
  await expect(page.getByRole('heading', { name: first.title })).toBeVisible();
  expect(await page.locator('.incident-description').textContent()).toBe(description);
  await expect(page.locator('#injected-content')).toHaveCount(0);
});

test('does not display an obsolete detail after navigating to another report', async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route('**/api/incidents?*', (route) =>
    route.fulfill({ json: { incidents: [first, second], next_cursor: null } }),
  );
  await page.route('**/api/incidents/*', async (route) => {
    if (route.request().url().endsWith(first.id)) {
      await gate;
      await route.fulfill({ json: { incident: detail } }).catch(() => {});
    } else
      await route.fulfill({
        json: {
          incident: { ...detail, ...second, description: 'Second report details' },
        },
      });
  });
  await page.goto('/incidents');
  await page.getByRole('link', { name: first.title }).click();
  await page.getByRole('link', { name: 'Back to incidents' }).click();
  await page.getByRole('link', { name: second.title }).click();
  await expect(page.getByRole('heading', { name: second.title })).toBeVisible();
  release();
  await expect(page.getByRole('heading', { name: first.title })).toHaveCount(0);
  await expect(page.locator('.incident-description')).toHaveText('Second report details');
});

for (const colorScheme of ['light', 'dark'] as const) {
  test(`detail is accessible and reflows in ${colorScheme} mode`, async ({
    page,
    browserName,
    baseURL,
  }) => {
    await page.emulateMedia({ colorScheme });
    await page.route('**/api/incidents/*', (route) =>
      route.fulfill({
        json: {
          incident: {
            ...detail,
            title: 'X'.repeat(200),
            description: 'Ž🔒'.repeat(5000),
          },
        },
      }),
    );
    for (const width of [1280, 375, 320]) {
      await page.setViewportSize({ width, height: 667 });
      await page.goto(`/incidents/${first.id}`);
      await expect(page.getByRole('heading', { name: 'X'.repeat(200) })).toBeVisible();
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth),
      ).toBeLessThanOrEqual(width);
      await page
        .getByRole('heading', { name: 'Confirmed incident details' })
        .scrollIntoViewIfNeeded();
      await expect(
        page.getByRole('heading', { name: 'Confirmed incident details' }),
      ).toBeInViewport();
    }
    expect(await auditIncidents(browserName, baseURL!, colorScheme, 'detail')).toEqual(
      [],
    );
  });
}
