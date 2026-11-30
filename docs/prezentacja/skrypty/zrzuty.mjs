// Zrzuty do slajdów 4-7 z konta demo (node zrzuty.mjs).
import { launch, login, selectFile, sleep } from "./cdp.mjs";

const CONTENT = `document.querySelector("div.overflow-y-auto.h-full > div")`;
const section = (label) => `document.querySelector('section[aria-label="${label}"]')`;
const byText = (selector, text) =>
  `[...document.querySelectorAll(${JSON.stringify(selector)})].find((el) => el.innerText.includes(${JSON.stringify(text)}))`;

const page = await launch();
const session = await login(page);

// Slajd 4: prawdziwy plik z licznika.
await selectFile(page, session, "1_licznik_Tauron_2025.csv");
await page.goto("/dashboard");
await page.waitText("Całkowite zużycie");
await sleep(2500);
await page.shot("slajd4_pulpit_okno", "#root", { pad: 0 });
await page.shot("slajd4_pulpit", CONTENT);
await page.goto("/upload");
await page.waitText("Twoje pliki");
await page.shot("slajd4_import_pliki", byText("section, div.rounded-lg", "Twoje pliki"));

// Slajd 5: analiza taryf na tym pliku (profil G11).
await page.goto("/tariffs");
await page.waitText("G13 z ceną dynamiczną", 120000);
await sleep(2500);
await page.shot("slajd5_taryfy", CONTENT);

// Slajd 6: optymalizacja pliku urządzeń z licznika na taryfie z rekomendacji.
await selectFile(page, session, "2_urzadzenia_z_licznika.json");
await page.goto("/schedule");
await page.waitText("Wybierz okres");
await page.setValue('select[aria-label="Grupa taryfowa"]', "G13");
await page.clickText("Z ceną dynamiczną");
await page.clickText("Cały okres pliku");
await page.clickText("Pokaż wynik");
await page.waitText("Podsumowanie okresu", 180000);
await sleep(2500);
await page.shot("slajd6_podsumowanie_okresu", section("Podsumowanie okresu"));
await page.shot("slajd6_optymalizacja_caly_ekran", CONTENT);

// Slajd 7: plan idealny na 1 maja 2026.
await page.goto("/plan");
await page.waitText("Wybrany dzień");
await page.clickText("Wybrany dzień");
await page.waitText("Plan idealny układamy", 60000);
await page.setValue('input[type="date"]', "2026-05-01");
await page.waitText("Plan idealny na piątek 01.05", 60000);
await sleep(3000);
await page.shot("slajd7_plan_idealny_caly", CONTENT);
await page.shot("slajd7_os_doby", `document.querySelector('[aria-label="Zachmurzenie co godzinę"]').closest("section")`);
await page.shot("slajd7_prad_z_paneli", section("Prąd z paneli"));
await page.shot("slajd7_koszty", `[...document.querySelectorAll("p")].find((p) => p.innerText.startsWith("Bez planu")).closest("div.grid")`);

await page.close();
