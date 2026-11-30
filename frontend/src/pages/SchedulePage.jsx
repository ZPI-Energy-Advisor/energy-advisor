import { useCallback, useEffect, useState } from "react";
import { FiCalendar, FiRefreshCw, FiShuffle } from "react-icons/fi";
import apiClient from "../api/client";
import DateRangePicker from "../components/DateRangePicker";
import DataContextBar from "../components/DataContextBar";
import HouseBillTable from "../components/HouseBillTable";
import MoreInfo from "../components/MoreInfo";
import { useEnergyFiles } from "../hooks/useEnergyFiles";
import { randomDay, rangeText, weekdayName } from "../utils/dateRange";
import { SOURCE_TYPE_DEVICES, getApiErrorMessage, isAggregateSource } from "../utils/energyFiles";
import { choiceLabel, dynamicAllowed, isNetMetering, profileChoice, sameChoice } from "../utils/tariffChoice";
import { formatDayMonth, formatPln } from "../utils/schedule";
import { formatPercent } from "../utils/format";
import { CARD, TABLE, TABLE_BODY, TABLE_HEAD, TD, TD_NUMBER, TH, TH_NUMBER, alertClass, buttonClass } from "../components/uiStyles";

const PRESET_BUTTON = buttonClass("secondary", "sm");
const POLL_MS = 2000;
const DAYS_PER_MONTH = 30.4;
const MONTHS = [
  "styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec",
  "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień",
];

const percent = (saved, before) => (before > 0 ? formatPercent(saved / before) : undefined);
const monthName = (month) => `${MONTHS[Number(month.slice(5, 7)) - 1]} ${month.slice(0, 4)}`;
const stamp = (iso) =>
  new Date(iso).toLocaleString("pl-PL", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function StatTile({ label, value, hint, accent = false }) {
  return (
    <div className={CARD}>
      <p className="text-xs md:text-sm font-medium text-gray-500 mb-1">{label}</p>
      <div className={`text-lg md:text-2xl font-bold ${accent ? "text-emerald-700" : "text-gray-900"}`}>{value}</div>
      {hint && <p className="mt-1 text-xs text-gray-500">{hint}</p>}
    </div>
  );
}

// Taryfa do sprawdzenia: grupa operatora z profilu i umowa zwykła albo z ceną dynamiczną. Domyślnie taryfa z profilu.
function TariffPicker({ options, choice, fromProfile, netMetering, onChange }) {
  const groups = options.tariffs.map((item) => item.code);
  if (!groups.includes(choice.group)) groups.unshift(choice.group);
  const canBeDynamic = dynamicAllowed(options, choice.group, netMetering);
  const dynamicBlocked = netMetering
    ? "Przy net-meteringu nie liczymy ceny dynamicznej: system opustów bilansuje strefy, a cena dynamiczna wymaga kwadransów."
    : `Cena dynamiczna nie jest dostępna z grupą ${choice.group}.`;
  const contractClass = (active) =>
    `px-3 py-1.5 text-sm font-medium transition-colors disabled:opacity-40 ${
      active ? "bg-emerald-600 text-white" : "bg-white text-gray-700 hover:bg-gray-50"
    }`;

  return (
    <div className="space-y-2">
      <p className="text-sm font-medium text-gray-700">Taryfa</p>
      <div className="flex flex-wrap items-center gap-2">
        <select
          aria-label="Grupa taryfowa"
          className="rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm"
          value={choice.group}
          onChange={(event) => {
            const group = event.target.value;
            onChange({ group, dynamic: choice.dynamic && dynamicAllowed(options, group, netMetering) });
          }}
        >
          {groups.map((group) => (
            <option key={group} value={group}>
              {group}
              {group === fromProfile.group ? " (z profilu)" : ""}
            </option>
          ))}
        </select>
        <div className="inline-flex overflow-hidden rounded-md border border-gray-300" role="group" aria-label="Umowa">
          <button
            type="button"
            className={contractClass(!choice.dynamic)}
            aria-pressed={!choice.dynamic}
            onClick={() => onChange({ ...choice, dynamic: false })}
          >
            Zwykła
          </button>
          <button
            type="button"
            className={`${contractClass(choice.dynamic)} border-l border-gray-300`}
            aria-pressed={choice.dynamic}
            disabled={!canBeDynamic}
            title={canBeDynamic ? undefined : dynamicBlocked}
            onClick={() => onChange({ ...choice, dynamic: true })}
          >
            Z ceną dynamiczną
          </button>
        </div>
      </div>
      {!canBeDynamic && dynamicBlocked && <p className="text-xs text-gray-500">{dynamicBlocked}</p>}
      {sameChoice(choice, fromProfile) ? (
        <p className="text-xs text-gray-500">Taryfa z Twojego profilu. Wybierz inną, żeby sprawdzić, ile dałaby optymalizacja.</p>
      ) : (
        <p className="text-xs text-gray-500">
          Sprawdzasz inną taryfę niż w profilu ({choiceLabel(fromProfile)}).{" "}
          <button type="button" className="underline hover:text-gray-800" onClick={() => onChange(fromProfile)}>
            Wróć do taryfy z profilu
          </button>
        </p>
      )}
    </div>
  );
}

function Progress({ job }) {
  const share = job.days_total ? job.days_done / job.days_total : 0;
  return (
    <section className={`${CARD} space-y-2`} aria-label="Postęp liczenia">
      <p className="text-sm text-gray-700">
        Liczę plan idealny każdego dnia: <span className="font-semibold">{job.days_done} z {job.days_total}</span> dni.
      </p>
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-gray-100"
        role="progressbar"
        aria-valuenow={job.days_done}
        aria-valuemin={0}
        aria-valuemax={job.days_total}
      >
        <div className="h-full bg-emerald-500 transition-all" style={{ width: `${Math.round(share * 100)}%` }} />
      </div>
      <p className="text-xs text-gray-500">
        Liczymy w tle: możesz zamknąć ten ekran i wrócić później, wynik się zapisze. Poniżej wynik z policzonych już dni.
      </p>
    </section>
  );
}

function MonthTable({ months }) {
  return (
    <section className={CARD} aria-label="Miesiące">
      <h3 className="font-semibold text-gray-900 mb-2">Miesiąc po miesiącu</h3>
      <div className="overflow-x-auto">
        <table className={TABLE}>
          <thead className={TABLE_HEAD}>
            <tr>
              <th scope="col" className={TH}>Miesiąc</th>
              <th scope="col" className={TH_NUMBER}>Dni</th>
              <th scope="col" className={TH_NUMBER}>Bez planu</th>
              <th scope="col" className={TH_NUMBER}>Z planem</th>
              <th scope="col" className={TH_NUMBER}>Oszczędność</th>
            </tr>
          </thead>
          <tbody className={TABLE_BODY}>
            {months.map((month) => (
              <tr key={month.month}>
                <td className={TD}>{monthName(month.month)}</td>
                <td className={TD_NUMBER}>{month.days}</td>
                <td className={TD_NUMBER}>{formatPln(month.before)}</td>
                <td className={TD_NUMBER}>{formatPln(month.after)}</td>
                <td className={`${TD_NUMBER} font-medium text-emerald-700`}>
                  {formatPln(month.saving)}
                  {percent(month.saving, month.before) && (
                    <span className="ml-1 text-xs font-normal text-gray-500">({percent(month.saving, month.before)})</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function DayTable({ days, basis }) {
  const amounts = (day) =>
    basis === "house" && day.house ? [day.house.cost_before, day.house.cost_after] : [day.cost_before, day.cost_after];
  return (
    <section className={CARD} aria-label="Dni okresu">
      <h3 className="font-semibold text-gray-900">Dzień po dniu</h3>
      <p className="text-xs text-gray-500 mb-3">Te same kwoty pokaże plan idealny dnia: Plan na jutro → Wybrany dzień.</p>
      <div className="max-h-96 overflow-auto">
        <table className={TABLE}>
          <thead className={`${TABLE_HEAD} sticky top-0`}>
            <tr>
              <th scope="col" className={TH}>Dzień</th>
              <th scope="col" className={TH_NUMBER}>Bez planu</th>
              <th scope="col" className={TH_NUMBER}>Z planem</th>
              <th scope="col" className={TH_NUMBER}>Oszczędność</th>
            </tr>
          </thead>
          <tbody className={TABLE_BODY}>
            {days.map((day) => {
              const label = `${formatDayMonth(day.date)}, ${weekdayName(day.date)}`;
              if (day.error) {
                return (
                  <tr key={day.date}>
                    <td className={`${TD} whitespace-nowrap`}>{label}</td>
                    <td className={`${TD} text-xs text-gray-500`} colSpan={3}>{day.error}</td>
                  </tr>
                );
              }
              const [before, after] = amounts(day);
              return (
                <tr key={day.date}>
                  <td className={`${TD} whitespace-nowrap`}>{label}</td>
                  <td className={TD_NUMBER}>{formatPln(before)}</td>
                  <td className={TD_NUMBER}>{formatPln(after)}</td>
                  <td className={`${TD_NUMBER} font-medium text-emerald-700`}>{formatPln(before - after)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function PeriodResult({ job }) {
  const { summary } = job;
  const house = summary.basis === "house";
  const perDay = summary.saving_per_day;
  // Z rachunkiem z porównania taryf: kwoty do zapłaty z opłatami miesięcznymi, jak na ekranie Taryfy.
  const fees = house && job.tariff_bill ? job.tariff_bill.monthly_fees : null;
  const before = summary.before + (fees ?? 0);
  const after = summary.after + (fees ?? 0);
  const withPv = Boolean(summary.house?.export_before || summary.house?.export_after);
  const amountHint = !house
    ? "koszt urządzeń z planu"
    : fees != null
      ? `do zapłaty, w tym opłaty miesięczne ${formatPln(fees)}`
      : withPv
        ? "do zapłaty po odjęciu depozytu"
        : "rachunek za prąd, wszystkie urządzenia";
  return (
    <>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatTile label={house ? "Cały dom bez planu" : "Urządzenia bez planu"} value={formatPln(before)} hint={amountHint} />
        <StatTile
          label={house ? "Cały dom z planem idealnym" : "Urządzenia z planem idealnym"}
          value={formatPln(after)}
          hint={amountHint}
        />
        <StatTile label="Oszczędność" value={formatPln(summary.saving)} hint={percent(summary.saving, before)} accent />
      </div>
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
        <StatTile label="Średnio dziennie" value={perDay != null ? formatPln(perDay) : "–"} accent />
        <StatTile
          label="Średnio miesięcznie"
          value={perDay != null ? formatPln(perDay * DAYS_PER_MONTH) : "–"}
          hint="średnia dzienna × 30,4 dnia"
          accent
        />
        <StatTile
          label="Policzone dni"
          value={summary.days_counted}
          hint={summary.days_skipped ? `${summary.days_skipped} dni bez planu (np. brak cen)` : undefined}
        />
      </div>
      {summary.house && (
        <HouseBillTable
          house={summary.house}
          exportKwh={{ before: summary.house.export_kwh_before, after: summary.house.export_kwh_after }}
          monthlyFees={fees}
          footnote={`Suma planów idealnych dni okresu: bez planu to odczyty pliku razy ceny kwadransów, jak w porównaniu taryf.${withPv ? " Prąd z paneli zużyty w domu nic nie kosztuje, a nadwyżka idzie do depozytu po RCE × 1,23." : ""}`}
        />
      )}
      {summary.months.length > 1 && <MonthTable months={summary.months} />}
      <DayTable days={job.days} basis={summary.basis} />
    </>
  );
}

function startLabel(job) {
  if (!job) return "Policz plan idealny okresu";
  if (job.status === "interrupted") return "Dokończ liczenie";
  if (job.outdated) return "Przelicz z nowymi danymi";
  return "Policz ponownie";
}

// Optymalizacja okresu (ZP-155): plan idealny każdego dnia okresu, liczony w tle; te same kwoty co w planerze.
function SchedulePage() {
  const { selectedFile } = useEnergyFiles();
  // Zakres dotyczy pliku, dla którego został wybrany; nowy plik zaczyna od całego swojego okresu.
  const [range, setRange] = useState(null);
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const [isStarting, setIsStarting] = useState(false);
  const [tariffs, setTariffs] = useState(null);
  const [choice, setChoice] = useState(null);

  useEffect(() => {
    let active = true;
    apiClient
      .get("/users/me/profile")
      .then(async ({ data: profile }) => {
        const fromProfile = profileChoice(profile);
        const operator = profile?.base_info?.distribution_operator;
        if (!fromProfile || !operator) return;
        const { data: options } = await apiClient.get("/tariffs/options", { params: { operator } });
        if (active) setTariffs({ fromProfile, options, netMetering: isNetMetering(profile) });
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  const tariffChoice = choice ?? tariffs?.fromProfile ?? null;
  const fileRange = range?.fileId === selectedFile?.id ? range : null;
  const dateFrom = fileRange?.from ?? selectedFile?.data_start ?? "";
  const dateTo = fileRange?.to ?? selectedFile?.data_end ?? "";
  const isDevicesFile =
    selectedFile && !isAggregateSource(selectedFile.id) && selectedFile.source_type === SOURCE_TYPE_DEVICES;
  const fileId = isDevicesFile ? selectedFile.id : null;
  const query = JSON.stringify([fileId, dateFrom, dateTo, tariffChoice?.group ?? null, tariffChoice?.dynamic ?? null]);

  const changeRange = (changes) => setRange({ fileId: selectedFile.id, from: dateFrom, to: dateTo, ...changes });

  const params = useCallback(() => {
    const [, from, to, group, dynamic] = JSON.parse(query);
    return { from, to, ...(group ? { tariff: group, dynamic } : {}) };
  }, [query]);

  const load = useCallback(() => {
    if (!fileId || !dateFrom || !dateTo) return;
    apiClient
      .get(`/energy-files/${fileId}/ideal-period`, { params: params() })
      .then(({ data }) => {
        setJob(data ? { ...data, query } : null);
        setError(null);
      })
      .catch((loadError) => {
        setJob(null);
        setError({ message: getApiErrorMessage(loadError, "Nie udało się wczytać optymalizacji."), query });
      });
  }, [fileId, dateFrom, dateTo, params, query]);

  useEffect(() => {
    load();
  }, [load]);

  const shown = job?.query === query ? job : null;
  const running = shown?.status === "running";

  useEffect(() => {
    if (!running) return undefined;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [running, load]);

  const start = async (restart) => {
    setIsStarting(true);
    try {
      const { data } = await apiClient.post(`/energy-files/${fileId}/ideal-period`, null, {
        params: { ...params(), ...(restart ? { restart: true } : {}) },
      });
      setJob({ ...data, query });
      setError(null);
    } catch (startError) {
      setError({ message: getApiErrorMessage(startError, "Nie udało się zlecić optymalizacji."), query });
    } finally {
      setIsStarting(false);
    }
  };

  const shownError = error?.query === query ? error.message : null;
  const canStart = !running && (!shown || shown.status !== "done" || shown.outdated);
  const resultLabel = shown
    ? [tariffChoice ? choiceLabel(tariffChoice) : null, rangeText(shown.date_from, shown.date_to)].filter(Boolean).join(" · ")
    : "";

  return (
    <div className="max-w-5xl mx-auto">
      <DataContextBar
        title="Optymalizacja"
        showRange={false}
        subtitle="Sprawdź, ile zaoszczędziłbyś w wybranym okresie z przeszłości z planem idealnym na każdy dzień: tym samym,
          który pokazuje planer dla wybranego dnia (urządzenia z planu, reszta domu i prąd z paneli). Liczymy w tle i
          zapisujemy wynik, więc po policzeniu otwiera się od razu."
      />

      {!isDevicesFile ? (
        <p className="p-4 text-sm text-gray-600 bg-white rounded-lg border border-gray-100">
          Wybierz u góry pojedynczy plik urządzeń, aby zobaczyć optymalizację.
        </p>
      ) : !selectedFile.data_start || !selectedFile.data_end ? (
        <p className="p-4 text-sm text-gray-600 bg-white rounded-lg border border-gray-100">
          Ten plik urządzeń nie ma odczytów zużycia, więc nie ma okresu do optymalizacji. Wybierz inny plik.
        </p>
      ) : (
        <div className="space-y-6">
          <section className={CARD} aria-label="Okres">
            <h3 className="font-semibold text-gray-900 mb-4">Wybierz okres</h3>
            <div className="flex flex-col gap-6 md:flex-row">
              <DateRangePicker
                key={selectedFile.id}
                min={selectedFile.data_start}
                max={selectedFile.data_end}
                from={dateFrom}
                to={dateTo}
                onChange={changeRange}
              />
              <div className="flex-1 space-y-4">
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={PRESET_BUTTON}
                    onClick={() => changeRange({ from: selectedFile.data_start, to: selectedFile.data_end })}
                  >
                    <FiCalendar aria-hidden="true" /> Cały okres pliku
                  </button>
                  <button
                    type="button"
                    className={PRESET_BUTTON}
                    onClick={() => {
                      const day = randomDay(selectedFile.data_start, selectedFile.data_end);
                      changeRange({ from: day, to: day });
                    }}
                  >
                    <FiShuffle aria-hidden="true" /> Losowy dzień
                  </button>
                </div>
                {dateFrom && dateTo && (
                  <p className="text-sm text-gray-700">
                    Wybrany okres: <span className="font-semibold">{rangeText(dateFrom, dateTo)}</span>
                  </p>
                )}
                {tariffs && tariffChoice && (
                  <TariffPicker
                    options={tariffs.options}
                    choice={tariffChoice}
                    fromProfile={tariffs.fromProfile}
                    netMetering={tariffs.netMetering}
                    onChange={setChoice}
                  />
                )}
                {canStart ? (
                  <button
                    type="button"
                    onClick={() => start(Boolean(shown?.outdated) || shown?.status === "failed")}
                    disabled={isStarting || !dateFrom || !dateTo}
                    className={`${buttonClass("primary", "lg")} w-full sm:w-auto`}
                  >
                    {isStarting ? "Zlecam..." : startLabel(shown)}
                  </button>
                ) : (
                  shown?.status === "done" && (
                    <div className="flex flex-wrap items-center gap-3 text-sm text-gray-600">
                      <span>Policzone {stamp(shown.updated_at)}.</span>
                      <button
                        type="button"
                        className={buttonClass("secondary", "sm")}
                        disabled={isStarting}
                        onClick={() => start(true)}
                      >
                        <FiRefreshCw aria-hidden="true" /> Przelicz ponownie
                      </button>
                    </div>
                  )
                )}
              </div>
            </div>
          </section>

          {shownError && (
            <p className={alertClass("error")} role="alert">
              {shownError}
            </p>
          )}
          {shown?.outdated && (
            <p className={alertClass("warning")}>
              Od policzenia zmieniły się pliki, profil albo ustawienia planu. Wynik poniżej jest z danych sprzed zmiany.
            </p>
          )}
          {shown?.status === "interrupted" && (
            <p className={alertClass("warning")}>
              Liczenie zostało przerwane po {shown.days_done} z {shown.days_total} dni. Dokończ je, żeby mieć cały okres.
            </p>
          )}
          {shown?.status === "failed" && (
            <p className={alertClass("error")}>Liczenie nie powiodło się{shown.error ? `: ${shown.error}` : "."}</p>
          )}
          {running && <Progress job={shown} />}

          {shown?.summary && (
            <>
              <p className="text-sm text-gray-700">
                Wynik dla: <span className="font-semibold">{resultLabel}</span>
                {shown.pricing ? ` · ${shown.pricing}` : ""}
              </p>
              <PeriodResult job={shown} />
              <MoreInfo className="text-xs">
                <ul className="list-disc pl-5 space-y-1">
                  <li>
                    Każdy dzień to plan idealny z planera: urządzenia startują „bez planu” tak, jak w plikach, a plan
                    przesuwa je w oknach z ustawień planu, z pogodą i produkcją paneli z archiwum.
                  </li>
                  <li>
                    Pompa ciepła i bojler liczą się z modelu domu i zbiornika: bez planu termostat, z planem grzanie
                    w tańszych godzinach przy tej samej temperaturze w domu i wodzie.
                  </li>
                  <li>
                    Reszta domu to urządzenia stałe z plików tego dnia. Panele najpierw pokrywają ją, a nadwyżka idzie
                    do depozytu po RCE × 1,23.
                  </li>
                  <li>Plany dni liczone tutaj nie zmieniają planów zapisanych w planerze.</li>
                </ul>
              </MoreInfo>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export default SchedulePage;
