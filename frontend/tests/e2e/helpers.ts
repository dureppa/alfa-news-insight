import { expect, type Page } from "@playwright/test";

export async function createProfile(page: Page, keepGuide = false): Promise<void> {
  await page.goto("/");
  await expect(page.getByRole("button", { name: "Создать аккаунт", exact: true })).toBeDisabled();
  await page.getByLabel("ФИО", { exact: true }).fill("Проверка браузера");
  await page.getByRole("combobox").click();
  await page.getByRole("option").first().click();
  await page.getByRole("button", { name: "Направление", exact: true }).click();
  await page.getByRole("option", { name: "Финансы", exact: true }).click();
  await page.getByRole("button", { name: "Создать аккаунт", exact: true }).click();
  await expect(page).toHaveURL(/\/business$/);
  await page.getByRole("link", { name: "Новостная лента", exact: true }).click();
  await expect(page).toHaveURL(/\/home$/);
  const guide = page.locator("dialog.news-guide-layer");
  await expect(guide).toBeVisible();
  if (!keepGuide) await guide.getByRole("button", { name: "Пропустить", exact: true }).click();
}

export async function createNote(page: Page, title: string): Promise<void> {
  await page.goto("/notes");
  const panel = page.getByRole("dialog", { name: "Заметки", exact: true });
  await panel.getByRole("button", { name: "Создать заметку", exact: true }).click();
  await panel.getByLabel("Название заметки", { exact: true }).fill(title);
  await panel.getByRole("button", { name: "Создать", exact: true }).click();
  await expect(panel.getByRole("textbox", { name: "Свой текст", exact: true })).toBeVisible();
}

export async function reopenNote(page: Page, title: string): Promise<void> {
  await page.reload();
  await page.goto("/notes");
  await page
    .getByRole("dialog", { name: "Заметки", exact: true })
    .getByRole("button", { name: new RegExp(title) })
    .click();
}
