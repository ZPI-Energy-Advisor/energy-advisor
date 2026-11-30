import { launch, login, selectFile, sleep } from "./cdp.mjs";

const page = await launch();
const session = await login(page);
await selectFile(page, session, "1_licznik_Tauron_2025.csv");
await page.goto("/tariffs");
await page.waitText("G13 z ceną dynamiczną", 120000);
await sleep(4000);
await page.shot("slajd5_kafle", `[...document.querySelectorAll("div.grid")]
  .filter((el) => /twoja taryfa/i.test(el.innerText) && /najtańsza/i.test(el.innerText) && /zaoszczędzić/i.test(el.innerText))
  .sort((a, b) => a.scrollHeight - b.scrollHeight)[0]`);
await page.close();
