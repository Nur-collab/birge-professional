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

async function getLayout(page) {
  return page.evaluate(() => {
    const rect = (selector) => document.querySelector(selector).getBoundingClientRect();
    const sticky = rect('.trip-sticky-bar');
    const cta = rect('.trip-chat-cta');
    const chat = rect('.trip-chat');
    return {
      scrollY: window.scrollY,
      stickyBottom: sticky.bottom,
      ctaTop: cta.top,
      chatTop: chat.top,
    };
  });
}

test('passenger CTA scrolls to chat below sticky and Chat mount keeps the page at the top', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const auth = readAuth();
  await openAuthenticatedApp(page, auth);

  await page.goto(`/trips/${auth.passengerTripId}`);
  const cta = page.getByRole('button', { name: 'Написать водителю' });
  await expect(cta).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('.chat-messages')).toBeVisible();
  await dismissAcceptedCard(page);

  const initial = await getLayout(page);
  // Chat must not scroll the document when it mounts.
  expect(initial.scrollY).toBe(0);
  expect(initial.ctaTop).toBeGreaterThan(initial.stickyBottom);
  expect(initial.chatTop).toBeGreaterThan(initial.stickyBottom);

  await cta.click();

  await expect.poll(async () => (await getLayout(page)).scrollY, {
    timeout: 5_000,
  }).toBeGreaterThan(0);
  await expect(page.locator('.trip-chat input')).toBeFocused();
  await expect.poll(async () => {
    const layout = await getLayout(page);
    return layout.chatTop - layout.stickyBottom;
  }, { timeout: 5_000 }).toBeGreaterThan(0);
});
