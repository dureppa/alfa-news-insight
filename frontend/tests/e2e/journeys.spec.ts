import { expect, test } from "@playwright/test";
import { createNote, createProfile, reopenNote } from "./helpers";

test.beforeEach(async ({ page }) => {
  await createProfile(page);
});

test("profile survives reload and the feed shows its disclaimer", async ({ page }) => {
  await page.reload();
  await expect(page.getByRole("heading", { name: "Что важно сейчас" })).toBeVisible();
  await expect(page.getByText(/Это не инвестиционная рекомендация/)).toBeVisible();
  const profile = await page.request.get("/api/profile");
  expect(profile.ok()).toBeTruthy();
  expect(await profile.json()).toMatchObject({
    name: "Проверка браузера",
    directionId: "finance",
  });
});

test("news opens a completed analysis and its saved source", async ({ page }) => {
  await page.locator("article.card h2 a").first().click();
  await expect(page).toHaveURL(/\/insights\//);
  await expect(page.getByText(/Это не инвестиционная рекомендация/)).toBeVisible();
  await expect(page.getByText(/не официальная позиция банка/).first()).toBeVisible();
  const source = page.locator('a[href^="/sources/"]').first();
  await expect(source).toBeVisible();
  const href = await source.getAttribute("href");
  expect(href).toMatch(/^\/sources\//);
  await page.goto(href!);
  await expect(page.getByText("Первоисточник", { exact: true })).toBeVisible();
  await expect(page.locator("main")).not.toContainText("Такой источник не найден");
});

test("favorite persists and appears on its own page", async ({ page }) => {
  const card = page.locator("article.card").first();
  const title = await card.locator("h2").innerText();
  await card.getByRole("button", { name: "В избранное", exact: true }).click();
  await expect(
    card.getByRole("button", { name: "Убрать из избранного", exact: true }),
  ).toHaveAttribute("aria-pressed", "true");
  await page.reload();
  await expect(
    page
      .locator("article.card")
      .first()
      .getByRole("button", { name: "Убрать из избранного", exact: true }),
  ).toBeVisible();
  await page.goto("/favorites");
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
});

test("note autosaves and restores after reload", async ({ page }) => {
  await createNote(page, "Браузерная заметка");
  await page.getByRole("textbox", { name: "Свой текст", exact: true }).fill("Сохранённый текст");
  await expect(page.getByRole("status")).toContainText("Сохранено автоматически");
  await reopenNote(page, "Браузерная заметка");
  await expect(page.getByRole("textbox", { name: "Свой текст", exact: true })).toHaveValue(
    "Сохранённый текст",
  );
});

test("save failure retains the note draft and retry saves it", async ({ page }) => {
  await createNote(page, "Повтор сохранения");
  await page.route("**/api/notes/*", async (route) => {
    if (route.request().method() === "PUT") {
      await route.fulfill({ status: 503, json: { error: "Тестовый сбой сохранения" } });
    } else await route.continue();
  });
  const editor = page.getByRole("textbox", { name: "Свой текст", exact: true });
  await editor.fill("Текст остаётся в редакторе");
  await expect(page.getByRole("alert")).toContainText("Тестовый сбой сохранения");
  await expect(editor).toHaveValue("Текст остаётся в редакторе");
  await page.unroute("**/api/notes/*");
  await page.getByRole("button", { name: "Повторить сохранение", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Сохранено автоматически");
  await reopenNote(page, "Повтор сохранения");
  await expect(page.getByRole("textbox", { name: "Свой текст", exact: true })).toHaveValue(
    "Текст остаётся в редакторе",
  );
});

test("group keeps its news when its name and purpose change", async ({ page }) => {
  const card = page.locator("article.card").first();
  const title = await card.locator("h2").innerText();
  await card.getByRole("button", { name: "Добавить в группу", exact: true }).click();
  await page.getByRole("button", { name: "Создать группу", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Создать группу", exact: true });
  await dialog.getByRole("textbox").nth(0).fill("Проверка группы");
  await dialog.getByRole("textbox").nth(1).fill("Проверить сохранение состава");
  await dialog.getByRole("button", { name: "Создать", exact: true }).click();
  await expect(dialog).not.toBeVisible();
  await page.goto("/groups");
  await page
    .getByRole("button", { name: "Редактировать группу: Проверка группы", exact: true })
    .click();
  const edit = page.getByRole("dialog", { name: "Редактирование группы", exact: true });
  await edit.getByRole("textbox").nth(0).fill("Обновлённая группа");
  await edit.getByRole("textbox").nth(1).fill("Новое описание");
  await edit.getByRole("button", { name: "Сохранить изменения", exact: true }).click();
  await page.reload();
  await page.getByRole("button", { name: /Обновлённая группа, / }).click();
  await page.getByRole("link", { name: "Перейти к группе", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Обновлённая группа", exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Новое описание", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: title, exact: true })).toBeVisible();
});

for (const viewport of [
  { width: 1280, height: 900 },
  { width: 390, height: 844 },
]) {
  test(`rating and group notices use separate corners at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    const feed = await page.request.get("/api/insights?directionId=finance");
    const { cards } = (await feed.json()) as { cards: { id: string }[] };
    for (const card of cards.slice(0, 5)) {
      const response = await page.request.post("/api/profile/history", {
        data: { insightId: card.id },
      });
      expect(response.ok()).toBeTruthy();
    }
    await page.reload();
    const prompt = page.getByRole("complementary", { name: "Оцените работу сервиса" });
    await expect(prompt).toBeVisible();
    const assertBottomRight = async () => {
      const panel = page.locator(".service-prompt");
      const rect = (await panel.boundingBox())!;
      expect(viewport.width - rect.x - rect.width).toBeCloseTo(viewport.width <= 720 ? 16 : 20, 0);
      expect(viewport.height - rect.y - rect.height).toBeCloseTo(
        viewport.width <= 720 ? 16 : 20,
        0,
      );
    };
    await assertBottomRight();
    await prompt.getByRole("button", { name: "4 звезды", exact: true }).click();
    await prompt.getByRole("button", { name: "Поделиться", exact: true }).click();
    await expect(page.getByText("Спасибо за оценку", { exact: true })).toBeVisible();
    await expect(page.locator(".service-prompt")).toHaveClass(/is-thanks/);
    await assertBottomRight();

    await page.goto("/groups");
    await page.getByRole("button", { name: "Новая группа", exact: true }).click();
    const create = page.getByRole("dialog", { name: "Создать группу", exact: true });
    await create.getByRole("textbox").nth(0).fill("Расположение уведомления");
    await create.getByRole("button", { name: "Создать", exact: true }).click();
    const notice = page
      .getByRole("status")
      .filter({ hasText: "Группа «Расположение уведомления» создана." });
    await expect(notice).toBeVisible();
    const rect = (await notice.boundingBox())!;
    const header = (await page.locator(".topbar").boundingBox())!;
    expect(rect.x).toBe(20);
    expect(rect.y - header.y - header.height).toBeCloseTo(16, 0);
    await notice.getByRole("button", { name: "Закрыть", exact: true }).click();
    await expect(notice).not.toBeVisible();
  });
}

test("sharing exposes a selectable public link when browser APIs are denied", async ({ page }) => {
  await page.evaluate(() => {
    Object.defineProperty(navigator, "share", {
      configurable: true,
      value: () => Promise.reject(new DOMException("Denied", "NotAllowedError")),
    });
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  });
  const card = page.locator("article.card").first();
  const shareResponse = page.waitForResponse((response) => response.url().endsWith("/share"));
  await card.getByRole("button", { name: "Поделиться", exact: true }).click();
  const { path } = (await (await shareResponse).json()) as { path: string };
  const input = card.getByRole("textbox", { name: "Ссылка на новость", exact: true });
  await expect(input).toBeVisible();
  await expect(input).toHaveValue(new URL(path, page.url()).href);
  expect(
    await input.evaluate(
      (element: HTMLInputElement) => element.selectionEnd! - element.selectionStart!,
    ),
  ).toBe(new URL(path, page.url()).href.length);
  await expect(card.getByText("Не удалось поделиться.", { exact: true })).not.toBeVisible();
  await page.goto(path);
  await expect(page).toHaveURL(/shared=1/);
  await expect(page.locator("main")).not.toContainText("Такая карточка не найдена");
});

test("selection menu remains below the fragment near the viewport bottom", async ({ page }) => {
  await page.locator("article.card h2 a").first().click();
  const paragraph = page.locator(".agent-text").first();
  await expect(paragraph).toBeVisible();
  await paragraph.evaluate((element) => {
    const bounds = element.getBoundingClientRect();
    window.scrollBy(0, bounds.bottom - window.innerHeight + 24);
  });
  await paragraph.evaluate((element) => {
    const range = document.createRange();
    range.selectNodeContents(element);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    element.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  });
  const popup = page.locator(".fragment-ask");
  await expect(popup).toBeVisible();
  await expect(popup.getByRole("button")).toHaveText([
    "",
    "Уточнить у агента",
    "Сохранить в заметки",
  ]);
  await expect(popup.getByRole("button").first()).toHaveAccessibleName("Закрыть");
  await expect
    .poll(async () => {
      const menu = (await popup.boundingBox())!;
      const fragment = await page.evaluate(
        () => window.getSelection()!.getRangeAt(0).getBoundingClientRect().bottom,
      );
      return Math.round(menu.y - fragment);
    })
    .toBe(10);
  const menu = (await popup.boundingBox())!;
  expect(menu.y + menu.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  await popup.getByRole("button", { name: "Закрыть", exact: true }).click();
  await expect(popup).not.toBeVisible();
});
