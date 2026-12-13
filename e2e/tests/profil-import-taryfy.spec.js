import { expect, test } from "@playwright/test";
import { METER_SAMPLE } from "./support/account.js";

const menu = (page) => page.getByRole("navigation", { name: "Menu główne" });

// Główna ścieżka nowego użytkownika: profil z fakturą → import pliku z licznika → pulpit z wykresem →
// porównanie taryf operatora z profilu na danych z pliku.
test("profil, import licznika, wykres na pulpicie i porównanie taryf", async ({ page }) => {
  await page.goto("/dashboard");

  await test.step("profil: wypełnienie formularza i zapis", async () => {
    await menu(page).getByRole("link", { name: "Profil" }).click();
    await expect(page.getByRole("heading", { name: "Profil", level: 2 })).toBeVisible();

    await page.getByLabel("Rok budowy", { exact: true }).selectOption("2005");
    await page.getByLabel("Powierzchnia ogrzewana", { exact: true }).fill("120");
    // Od minimum: profil mógł już zapisać inny test (wspólne konto), a licznik pamięta zapisaną wartość.
    const residents = page.getByRole("group", { name: "Liczba mieszkańców" });
    const fewer = residents.getByRole("button", { name: "Mniej" });
    while (await fewer.isEnabled()) await fewer.click();
    await residents.getByRole("button", { name: "Więcej" }).click();
    await residents.getByRole("button", { name: "Więcej" }).click();
    await expect(residents.locator("output")).toHaveText("3");
    await page.getByLabel("Miejscowość", { exact: true }).fill("Wrocław");
    await page.getByLabel("Kod pocztowy", { exact: true }).fill("50370");
    await expect(page.getByLabel("Kod pocztowy", { exact: true })).toHaveValue("50-370");

    await page.getByLabel("Operator dystrybucyjny", { exact: true }).selectOption("TAURON");
    await page.getByLabel("Moc umowna", { exact: true }).fill("11");
    await page.getByLabel("Początek okresu rozliczeniowego", { exact: true }).fill("2026-10-01");
    // Lista grup taryfowych przychodzi z cennika wybranego operatora.
    await page.getByRole("radio", { name: "G12", exact: true }).check();

    await page.getByRole("button", { name: "Zapisz profil" }).click();
    await expect(page.getByRole("status").filter({ hasText: "Profil zapisany." })).toBeVisible();
  });

  await test.step("profil: dane zostają po odświeżeniu strony", async () => {
    await page.reload();
    await expect(page.getByLabel("Operator dystrybucyjny", { exact: true })).toHaveValue("TAURON");
    await expect(page.getByLabel("Powierzchnia ogrzewana", { exact: true })).toHaveValue("120");
    await expect(page.getByLabel("Kod pocztowy", { exact: true })).toHaveValue("50-370");
    await expect(page.getByRole("radio", { name: "G12", exact: true })).toBeChecked();
    await expect(page.getByText("Wszystkie zmiany są zapisane.")).toBeVisible();
  });

  await test.step("import: plik CSV z licznika", async () => {
    await menu(page).getByRole("link", { name: "Import danych" }).click();
    await page.locator('input[type="file"]').setInputFiles(METER_SAMPLE);
    await expect(page.getByText("przyklad-licznik-30-dni.csv").first()).toBeVisible();
    await page.getByRole("button", { name: "Wyślij na serwer" }).click();

    await expect(page.getByRole("heading", { name: "Sukces!" })).toBeVisible({ timeout: 60_000 });
  });

  await test.step("pulpit: koszt, zużycie i wykres z danych pliku", async () => {
    await page.getByRole("button", { name: "Przejdź do pulpitu" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByText(/Szacowany koszt w okresie \(taryfa G12/)).toBeVisible();
    await expect(page.getByText("Całkowite zużycie")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Profil zużycia energii" })).toBeVisible();
    // Wykres Recharts rysuje się jako SVG ze słupkami/liniami dopiero, gdy są dane.
    await expect(page.locator(".recharts-surface").first()).toBeVisible();
  });

  await test.step("taryfy: porównanie z taryfą z profilu", async () => {
    await menu(page).getByRole("link", { name: "Taryfy" }).click();
    await expect(page.getByText("Taryfy operatora TAURON Dystrybucja z Twojego profilu")).toBeVisible();

    const ownTariff = page.getByRole("region", { name: "Twoja taryfa" });
    await expect(ownTariff).toContainText("G12", { timeout: 60_000 });
    await expect(ownTariff).toContainText("zł");
    await expect(page.getByRole("region", { name: "Najtańsza" })).toContainText("zł");
    await expect(page.getByRole("heading", { name: "Porównanie taryf" })).toBeVisible();
    await expect(page.getByRole("group", { name: "Grupa G11", exact: true })).toBeVisible();
    await expect(page.getByRole("group", { name: "Grupa G12", exact: true })).toBeVisible();
  });
});
