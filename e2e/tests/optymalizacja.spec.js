import { expect, test } from "@playwright/test";
import { DEVICES_SAMPLE, saveProfileByApi } from "./support/account.js";

const menu = (page) => page.getByRole("navigation", { name: "Menu główne" });

// Optymalizacja okresu: plik urządzeń z 30 dni, plan idealny każdego dnia liczony w tle i wynik z oszczędnością.
test("optymalizacja: plan idealny dla całego okresu pliku urządzeń", async ({ page, request }) => {
  // Profil (operator i taryfa) jest warunkiem optymalizacji, ale jego formularz sprawdza inny test.
  await saveProfileByApi(request);

  await test.step("import pliku urządzeń (JSON)", async () => {
    await page.goto("/upload");
    await page.locator('input[type="file"]').setInputFiles(DEVICES_SAMPLE);
    await page.getByRole("button", { name: "Wyślij na serwer" }).click();
    await expect(page.getByRole("heading", { name: "Sukces!" })).toBeVisible({ timeout: 60_000 });
  });

  await test.step("wybór okresu i taryfy z profilu", async () => {
    await menu(page).getByRole("link", { name: "Optymalizacja" }).click();
    await expect(page.getByRole("heading", { name: "Wybierz okres" })).toBeVisible();

    await page.getByRole("button", { name: "Cały okres pliku" }).click();
    await expect(page.getByText(/Wybrany okres:/)).toContainText("01.10–30.10 (30 dni)");
    await expect(page.getByRole("combobox", { name: "Grupa taryfowa" })).toHaveValue("G12");
    await expect(page.getByRole("button", { name: "Zwykła" })).toHaveAttribute("aria-pressed", "true");
  });

  await test.step("liczenie w tle i wynik", async () => {
    await page.getByRole("button", { name: "Policz plan idealny okresu" }).click();

    // Liczenie trwa kilka sekund (w CI dłużej); strona sama odpytuje o postęp.
    await expect(page.getByText("Policzone dni")).toBeVisible({ timeout: 120_000 });
    await expect(page.getByText(/Liczenie nie powiodło się/)).toHaveCount(0);
    await expect(page.getByText(/dni bez planu/)).toHaveCount(0);

    const dayRows = page.getByRole("region", { name: "Dni okresu" }).locator("tbody tr");
    await expect(dayRows).toHaveCount(30);
    await expect(page.getByText("Cały dom z planem idealnym")).toBeVisible();
    await expect(page.getByRole("button", { name: "Przelicz ponownie" })).toBeVisible();
  });
});
