import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import apiClient from "../api/client";
import SchedulePage from "./SchedulePage";
import { EnergyFileContext } from "../context/energyFileContext";
import { SOURCE_TYPE_DEVICES } from "../utils/energyFiles";

const FILE = {
  id: "f1",
  file_name: "dom.json",
  source_type: SOURCE_TYPE_DEVICES,
  data_start: "2026-10-19",
  data_end: "2026-10-21",
};

const HOUSE_DAY = {
  rest_kwh: 6, plan_kwh: 10, rest_grid: 3, plan_grid_before: 9, plan_grid_after: 4, grid_before: 12, grid_after: 7,
  export_before: 2, export_after: 1, cost_before: 10, cost_after: 6,
};

const day = (date, overrides = {}) => ({
  date, cost_before: 8, cost_after: 3, house: HOUSE_DAY, export_kwh_before: 5, export_kwh_after: 2, error: null,
  ...overrides,
});

const JOB = {
  id: "j1",
  status: "done",
  date_from: "2026-10-19",
  date_to: "2026-10-20",
  pricing: "TAURON, G13 z ceną dynamiczną",
  days_total: 2,
  days_done: 2,
  outdated: false,
  created_at: "2026-11-30T19:00:00Z",
  updated_at: "2026-11-30T19:05:00Z",
  error: null,
  summary: {
    days_counted: 2,
    days_skipped: 0,
    basis: "house",
    devices_before: 16,
    devices_after: 6,
    before: 20,
    after: 12,
    saving: 8,
    saving_per_day: 4,
    house: {
      ...Object.fromEntries(Object.entries(HOUSE_DAY).map(([key, value]) => [key, value * 2])),
      export_kwh_before: 10,
      export_kwh_after: 4,
    },
    months: [{ month: "2026-10", days: 2, before: 20, after: 12, saving: 8 }],
  },
  days: [day("2026-10-19"), day("2026-10-20")],
};

const renderPage = (file = FILE) =>
  render(
    <MemoryRouter>
      <EnergyFileContext.Provider
        value={{
          isReady: true,
          selectedFile: file,
          selectedFileId: file.id,
          files: [file],
          filesError: null,
          isLoadingFiles: false,
          reload: vi.fn(),
        }}
      >
        <SchedulePage />
      </EnergyFileContext.Provider>
    </MemoryRouter>,
  );

const PROFILE = { base_info: { distribution_operator: "PGE" }, consumption_and_tariff: { tariff_type: "G12", dynamic_price: false } };
const OPTIONS = {
  tariffs: [{ code: "G11" }, { code: "G12" }, { code: "G12w" }],
  dynamic_offer: { distribution_groups: ["G11", "G12"] },
};

const mockGet = (job) =>
  vi.spyOn(apiClient, "get").mockImplementation(async (url) => {
    if (url === "/users/me/profile") return { data: PROFILE };
    if (url === "/tariffs/options") return { data: OPTIONS };
    return { data: typeof job === "function" ? job() : job };
  });

afterEach(() => vi.restoreAllMocks());

describe("SchedulePage", () => {
  it("ma tytuł optymalizacji i opis planu idealnego na każdy dzień", () => {
    mockGet(null);
    renderPage();

    expect(screen.getByRole("heading", { name: "Optymalizacja" })).toBeTruthy();
    expect(screen.getByText(/z planem idealnym na każdy dzień/)).toBeTruthy();
  });

  it("gotowy wynik otwiera się od razu: rachunek całego domu, średnie, miesiące i dni", async () => {
    const get = mockGet(JOB);
    renderPage();

    expect(await screen.findByText("Cały dom bez planu")).toBeTruthy();
    expect(get).toHaveBeenCalledWith("/energy-files/f1/ideal-period", {
      params: { from: "2026-10-19", to: "2026-10-21", tariff: "G12", dynamic: false },
    });
    expect(screen.getByText("Średnio dziennie").parentElement.textContent).toContain("4,00 zł");
    expect(screen.getByText("Średnio miesięcznie").parentElement.textContent).toContain("121,60 zł");
    const bill = screen.getByRole("region", { name: "Rachunek całego domu" });
    const total = within(bill).getByText("Do zapłaty po odjęciu depozytu").closest("tr");
    expect(within(total).getByText("20,00 zł")).toBeTruthy();
    const days = screen.getByRole("region", { name: "Dni okresu" });
    expect(within(days).getByText("19.10, poniedziałek")).toBeTruthy();
    expect(screen.getByRole("button", { name: /Przelicz ponownie/ })).toBeTruthy();
  });

  it("bez wyniku zleca liczenie w tle i pokazuje postęp, a potem wynik", async () => {
    let current = null;
    mockGet(() => current);
    const post = vi.spyOn(apiClient, "post").mockImplementation(async () => {
      current = { ...JOB, status: "running", days_done: 1, summary: { ...JOB.summary, months: [] }, days: [day("2026-10-19")] };
      return { data: current };
    });
    renderPage();

    fireEvent.click(await screen.findByRole("button", { name: "Policz plan idealny okresu" }));

    expect(await screen.findByText(/Liczę plan idealny każdego dnia/)).toBeTruthy();
    expect(post).toHaveBeenCalledWith("/energy-files/f1/ideal-period", null, {
      params: { from: "2026-10-19", to: "2026-10-21", tariff: "G12", dynamic: false },
    });
    current = JOB;
    await waitFor(() => expect(screen.queryByText(/Liczę plan idealny każdego dnia/)).toBeNull(), { timeout: 4000 });
    expect(screen.getByText("Cały dom z planem idealnym")).toBeTruthy();
  });

  it("przerwane liczenie można dokończyć, a nieaktualny wynik przeliczyć od nowa", async () => {
    mockGet({ ...JOB, status: "interrupted", days_done: 1, days: [day("2026-10-19")] });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ data: { ...JOB, status: "running" } });
    renderPage();

    expect(await screen.findByText(/przerwane po 1 z 2 dni/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Dokończ liczenie" }));
    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][2].params.restart).toBeUndefined();
  });

  it("nieaktualny wynik: ostrzeżenie i przeliczenie z restart", async () => {
    mockGet({ ...JOB, outdated: true });
    const post = vi.spyOn(apiClient, "post").mockResolvedValue({ data: { ...JOB, status: "running" } });
    renderPage();

    expect(await screen.findByText(/zmieniły się pliki, profil albo ustawienia planu/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Przelicz z nowymi danymi" }));
    await waitFor(() => expect(post).toHaveBeenCalled());
    expect(post.mock.calls[0][2].params.restart).toBe(true);
  });

  it("dom bez paneli: rachunek wszystkich urządzeń bez wierszy depozytu", async () => {
    const house = { ...JOB.summary.house, export_before: 0, export_after: 0, export_kwh_before: 0, export_kwh_after: 0 };
    mockGet({ ...JOB, summary: { ...JOB.summary, house } });
    renderPage();

    const bill = await screen.findByRole("region", { name: "Rachunek całego domu" });
    expect(within(bill).getByText("Do zapłaty razem")).toBeTruthy();
    expect(within(bill).queryByText("Oddanie nadwyżki z paneli do depozytu")).toBeNull();
    expect(screen.getAllByText("rachunek za prąd, wszystkie urządzenia")).toHaveLength(2);
  });

  it("z rachunkiem z porównania taryf kwoty są do zapłaty z opłatami miesięcznymi, jak na ekranie Taryfy", async () => {
    const tariff_bill = { label: "G13 z ceną dynamiczną", payable_gross: 71.99, energy_cost: 20, monthly_fees: 51.99 };
    mockGet({ ...JOB, tariff_bill });
    renderPage();

    expect((await screen.findByText("Cały dom bez planu")).parentElement.textContent).toContain("71,99 zł");
    expect(screen.getByText("Cały dom z planem idealnym").parentElement.textContent).toContain("63,99 zł");
    const bill = screen.getByRole("region", { name: "Rachunek całego domu" });
    const total = within(bill).getByText("Do zapłaty z opłatami miesięcznymi").closest("tr");
    expect(within(total).getByText("71,99 zł")).toBeTruthy();
  });

  it("dzień bez planu pokazuje powód zamiast kwot", async () => {
    mockGet({ ...JOB, days: [day("2026-10-19"), { date: "2026-10-20", error: "Brak cen dynamicznych." }] });
    renderPage();

    const days = await screen.findByRole("region", { name: "Dni okresu" });
    expect(within(days).getByText("Brak cen dynamicznych.")).toBeTruthy();
  });

  it("kalendarz zmienia okres w zapytaniu, a wybrana taryfa idzie w parametrach", async () => {
    const get = mockGet(null);
    renderPage();

    const group = await screen.findByLabelText("Grupa taryfowa");
    fireEvent.change(group, { target: { value: "G11" } });
    fireEvent.click(screen.getByRole("button", { name: "Z ceną dynamiczną" }));
    fireEvent.click(screen.getByLabelText("2026-10-20"));
    fireEvent.click(screen.getByLabelText("2026-10-20"));

    await waitFor(() =>
      expect(get).toHaveBeenCalledWith("/energy-files/f1/ideal-period", {
        params: { from: "2026-10-20", to: "2026-10-20", tariff: "G11", dynamic: true },
      }),
    );
  });

  it("plik urządzeń bez odczytów nie wysypuje strony, tylko mówi, że nie ma okresu", () => {
    mockGet(null);
    renderPage({ ...FILE, data_start: null, data_end: null });

    expect(screen.getByText(/nie ma odczytów zużycia, więc nie ma okresu do optymalizacji/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Policz plan idealny okresu" })).toBeNull();
  });
});
