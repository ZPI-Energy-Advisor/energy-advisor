// Slajd 6: optymalizacja pliku urządzeń z licznika z 1_licznik_Tauron_2025.csv na G13 z ceną dynamiczną (node zrzut_6.mjs).
import { launch, login, selectFile, sleep } from "./cdp.mjs";

const CONTENT = `document.querySelector("div.overflow-y-auto.h-full > div")`;
const page = await launch();
const session = await login(page);
await selectFile(page, session, "2_urzadzenia_z_licznika.json");
await page.goto("/schedule");
await page.waitText("Wybierz okres");
await page.setValue('select[aria-label="Grupa taryfowa"]', "G13");
await page.clickText("Z ceną dynamiczną");
await page.clickText("Cały okres pliku");
await page.clickText("Pokaż wynik");
await page.waitText("Podsumowanie okresu", 180000);
await sleep(3000);
await page.shot("slajd6_podsumowanie_okresu_v2", `document.querySelector('section[aria-label="Podsumowanie okresu"]')`);
await page.shot("slajd6_optymalizacja_caly_ekran_v2", CONTENT);
await page.close();
