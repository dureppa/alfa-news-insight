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
