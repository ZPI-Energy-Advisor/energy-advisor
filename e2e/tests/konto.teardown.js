import { existsSync } from "node:fs";
import { expect, test as teardown } from "@playwright/test";
import { ACCOUNT_FILE, readAccount } from "./support/account.js";

async function logIn(page, account) {
  await page.locator('input[type="email"]').fill(account.email);
  await page.locator('input[type="password"]').fill(account.password);
  // exact: przy skonfigurowanym Google jest też przycisk „Zaloguj się przez Google”.
  await page.getByRole("button", { name: "Zaloguj się", exact: true }).click();
}

// Po testach: usunięcie konta testowego z profilu i sprawdzenie, że nie da się już na nie zalogować.
// Logowanie zamiast sesji z setupu: teardown działa też wtedy, gdy setup przerwał się po rejestracji.
teardown("usunięcie konta ze wszystkimi danymi", async ({ page }) => {
  teardown.skip(!existsSync(ACCOUNT_FILE), "Konto testowe nie powstało (setup nie przeszedł).");
  const account = readAccount();

  await page.goto("/");
  await logIn(page, account);
  await expect(page).toHaveURL(/\/dashboard$/);

  await page.getByRole("navigation", { name: "Menu główne" }).getByRole("link", { name: "Profil" }).click();
  const section = page.getByRole("region", { name: "Usuń konto" });
  const deleteButton = section.getByRole("button", { name: "Usuń konto" });
  await expect(deleteButton).toBeDisabled();
  await section.getByLabel(/żeby potwierdzić/).fill(account.email);
  await deleteButton.click();

  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("status")).toHaveText("Konto i wszystkie dane zostały usunięte.");

  await logIn(page, account);
  await expect(page.getByRole("alert")).toHaveText("Nieprawidłowy adres e-mail, hasło lub sposób logowania.");
  await expect(page).toHaveURL(/\/$/);
});
