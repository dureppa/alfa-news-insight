import { expect, test } from "@playwright/test";
import { createNote, createProfile, reopenNote } from "./helpers";

test("profile and note persist through the PostgreSQL-backed API", async ({ page }) => {
  await createProfile(page);
  await createNote(page, "Заметка PostgreSQL");
  await page
    .getByRole("textbox", { name: "Свой текст", exact: true })
    .fill("Проверка SQL-хранилища");
  await expect(
    page.getByRole("dialog", { name: "Заметки", exact: true }).getByRole("status"),
  ).toContainText("Сохранено автоматически");
  await reopenNote(page, "Заметка PostgreSQL");
  await expect(page.getByRole("textbox", { name: "Свой текст", exact: true })).toHaveValue(
    "Проверка SQL-хранилища",
  );
});
