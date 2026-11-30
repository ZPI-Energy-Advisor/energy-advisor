// Chrome w tle sterowany przez DevTools: logowanie, klikanie i zrzuty ekranu aplikacji do prezentacji.
import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const CHROME = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const PORT = 9333;
export const APP = "http://localhost:5173";
export const API = "http://localhost:8000/api/v1";
export const OUT =
  process.env.ZRZUTY_DIR || join(process.env.USERPROFILE || ".", "Pictures", "ZPI_prezentacja_zrzuty", "zrzuty");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function launch({ width = 1440, height = 900, scale = 2 } = {}) {
  mkdirSync(OUT, { recursive: true });
  const profile = mkdtempSync(join(tmpdir(), "zpi-chrome-"));
  const chrome = spawn(CHROME, [
    "--headless=new", `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "--hide-scrollbars",
    "--no-first-run", "--no-default-browser-check", `--window-size=${width},${height}`, "about:blank",
  ], { stdio: "ignore" });
  for (let i = 0; i < 50; i++) {
    try {
      await fetch(`http://127.0.0.1:${PORT}/json/version`);
      break;
    } catch {
      await sleep(200);
    }
  }
  const tab = await (await fetch(`http://127.0.0.1:${PORT}/json/new?about:blank`, { method: "PUT" })).json();
  const ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((resolve) => ws.addEventListener("open", resolve, { once: true }));
  let next = 0;
  const pending = new Map();
  ws.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.id && pending.has(message.id)) {
      const { resolve, reject } = pending.get(message.id);
      pending.delete(message.id);
      message.error ? reject(new Error(JSON.stringify(message.error))) : resolve(message.result);
    }
  });
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++next;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
  await send("Page.enable");
  await send("Runtime.enable");
  const page = new Page(send, chrome, width, scale);
  await page.viewport(width, height);
  return page;
}

class Page {
  constructor(send, chrome, width, scale) {
    this.send = send;
    this.chrome = chrome;
    this.width = width;
    this.scale = scale;
  }

  async viewport(width, height) {
    this.width = width;
    await this.send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: this.scale, mobile: false });
  }

  async eval(expression) {
    const result = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || expression);
    return result.result.value;
  }

  async goto(path) {
    await this.send("Page.navigate", { url: APP + path });
    await sleep(1500);
  }

  async waitText(text, timeout = 60000) {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      if (await this.eval(`document.body.innerText.includes(${JSON.stringify(text)})`)) return;
      await sleep(300);
    }
    throw new Error(`Nie ma tekstu: ${text}`);
  }

  async clickText(text, selector = "button") {
    const ok = await this.eval(`(() => {
      const el = [...document.querySelectorAll(${JSON.stringify(selector)})].find((node) => node.innerText.trim() === ${JSON.stringify(text)} || node.getAttribute("aria-label") === ${JSON.stringify(text)});
      if (!el) return false; el.scrollIntoView({ block: "center" }); el.click(); return true; })()`);
    if (!ok) throw new Error(`Nie ma przycisku: ${text}`);
    await sleep(600);
  }

  async setValue(selector, value) {
    await this.eval(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      const proto = el.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, "value").set.call(el, ${JSON.stringify(value)});
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    })()`);
    await sleep(600);
  }

  // Zrzut elementu (selektor CSS albo funkcja JS zwracająca element) z marginesem; viewport rośnie, żeby element się zmieścił.
  async shot(name, target = "main", { pad = 16, height = 900 } = {}) {
    const isScript = target.startsWith("document.") || target.startsWith("[");
    const finder = isScript ? target : `document.querySelector(${JSON.stringify(target)})`;
    const size = await this.eval(`(() => { const el = ${finder}; if (!el) return null; return el.scrollHeight; })()`);
    if (size === null) throw new Error(`Nie ma elementu do zrzutu ${name}`);
    await this.viewport(this.width, Math.max(height, Math.ceil(size + 200)));
    await sleep(900);
    const box = await this.eval(`(() => { const el = ${finder}; el.scrollIntoView({ block: "start" }); const r = el.getBoundingClientRect();
      return { x: r.left, y: r.top, width: r.width, height: r.height }; })()`);
    await sleep(400);
    const clip = { x: Math.max(box.x - pad, 0), y: Math.max(box.y - pad, 0), width: box.width + 2 * pad, height: box.height + 2 * pad, scale: 1 };
    const { data } = await this.send("Page.captureScreenshot", { format: "png", clip, captureBeyondViewport: true });
    const path = join(OUT, `${name}.png`);
    writeFileSync(path, Buffer.from(data, "base64"));
    await this.viewport(this.width, height);
    console.log("zapisano", path);
  }

  async close() {
    this.chrome.kill();
  }
}

export async function login(page, credsPath = process.env.KONTO_DEMO || "C:\\ZPI\\pliki_demo\\konto_demo.json") {
  const creds = JSON.parse(readFileSync(credsPath, "utf8"));
  const response = await fetch(`${API}/auth/login`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(creds),
  });
  const auth = await response.json();
  const userId = JSON.parse(Buffer.from(auth.access_token.split(".")[1], "base64url").toString()).sub;
  await page.goto("/privacy");
  await page.eval(`localStorage.setItem("access_token", ${JSON.stringify(auth.access_token)});
    localStorage.setItem("refresh_token", ${JSON.stringify(auth.refresh_token)});
    localStorage.setItem("user", ${JSON.stringify(JSON.stringify({ id: userId, email: creds.email }))});`);
  return { token: auth.access_token, userId };
}

export async function api(token, method, path, body) {
  const response = await fetch(API + path, {
    method, headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  return response.json();
}

export async function selectFile(page, session, fileName) {
  const files = (await api(session.token, "GET", "/energy-files?page_size=100")).items;
  const file = files.find((item) => item.file_name === fileName);
  if (!file) throw new Error(`Nie ma pliku ${fileName}`);
  await page.eval(`localStorage.setItem("selected_energy_file:${session.userId}", ${JSON.stringify(file.id)})`);
  return file;
}

export { sleep };
