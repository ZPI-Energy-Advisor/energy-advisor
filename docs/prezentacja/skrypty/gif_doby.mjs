// Klatki do GIF-a: przebieg planu idealnego 25.05.2026, co 15 minut czasu symulacji, element „Dom” (node gif_doby.mjs).
import { mkdirSync } from "node:fs";
import { api, launch, login, OUT, sleep } from "./cdp.mjs";

const DAY = "2026-05-25";
const STEP_MIN = Number(process.argv[2] || 15);
mkdirSync(`${OUT}\\klatki`, { recursive: true });

const page = await launch({ width: 1440, height: 900, scale: 1.5 });
const session = await login(page);
let plan = await api(session.token, "GET", `/planning/plans?date=${DAY}`);
if (plan.status !== "approved") plan = await api(session.token, "POST", `/planning/plans/${plan.id}/approve`);
console.log("plan", plan.plan_date, plan.status, plan.cost_before, "->", plan.cost_after);

const run = await api(session.token, "POST", "/home/plan-runs", { plan_id: plan.id });
console.log("przebieg", run.status, run.horizon_end);
await api(session.token, "PUT", "/home/clock", { running: false, speed: 288 });

const minutesOf = (iso) => Number(iso.slice(11, 13)) * 60 + Number(iso.slice(14, 16));
let frame = 0;
for (let target = 0; target < 24 * 60; target += STEP_MIN) {
  if (target > 0) {
    await api(session.token, "PUT", "/home/clock", { running: true });
    for (;;) {
      const state = await api(session.token, "GET", "/home/state");
      const sim = state.clock.sim_time;
      if (sim.slice(0, 10) !== DAY || minutesOf(sim) >= target) break;
      await sleep(250);
    }
    await api(session.token, "PUT", "/home/clock", { running: false });
  }
  await page.goto("/home");
  await page.waitText("Czas symulacji", 60000);
  await sleep(2500);
  await page.shot(`klatki\\klatka_${String(frame).padStart(3, "0")}`, `document.querySelector('section[aria-label="Dom"]')`, { pad: 8 });
  frame += 1;
}
await page.close();
console.log("klatek:", frame);
