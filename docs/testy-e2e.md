# Testy end-to-end

Testy E2E klikają w aplikację w prawdziwej przeglądarce (Playwright, Chromium), na całym środowisku z
`docker-compose.yml`: frontend z nginx, backend, baza, workery cen i pogody, hub. Nie ma tu atrap API.
Uzupełniają testy jednostkowe (pytest, Vitest), które sprawdzają logikę bez przeglądarki (zob. [testing.md](testing.md)).

Kod jest w katalogu [e2e/](../e2e), a workflow CI w [.github/workflows/e2e.yml](../.github/workflows/e2e.yml).

## Scenariusze automatyczne

| Plik | Scenariusz | Co sprawdza |
|---|---|---|
| `konto.setup.js` | Rejestracja ze zgodą | Bez zaznaczonej zgody na politykę prywatności konto nie powstaje; po zaznaczeniu rejestracja przenosi na pulpit. Zapisuje sesję dla pozostałych testów. |
| `profil-import-taryfy.spec.js` | Profil → import → pulpit → taryfy | Wypełnienie profilu (TAURON, G12) i zapis; dane zostają po odświeżeniu; import CSV z licznika (`przyklad-licznik-30-dni.csv`); pulpit z kosztem w taryfie G12 i wykresem; porównanie taryf operatora z profilu z kartą „Twoja taryfa”. |
| `optymalizacja.spec.js` | Optymalizacja okresu | Import pliku urządzeń (`przyklad-urzadzenia-30-dni.json`), okres całego pliku, taryfa z profilu, liczenie planu idealnego w tle; wynik ma 30 policzonych dni bez dni pominiętych. |
| `konto.teardown.js` | Usunięcie konta | Po wszystkich testach (także nieudanych): usunięcie konta w profilu z potwierdzeniem e-mailem, komunikat po usunięciu, logowanie na usunięte konto się nie udaje. |

Wszystkie testy działają na jednym koncie zakładanym na początku przebiegu, więc idą po kolei (`workers: 1`).
Test optymalizacji zapisuje profil przez API, żeby dało się go uruchomić osobno.

Dane testowe to przykładowe pliki z `frontend/public/samples` (te same, które aplikacja podaje użytkownikom do
pobrania). Profil ma taryfę zwykłą (G12, nie dynamiczną), więc wyniki nie zależą od cen RCE z PSE, których na
świeżej bazie w CI nie ma.

## Uruchomienie lokalne

Wymagania: działające środowisko z `docker compose up` (aplikacja pod http://localhost:5173), zmigrowana baza i
wczytany cennik taryf:

```bash
docker compose exec backend alembic upgrade head
docker compose exec backend python scripts/load_tariffs.py data/tariffs
```

Każde uruchomienie testów rejestruje jedno konto, a domyślny limit to 3 rejestracje na godzinę z jednego adresu.
Przy częstszym uruchamianiu dopisz w `.env` `RATE_LIMIT_REGISTER=100/hour` (albo `RATE_LIMIT_ENABLED=false`) i
zrestartuj backend: `docker compose up -d backend`.

```bash
cd e2e
npm install
npx playwright install chromium
npx playwright test                # wszystkie scenariusze
npx playwright test optymalizacja  # jeden plik (setup konta i teardown uruchomią się same)
npx playwright test --headed       # z widoczną przeglądarką
```

Inny adres aplikacji: `E2E_BASE_URL=http://adres:port npx playwright test`. Przy nieudanym teście Playwright
zapisuje zrzut ekranu i ślad (`npx playwright show-trace test-results/.../trace.zip`).

## CI

Workflow „Testy E2E (Playwright)” uruchamia się dla pull requestów do `main`, po pushu na `main` i ręcznie:

1. tworzy `.env` z losowymi sekretami (`backend/scripts/generate_secrets.py`) i wyłączonymi limitami logowania,
2. buduje obrazy i uruchamia `docker compose up -d --build`, czeka, aż `/api/v1/legal/privacy-policy` odpowie
   przez nginx frontendu,
3. wczytuje cennik taryf,
4. uruchamia Playwrighta na http://localhost:5173,
5. przy błędzie dołącza raport Playwrighta (artefakt `playwright-report`) i logi kontenerów,
6. na końcu `docker compose down -v`.

Workflow korzysta z obecnego `docker-compose.yml`, bo obrazy produkcyjne nie są jeszcze w
repozytorium. Po ich dodaniu wystarczy podmienić pliki compose w kroku „Start aplikacji”.
