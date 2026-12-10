import { mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test as setup } from "@playwright/test";
import { ACCOUNT_FILE, STORAGE_STATE } from "./support/account.js";

// Konto testowe na całe uruchomienie: rejestracja przez formularz z akceptacją polityki prywatności.
setup("rejestracja konta ze zgodą na politykę prywatności", async ({ page }) => {
  // Pliki z poprzedniego uruchomienia wskazują konto, które teardown już usunął.
  rmSync(path.dirname(ACCOUNT_FILE), { recursive: true, force: true });
  const account = {
    email: `e2e-${Date.now()}-${Math.random().toString(36).slice(2, 8)}@example.com`,
    password: "Testowe-Haslo-1!",
  };

  await page.goto("/");
  await page.getByRole("button", { name: "Nie masz konta? Zarejestruj się" }).click();
  await expect(page.getByRole("heading", { name: "Rejestracja" })).toBeVisible();

  await page.locator('input[type="email"]').fill(account.email);
  await page.locator('input[type="password"]').fill(account.password);
  await expect(page.getByRole("list", { name: "Zasady hasła" })).not.toContainText("(niespełnione)");

  // Bez zgody konto nie powstaje.
  await page.getByRole("button", { name: "Zarejestruj się" }).click();
  await expect(page.getByRole("alert")).toHaveText("Zaakceptuj politykę prywatności, aby założyć konto.");
  await expect(page).toHaveURL(/\/$/);

  await page.getByRole("checkbox", { name: /Polityką prywatności/ }).check();
  await page.getByRole("button", { name: "Zarejestruj się" }).click();

  await expect(page).toHaveURL(/\/dashboard$/);
  await expect(page.getByRole("navigation", { name: "Menu główne" })).toBeVisible();

  mkdirSync(path.dirname(ACCOUNT_FILE), { recursive: true });
  writeFileSync(ACCOUNT_FILE, JSON.stringify(account));
  await page.context().storageState({ path: STORAGE_STATE });
});
