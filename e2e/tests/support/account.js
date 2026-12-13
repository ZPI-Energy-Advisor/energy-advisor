import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const authDir = path.resolve(here, "../../.auth");

// Sesja przeglądarki po rejestracji (localStorage z tokenami) i dane logowania konta testowego.
export const STORAGE_STATE = path.join(authDir, "sesja.json");
export const ACCOUNT_FILE = path.join(authDir, "konto.json");

// Przykładowe pliki, które aplikacja podaje użytkownikom na ekranie importu: 30 dni października 2026.
export const SAMPLES_DIR = path.resolve(here, "../../../frontend/public/samples");
export const METER_SAMPLE = path.join(SAMPLES_DIR, "przyklad-licznik-30-dni.csv");
export const DEVICES_SAMPLE = path.join(SAMPLES_DIR, "przyklad-urzadzenia-30-dni.json");

// Profil używany w testach: TAURON z G12. Taryfa zwykła (nie dynamiczna), więc wyniki nie zależą od cen RCE,
// których na świeżej bazie w CI nie ma.
export const PROFILE = {
  base_info: {
    type_of_property: "single_family_house",
    year_of_construction: 2005,
    heating_area_m2: 120,
    number_of_residents: 3,
    town: "Wrocław",
    postal_code: "50-370",
    distribution_operator: "TAURON",
    phase_type: "3_phase",
    contracted_power_kw: 11,
    billing_cycle: 2,
    billing_period_start_date: "2026-10-01",
    location: null,
  },
  consumption_and_tariff: { tariff_type: "G12", dynamic_price: false },
  pv_config: { mode: "none" },
};

export function readAccount() {
  return JSON.parse(readFileSync(ACCOUNT_FILE, "utf8"));
}

function accessToken() {
  const state = JSON.parse(readFileSync(STORAGE_STATE, "utf8"));
  const entries = state.origins.flatMap((origin) => origin.localStorage);
  return entries.find((entry) => entry.name === "access_token")?.value;
}

// Przygotowanie danych przez API tym samym kontem co przeglądarka (bez klikania kroków, których test nie sprawdza).
export async function saveProfileByApi(request, profile = PROFILE) {
  const response = await request.put("/api/v1/users/me/profile", {
    data: profile,
    headers: { Authorization: `Bearer ${accessToken()}` },
  });
  if (!response.ok()) {
    throw new Error(`Zapis profilu przez API: ${response.status()} ${await response.text()}`);
  }
}
