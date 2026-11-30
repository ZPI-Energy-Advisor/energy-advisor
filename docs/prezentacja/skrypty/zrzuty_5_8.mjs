// Poprawiony zrzut slajdu 5 i zrzuty symulacji do slajdu 8 (node zrzuty_5_8.mjs).
import { api, launch, login, selectFile, sleep } from "./cdp.mjs";

const CONTENT = `document.querySelector("div.overflow-y-auto.h-full > div")`;
const byText = (selector, text) =>
  `[...document.querySelectorAll(${JSON.stringify(selector)})].find((el) => el.innerText.includes(${JSON.stringify(text)}))`;

const page = await launch();
const session = await login(page);

// Slajd 5: kafle i porównanie taryf, z narysowanym wykresem.
await selectFile(page, session, "1_licznik_Tauron_2025.csv");
await page.goto("/tariffs");
await page.waitText("G13 z ceną dynamiczną", 120000);
await sleep(8000);
await page.shot("slajd5_taryfy", CONTENT);
await page.shot("slajd5_porownanie_taryf", byText("div.rounded-lg, section", "Porównanie taryf"));
await page.shot("slajd5_kafle", `${byText("p", "MOŻESZ ZAOSZCZĘDZIĆ")}?.closest("div.grid") ?? ${byText("div.grid", "Najtańsza")}`);

// Slajd 8: przebieg planu idealnego 1 maja zatrzymany o 13:15.
const plan = await api(session.token, "GET", "/planning/plans?date=2026-05-01");
const run = await api(session.token, "POST", "/home/plan-runs", { plan_id: plan.id });
console.log("przebieg:", run.status, run.plan_date);
for (const stop of ["10:00", "13:15"]) {
  for (;;) {
    const state = await api(session.token, "GET", "/home/state");
    if (state.clock.sim_time.slice(11, 16) >= stop) break;
    await sleep(1500);
  }
  await api(session.token, "PUT", "/home/clock", { running: false });
  await page.goto("/home");
  await page.waitText("Czas symulacji", 60000);
  await sleep(6000);
  const label = stop.replace(":", "");
  await page.shot(`slajd8_dom_${label}_caly`, CONTENT);
  await page.shot(`slajd8_dom_${label}_przekroj`, `document.querySelector('[aria-label="Przekrój domu"]') ?? ${byText("section, div.rounded-lg", "na dworze")}`);
  await api(session.token, "PUT", "/home/clock", { running: true });
}
await api(session.token, "PUT", "/home/clock", { running: false });
await page.close();
