import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

const apiUrl = 'http://127.0.0.1:8765';

function readAuth() {
  return JSON.parse(
    readFileSync(new URL('./.auth.json', import.meta.url), 'utf8'),
  );
}

async function loginWithPassword(page, auth, password = auth.tripPassword) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Войти по номеру и паролю' }).click();
  await page.getByRole('tab', { name: 'По паролю' }).click();
  await page.locator('#login-phone').fill(auth.tripPhone);
  await page.locator('#login-password').fill(password);
  await page.getByRole('button', { name: 'Войти по паролю' }).click();
}

async function logoutViaProfileMenu(page) {
  await page.getByRole('button', { name: /Открыть меню профиля/ }).click();
  const logoutResponsePromise = page.waitForResponse(
    (response) => response.url().includes('/api/auth/logout')
      && response.request().method() === 'POST',
  );
  await page.getByRole('dialog', { name: 'Меню профиля' })
    .getByRole('button', { name: 'Выйти', exact: true })
    .click();
  return (await logoutResponsePromise).status();
}

async function expectLoggedOut(page) {
  await expect(
    page.getByRole('heading', { level: 1, name: 'Вход в BIRGE' }),
  ).toBeVisible({ timeout: 15_000 });
  await expect.poll(async () => {
    const csrf = await page.evaluate(() => localStorage.getItem('birge_csrf_token'));
    const cookies = await page.context().cookies();
    return !csrf && !cookies.some(({ name }) => name === 'birge_refresh');
  }, { timeout: 10_000 }).toBe(true);
}

async function expectRefreshRejected(request, cookies) {
  const refresh = cookies.find(({ name }) => name === 'birge_refresh');
  const csrf = cookies.find(({ name }) => name === 'birge_csrf');
  expect(refresh).toBeTruthy();
  expect(csrf).toBeTruthy();

  const response = await request.post(`${apiUrl}/auth/refresh`, {
    headers: {
      Cookie: `birge_refresh=${refresh.value}; birge_csrf=${csrf.value}`,
      'X-CSRF-Token': csrf.value,
    },
  });
  expect(response.status()).toBe(401);
}

test('password login shows credential errors and logs out from the profile menu', async ({ page, request }) => {
  const auth = readAuth();
  await loginWithPassword(page, auth, 'wrong-password');

  const alert = page.getByRole('alert');
  await expect(alert).toBeVisible({ timeout: 15_000 });
  await expect(alert).toContainText('Неверный номер телефона или пароль');

  await page.locator('#login-password').fill(auth.tripPassword);
  await page.getByRole('button', { name: 'Войти по паролю' }).click();
  await expect(page.getByRole('button', { name: 'Найти водителя' })).toBeVisible({
    timeout: 15_000,
  });

  const cookiesBeforeLogout = await page.context().cookies();
  expect(await logoutViaProfileMenu(page)).toBe(200);
  await expectLoggedOut(page);
  await expectRefreshRejected(request, cookiesBeforeLogout);
});

test('profile menu logout revokes the session when the access token is rejected', async ({ page, request }) => {
  const auth = readAuth();
  await loginWithPassword(page, auth);
  await expect(page.getByRole('button', { name: 'Найти водителя' })).toBeVisible({
    timeout: 15_000,
  });

  let intercepted = false;
  await page.route('**/api/auth/logout', async (route) => {
    intercepted = true;
    const headers = route.request().headers();
    await route.continue({
      headers: { ...headers, authorization: 'Bearer expired.access.token' },
    });
  });

  const cookiesBeforeLogout = await page.context().cookies();
  expect(await logoutViaProfileMenu(page)).toBe(200);
  expect(intercepted).toBe(true);
  await expectLoggedOut(page);
  await expectRefreshRejected(request, cookiesBeforeLogout);
});
