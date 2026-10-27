import { expect, test, type Page } from "@playwright/test";
import { createProfile } from "./helpers";
import { feedGuideSteps, insightGuideSteps, type GuideStep } from "../../src/newsGuide";

async function assertPlacement(page: Page, steps: readonly GuideStep[]): Promise<void> {
  const dialog = page.locator("dialog.news-guide-layer");
  const id = await dialog.getAttribute("data-guide-step");
  const step = steps.find((candidate) => candidate.id === id)!;
  const target = page.locator(step.selector).first();
  await expect(target).toBeVisible();
  await expect
    .poll(async () => {
      const bounds = (await target.boundingBox())!;
      const x = Number(await dialog.locator('mask rect[fill="black"]').getAttribute("x"));
      return Math.abs(x - Math.max(4, bounds.x - 6));
    })
    .toBeLessThan(1);
  const panel = (await dialog.locator(".news-guide-panel").boundingBox())!;
  const size = page.viewportSize()!;
  expect(panel.x).toBeGreaterThanOrEqual(15);
  expect(panel.y).toBeGreaterThanOrEqual(15);
  expect(panel.x + panel.width).toBeLessThanOrEqual(size.width - 15);
  expect(panel.y + panel.height).toBeLessThanOrEqual(size.height - 15);
  const targetBounds = (await target.boundingBox())!;
  expect(targetBounds.y).toBeGreaterThanOrEqual(0);
  expect(targetBounds.y + targetBounds.height).toBeLessThanOrEqual(size.height);
}

for (const width of [1280, 390]) {
  test(`first-visit guide highlights every feed control at ${width}px and can restart`, async ({
    page,
  }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await createProfile(page, true);
    const dialog = page.locator("dialog.news-guide-layer");
    await expect(dialog).toHaveAccessibleName("Выберите ленту");
    await expect(dialog.getByText("Шаг 1 из 11", { exact: true })).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("guide-first.png") });
    const seen: string[] = [];
    while (await dialog.isVisible()) {
      seen.push((await dialog.getAttribute("data-guide-step"))!);
      await assertPlacement(page, feedGuideSteps);
      const next = dialog.getByRole("button", { name: "Далее", exact: true });
      if (await next.count()) await next.click();
      else await dialog.getByRole("button", { name: "Готово", exact: true }).click();
    }
    expect(seen).toEqual(feedGuideSteps.map((step) => step.id));
    const marks = await (await page.request.get("/api/insights/marks")).json();
    expect(marks.favorites).toEqual([]);
    expect(marks.usefulness).toEqual([]);
    expect(await (await page.request.get("/api/groups")).json()).toEqual({ groups: [] });
    await page.reload();
    await expect(page.getByRole("button", { name: "Как пользоваться", exact: true })).toBeEnabled();
    await expect(dialog).not.toBeVisible();
    if (width <= 720) await page.getByRole("button", { name: "Меню", exact: true }).click();
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.getByRole("button", { name: "Как пользоваться", exact: true }).click();
    await expect(dialog).toHaveAccessibleName("Выберите ленту");
    await dialog.getByRole("button", { name: "Закрыть гид", exact: true }).click();
    await expect(dialog).not.toBeVisible();
    await expect(page.getByRole("button", { name: "Как пользоваться", exact: true })).toBeFocused();
  });
}

test("the newest-feed guide skips unavailable hearts and supports keyboard navigation", async ({
  page,
}) => {
  await createProfile(page);
  await page.getByRole("button", { name: "Новые", exact: true }).click();
  await expect(page.getByRole("button", { name: "Как пользоваться", exact: true })).toBeEnabled();
  await page.getByRole("button", { name: "Как пользоваться", exact: true }).click();
  const dialog = page.locator("dialog.news-guide-layer");
  await expect(dialog.getByText("Шаг 1 из 9", { exact: true })).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(dialog).toHaveAccessibleName("Найдите новость");
  await page.keyboard.press("ArrowLeft");
  await expect(dialog).toHaveAccessibleName("Выберите ленту");
  await page.keyboard.press("Escape");
  await expect(dialog).not.toBeVisible();
  await expect(page.getByRole("button", { name: "Меню", exact: true })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
});

test("analysis guide explains claims, selection, sources, chat and the request without submitting actions", async ({
  page,
}) => {
  await createProfile(page);
  await page.locator("article.card h2 a").first().click();
  await expect(page.getByText("Разбор завершён", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Как пользоваться", exact: true }).click();
  const dialog = page.locator("dialog.news-guide-layer");
  const seen: string[] = [];
  while (await dialog.isVisible()) {
    seen.push((await dialog.getAttribute("data-guide-step"))!);
    await assertPlacement(page, insightGuideSteps);
    const next = dialog.getByRole("button", { name: "Далее", exact: true });
    if (await next.count()) await next.click();
    else await dialog.getByRole("button", { name: "Готово", exact: true }).click();
  }
  expect(seen).toEqual(
    expect.arrayContaining([
      "status",
      "contents",
      "claims",
      "selection",
      "sources",
      "chat",
      "request",
    ]),
  );
  await expect(page).toHaveURL(/\/insights\//);
  const marks = await (await page.request.get("/api/insights/marks")).json();
  expect(marks.favorites).toEqual([]);
  expect(marks.usefulness).toEqual([]);
});
