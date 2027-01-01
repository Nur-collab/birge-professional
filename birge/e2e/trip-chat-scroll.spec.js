import { readFileSync } from 'node:fs';
import { expect, test } from '@playwright/test';

function readAuth() {
  return JSON.parse(
    readFileSync(new URL('./.auth.json', import.meta.url), 'utf8'),
  );
}

async function openAuthenticatedApp(page, auth) {
  await page.goto('/');
  await page.getByRole('button', { name: 'Войти по номеру и паролю' }).click();
  await page.getByRole('tab', { name: 'По паролю' }).click();
  await page.locator('#login-phone').fill(auth.tripPhone);
  await page.locator('#login-password').fill(auth.tripPassword);
  await page.getByRole('button', { name: 'Войти по паролю' }).click();
  await expect(page.getByRole('button', {
    name: 'Найти водителя',
  })).toBeVisible({ timeout: 15_000 });
}

async function dismissAcceptedCard(page) {
  const card = page.getByRole('dialog', { name: 'Поездка подтверждена' });
  if (!(await card.isVisible())) return;
  await card.getByRole('button', { name: 'Закрыть карточку поездки' }).click();
  await expect(card).toBeHidden();
}

test('trip screen hides mobile bottom nav, defaults to Trip tab without auto-scroll, and switches cleanly to Chat tab', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const auth = readAuth();
  await openAuthenticatedApp(page, auth);

  await page.goto(`/trips/${auth.passengerTripId}`);
  const tripTab = page.getByRole('tab', { name: 'Поездка' });
  const chatTab = page.getByRole('tab', { name: /Чат/ });
  await expect(tripTab).toBeVisible({ timeout: 15_000 });
  await dismissAcceptedCard(page);

  // Global bottom nav must be hidden on the trip screen.
  await expect(page.locator('.bottom-nav')).toHaveCount(0);
  // Chat mount must not scroll the document while on the Trip tab.
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await expect(tripTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.chat-messages')).toBeHidden();

  await chatTab.click();
  await expect(chatTab).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('.chat-messages')).toBeVisible();
  const chatLayout = await page.evaluate(() => ({
    stickyBottom: document.querySelector('.trip-sticky-bar').getBoundingClientRect().bottom,
    chatTop: document.querySelector('#trip-chat').getBoundingClientRect().top,
  }));
  expect(chatLayout.chatTop).toBeGreaterThanOrEqual(chatLayout.stickyBottom);
});
