import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

const error = (code: string) => ({ error: { code, message: 'Safe server message.' } });

test.beforeEach(async ({ page }) => {
  await page.route('**/api/auth/me', (route) =>
    route.fulfill({ status: 401, json: error('authentication_required') }),
  );
});

async function fill(page: import('@playwright/test').Page) {
  await page.getByLabel('Username', { exact: true }).fill('NewEmployee');
  await page.getByLabel('Password', { exact: true }).fill('correct horse battery');
  await page.getByLabel('Confirm password').fill('correct horse battery');
}

test('creates an employee without establishing a browser session', async ({ page }) => {
  let count = 0;
  await page.route('**/api/auth/signup', (route) => {
    count++;
    expect(route.request().postDataJSON()).toEqual({
      username: 'NewEmployee',
      password: 'correct horse battery',
    });
    return route.fulfill({
      status: 201,
      json: {
        user: {
          id: 'd1234567-1234-4234-8234-123456789abc',
          username: 'newemployee',
          role: 'employee',
        },
      },
    });
  });
  await page.goto('/signup');
  await fill(page);
  await page.getByRole('button', { name: 'Create employee account' }).click();
  await expect(page.getByRole('heading', { name: 'Account created' })).toBeFocused();
  expect(count).toBe(1);
  expect(await page.evaluate(() => ({ ...localStorage }))).toEqual({});
  await page.getByRole('link', { name: 'Continue to sign in' }).click();
  await expect(page).toHaveURL(/\/login$/);
});

test('keeps confirmation usable on a narrow screen without submitting on reveal', async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto('/signup');
  const password = page.getByLabel('Password', { exact: true });
  const confirmation = page.getByLabel('Confirm password', { exact: true });
  await page.getByRole('button', { name: 'Show confirmation password' }).click();
  await expect(confirmation).toHaveAttribute('type', 'text');
  await expect(password).toHaveAttribute('type', 'password');
  await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible();
  expect(await page.locator('html').evaluate((element) => element.scrollWidth)).toBe(320);
});

test('keeps signup hints inside inputs and shows instructions when validation fails', async ({
  page,
}) => {
  let submissions = 0;
  await page.route('**/api/auth/signup', (route) => {
    submissions++;
    return route.fulfill({ status: 400, json: error('invalid_request') });
  });
  await page.goto('/signup');
  const username = page.getByLabel('Username', { exact: true });
  const password = page.getByLabel('Password', { exact: true });
  const submit = page.getByRole('button', { name: 'Create employee account' });
  await expect(username).toHaveAttribute('placeholder', '3–64 characters');
  await expect(password).toHaveAttribute('placeholder', '12–128 UTF-8 bytes');
  await expect(username).toHaveAccessibleDescription('');
  await expect(password).toHaveAccessibleDescription('');
  await expect(page.locator('.signup-panel .field-hint')).toHaveCount(0);

  await password.fill('short');
  await page.getByLabel('Confirm password', { exact: true }).fill('short');
  await submit.click();
  await expect(username).toBeFocused();
  await expect(username).toHaveAccessibleDescription('Enter a username.');
  await expect(password).toHaveAccessibleDescription(
    'Use a nonblank password of 12–128 UTF-8 bytes.',
  );
  expect(submissions).toBe(0);

  await fill(page);
  await username.fill('_invalid');
  await submit.click();
  await expect(page.getByRole('alert')).toContainText('starts with a letter or digit');
  expect(submissions).toBe(1);
});

test('keeps mobile signup accessible in both palettes', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  for (const colorScheme of ['light', 'dark'] as const) {
    await page.emulateMedia({ colorScheme });
    await page.goto('/signup');
    await expect(
      page.getByRole('heading', { name: 'Create your account' }),
    ).toBeVisible();
    await expect(page.locator('html')).toHaveAttribute('data-theme', colorScheme);
    const results = await new AxeBuilder({ page })
      .withTags(['wcag2a', 'wcag2aa', 'wcag21aa'])
      .analyze();
    expect(results.violations).toEqual([]);
  }
});

test('fits signup at the desktop reference size', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/signup');
  await expect(page.getByRole('heading', { name: 'Create your account' })).toBeVisible();
  await expect(page.getByRole('contentinfo')).toBeInViewport({ ratio: 1 });
  expect(await page.locator('html').evaluate((element) => element.scrollHeight)).toBe(
    720,
  );
});

test('handles feature-gated registration (HTTP 404) without showing success', async ({
  page,
}) => {
  await page.route('**/api/auth/signup', (route) =>
    route.fulfill({ status: 404, json: error('not_found') }),
  );
  await page.goto('/signup');
  await fill(page);
  await page.getByRole('button', { name: 'Create employee account' }).click();
  await expect(page.getByRole('alert')).toContainText('Self-registration is not enabled');
  await expect(page.getByRole('heading', { name: 'Account created' })).toHaveCount(0);
});
