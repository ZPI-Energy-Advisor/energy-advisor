import { readFileSync } from "node:fs";
const API = "http://localhost:8000/api/v1";
const [, , source, ...dates] = process.argv;
const NAME = "3_dom_demo_kwiecien_maj_2026.json";
const creds = JSON.parse(readFileSync(process.env.KONTO_DEMO || "C:/ZPI/pliki_demo/konto_demo.json", "utf8"));
const login = await (await fetch(`${API}/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ email: creds.email ?? creds.login, password: creds.password ?? creds.haslo }) })).json();
const auth = { Authorization: `Bearer ${login.access_token}` };
const call = async (method, path, body) => {
  const r = await fetch(API + path, { method, headers: { ...auth, ...(body && !(body instanceof FormData) ? { "Content-Type": "application/json" } : {}) },
    body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  if (!r.ok) return { error: r.status, text: text.slice(0, 300) };
  return text ? JSON.parse(text) : null;
};
if (source) {
  const files = await call("GET", "/energy-files");
  const list = files.files ?? files.items ?? files;
  for (const f of list) if (f.file_name === NAME) console.log("usuwam", f.id, await call("DELETE", `/energy-files/${f.id}`));
  const form = new FormData();
  form.append("file", new Blob([readFileSync(source)], { type: "application/json" }), NAME);
  const up = await call("POST", "/upload", form);
  console.log("wgrane", up.error ? up : (up.file_id ?? up.id ?? Object.keys(up)));
}
let sb = 0, sa = 0;
for (const date of dates) {
  const plan = await call("POST", "/planning/plans", { plan_date: date });
  if (plan.error) { console.log(date, plan); continue; }
  sb += plan.cost_before; sa += plan.cost_after;
  const items = plan.items.map((i) => `${i.device_id.slice(4, 6)} ${i.cost_before?.toFixed(2)}→${i.cost_after?.toFixed(2)}`).join(" | ");
  const h = plan.house; console.log(date, "SIEĆ", h.grid_before, "→", h.grid_after, "depozyt", h.export_before, "→", h.export_after, "netto", h.cost_before, "→", h.cost_after, `${Math.round(100 * plan.saving / h.grid_before)}%`, "| urz.", plan.cost_before.toFixed(2), "→", plan.cost_after.toFixed(2), `${Math.round(100 * plan.saving / plan.cost_before)}%`, " ", items);
}
console.log("RAZEM", sb.toFixed(2), "→", sa.toFixed(2), `${Math.round(100 * (sb - sa) / sb)}%`);
