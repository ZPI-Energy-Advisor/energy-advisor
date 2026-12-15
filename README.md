# Energy Advisor

Aplikacja webowa do analizy i optymalizacji kosztów zużycia energii elektrycznej w gospodarstwach domowych.
Na podstawie rzeczywistych odczytów licznika i cen rynkowych pokazuje, ile dom zapłaciłby w każdej z obsługiwanych
taryf, kiedy energia jest najtańsza i jak ułożyć pracę urządzeń na kolejną dobę, żeby obniżyć rachunek. Plan można
wykonać w symulatorze inteligentnego domu.

Co robi aplikacja:

- **Import danych**: pliki z licznika (CSV: dwa warianty eksportu Tauron eLicznik, prosty CSV, eksport odczytów
  licznika) i pliki urządzeń (JSON z historią pracy każdego urządzenia). Format i rozdzielczość (15 minut albo
  godzina) są rozpoznawane automatycznie, a kilka plików z tego samego okresu jest scalanych.
- **Rachunek w taryfach**: cenniki pięciu operatorów (PGE, Tauron, Enea, Energa, Stoen) na każdy dzień
  od 24.08.2024 do 31.12.2026, grupy G11, G12 i G12w u każdego operatora oraz G12n (PGE), G12r (Energa) i G13
  (Tauron), w zwykłej umowie i w ofercie z ceną dynamiczną. Rachunek obejmuje energię, dystrybucję, opłaty
  ogólnokrajowe, akcyzę i VAT, a u prosumentów rozliczenie w net-billingu albo net-meteringu.
- **Ceny i pogoda**: codzienne pobieranie cen RCE i RCEm z PSE oraz prognozy i archiwum pogody z Open-Meteo,
  najtańsze i najdroższe okna cenowe na jutro, prognoza produkcji PV skalibrowana na historii domu.
- **Optymalizacja**: plan idealny dla dowolnego okresu z przeszłości (ile dom mógł zaoszczędzić) i plan na jutro
  dla pralki, zmywarki, suszarki, ładowarki samochodu, bojlera i pompy ciepła.
- **Symulator domu**: zatwierdzony plan wykonuje się w symulatorze (centrala i osobny proces dla każdego
  urządzenia), a po dobie powstaje raport kosztu bez planu i z planem.

Strona projektu: https://zpi-energy-advisor.github.io/energy-advisor/

## Architektura

| Kontener | Technologie | Zadanie | Adres lokalny |
|---|---|---|---|
| `frontend` | React, Vite, Tailwind CSS, nginx | Aplikacja webowa (PWA); nginx przekazuje `/api/v1` do backendu | http://localhost:5173 |
| `backend` | Python 3.11, FastAPI, SQLAlchemy, Alembic, pandas | REST API: import, rachunki, plany, prognozy | http://localhost:8000, dokumentacja API: http://localhost:8000/docs |
| `db` | PostgreSQL 15 | Konta, odczyty, plany, cenniki, ceny i pogoda | `localhost:5432` |
| `price-worker` | APScheduler | Pobiera ceny RCE i RCEm z PSE | – |
| `weather-worker` | APScheduler | Pobiera prognozę i archiwum pogody z Open-Meteo | – |
| `hub` | Python, FastAPI | Centrala symulatora domu; każde urządzenie to osobny proces w tym kontenerze | – (tryb demo: http://127.0.0.1:9100) |

Wszystkie kontenery są zdefiniowane w `docker-compose.yml`. Szczegółowy opis architektury, algorytmów i wyników
jest w dokumentacji projektu; w repozytorium opisują je pliki z katalogu [docs](#dokumentacja).

## Wymagania

- Docker z Docker Compose,
- Node.js 20.19+ albo 22.12+ (tylko do uruchamiania frontendu przez Vite i testów frontendu oraz E2E),
- Python 3.11 (opcjonalnie, do uruchamiania testów poza kontenerami).

## Uruchomienie

### 1. Konfiguracja

```bash
cp .env.example .env
python backend/scripts/generate_secrets.py
```

Skrypt wypisuje losowe wartości `JWT_SECRET_KEY`, `PRICE_SYNC_ADMIN_KEY` i `HUB_API_KEY`. Wpisz je do `.env`
w miejsce wartości przykładowych i ustaw własne `POSTGRES_PASSWORD`. Klucze muszą mieć co najmniej 32 znaki,
a backend i centrala nie uruchomią się z wartościami przykładowymi z `.env.example`. Opis pozostałych zmiennych
jest w `.env.example`.

`HUB_HOME_USER_EMAIL` to adres konta, do którego centrala podłącza symulowany dom (ekran „Mój dom”). Wpisz tu
adres konta, które założysz w aplikacji; bez tego reszta aplikacji działa, ale ekran domu jest niedostępny.

### 2. Kontenery

```bash
docker compose up -d --build
```

Backend przy starcie sam wykonuje migracje bazy (`alembic upgrade head`). Aplikacja jest pod
http://localhost:5173.

### 3. Cennik taryf (jednorazowo)

Stawki są w plikach JSON w `backend/data/tariffs` (format: [docs/tariff-data-format.md](docs/tariff-data-format.md)).
Bez ich wczytania aplikacja nie policzy żadnego rachunku:

```bash
docker compose exec backend python scripts/load_tariffs.py data/tariffs
```

Skrypt najpierw sprawdza wszystkie pliki, a potem zapisuje je w jednej transakcji; ponowne uruchomienie nie tworzy
duplikatów. Samo sprawdzenie plików, bez zapisu: `--check`.

### 4. Ceny dynamiczne

`price-worker` przy starcie i codziennie o 15:00 pobiera ceny RCE z ostatnich 7 dni i na jutro, a ceny RCEm przy
starcie i codziennie o 15:30. Ceny z wcześniejszych dni pobiera się jednorazowo, **po zakończeniu synchronizacji
startowej** (w logu `Synchronizacja zakończona`):

```bash
docker compose logs -f price-worker
docker compose exec price-worker python -m app.workers.price_sync_worker backfill 2024-06-14 2026-12-31
```

Dane PSE są dostępne od 2024-06-14. Synchronizacje wykluczają się wzajemnie, więc backfill uruchomiony w trakcie
synchronizacji startowej kończy się komunikatem `Synchronizacja cen jest już w toku`; wtedy poczekaj chwilę
i uruchom go ponownie. Ponowny backfill tego samego zakresu nie tworzy duplikatów. Dla dni, których PSE jeszcze
nie opublikowało, log pokazuje `status=partial` albo `status=no_data`; to nie jest błąd.

Jeśli migracje skończyły się później niż 5 minut po starcie kontenerów, worker pomija synchronizację startową
(w logu `Pomijam synchronizację startową`); wtedy `docker compose restart price-worker`.
Szczegóły: [docs/dynamic-prices.md](docs/dynamic-prices.md).

### 5. Pogoda

`weather-worker` co 3 godziny pobiera prognozę pogody, a dwa razy na dobę (o 2:40 i 14:40) archiwum pogody dla dni
z wgranych plików. Brakującą pogodę backend dociąga też sam, gdy jest potrzebna. Szczegóły:
[docs/weather.md](docs/weather.md).

### 6. Symulator domu

Centrala (`hub`) startuje razem z resztą kontenerów i podłącza dom do konta z `HUB_HOME_USER_EMAIL`. Tryb demo
udostępnia centralę i API każdego urządzenia na `127.0.0.1` (np. Swagger pralki pod http://127.0.0.1:9101/docs):

```bash
docker compose -f docker-compose.yml -f docker-compose.demo.yml up -d
```

Szczegóły: [smart-home-hub/README.md](smart-home-hub/README.md) i [docs/smart-home-api.md](docs/smart-home-api.md).

### 7. Frontend w trybie deweloperskim

Kontener `frontend` serwuje zbudowaną aplikację, więc zmiany w kodzie wymagają
`docker compose up -d --build frontend`. Do pracy nad kodem można uruchomić Vite z przeładowaniem na żywo. Kontener
i Vite używają portu 5173, więc najpierw trzeba zatrzymać kontener:

```bash
docker compose stop frontend
cd frontend
npm install
npm run dev
```

`VITE_API_URL` zostaw puste: aplikacja pyta o `/api/v1` na swoim adresie, więc działa też z telefonu pod adresem IP
komputera, np. http://192.168.1.23:5173. Instalacja na telefonie jako PWA: [docs/frontend-ui.md](docs/frontend-ui.md).

## Pierwsze kroki w aplikacji

1. Załóż konto (adres e-mail i hasło albo konto Google) i uzupełnij profil: operatora, taryfę, moc umowną, adres
   domu i, jeśli są, panele.
2. Na ekranie „Import danych” wgraj plik z licznika albo plik urządzeń. Ekran podaje do pobrania przykładowe pliki
   za październik 2026 r. (dom bez paneli i z panelami); są też w `frontend/public/samples`.
3. Pulpit pokazuje zużycie i koszt, „Taryfy” rachunek we wszystkich taryfach operatora, „Optymalizacja” plan idealny
   wybranego okresu, a „Plan na jutro” plan pracy urządzeń.

Dane z pokazu na ZPI Day (prawdziwy plik z licznika Tauron, urządzenia tego domu i wygenerowany dom z panelami,
samochodem, pompą ciepła i bojlerem) oraz scenariusz pokazu z oczekiwanymi kwotami są w
[docs/prezentacja](docs/prezentacja/INSTRUKCJA.md).

## Testy

| Część | Polecenie | Opis |
|---|---|---|
| Backend | `docker compose exec backend python -m pytest tests/` | pytest na osobnej bazie testowej; [docs/testing.md](docs/testing.md) |
| Symulator | `cd smart-home-hub && pip install -r requirements.txt && python -m pytest tests/` | [smart-home-hub/README.md](smart-home-hub/README.md) |
| Frontend | `cd frontend && npm install && npm test` | Vitest |
| End-to-end | `cd e2e && npm install && npx playwright install chromium && npx playwright test` | Playwright na działającym środowisku; [docs/testy-e2e.md](docs/testy-e2e.md) |

GitHub Actions dla każdego pull requesta do `main` uruchamia: Ruff, pip-audit i npm audit, migracje na czystej bazie,
testy backendu i symulatora, testy i build frontendu oraz testy end-to-end na całym środowisku z Docker Compose.

## Struktura repozytorium

| Katalog | Zawartość |
|---|---|
| `backend/app` | API, serwisy (silnik rachunku, plany, prognoza PV, modele pompy ciepła i bojlera), parsery plików, repozytoria, modele bazy i procesy w tle |
| `backend/tests` | Testy backendu (pytest) |
| `backend/data/tariffs` | Cenniki operatorów na lata 2024–2026 i opłaty ogólnokrajowe, ze źródłem każdej stawki |
| `backend/alembic` | Migracje schematu bazy |
| `backend/scripts` | Wczytywanie cenników, generator plików urządzeń, walidacja pliku urządzeń, generator sekretów |
| `frontend` | Aplikacja webowa React z testami Vitest |
| `smart-home-hub` | Symulator domu: centrala i mikroserwis urządzenia |
| `e2e` | Testy end-to-end (Playwright) |
| `docs` | Dokumentacja techniczna i materiały do pokazu |
| `site` | Strona projektu (GitHub Pages) |

## Dokumentacja

- [Format pliku urządzeń](docs/devices-file-format.md): struktura JSON, tryby elastyczności, walidacja i generator
- [Zużycie i koszt urządzeń](docs/device-usage.md): podział na kategorie, typy i pojedyncze urządzenia
- [Cennik w plikach](docs/tariff-data-format.md): format cenników, model w bazie, cena maksymalna, oferty dynamiczne
- [Ceny dynamiczne](docs/dynamic-prices.md): źródło danych, worker synchronizacji, wycena oferty dynamicznej
- [Pogoda](docs/weather.md): skąd i kiedy pobieramy pogodę, co trzymamy w bazie
- [Lokalizacja domu i PV w profilu](docs/home-location-and-pv.md): położenie domu i parametry paneli
- [Prognoza PV](docs/pv-forecast.md): model produkcji, kalibracja na historii domu, jakość prognozy
- [Pompa ciepła](docs/heat-pump.md): zużycie zależne od temperatury
- [Harmonogramowanie](docs/scheduling.md): algorytm układania planu
- [API Smart Home](docs/smart-home-api.md): kontrakt backend ↔ centrala ↔ urządzenie
- [Wygląd i formaty we frontendzie](docs/frontend-ui.md): wspólne zasady ekranów, PWA
- [Jak przechowujemy dane](docs/privacy-and-data.md): jakie dane zbieramy, po co, gdzie i jak długo
- [Testy](docs/testing.md) i [testy end-to-end](docs/testy-e2e.md)
- [Pokaz na ZPI Day](docs/prezentacja/INSTRUKCJA.md): dane demonstracyjne i scenariusz pokazu

## Zespół

Maciej Durkalec, Liwia Dzikuć, Łukasz Lenart, Marcin Mleczak. Opiekun: mgr inż. Oleksandr Yeroshkin.
Politechnika Wrocławska, Wydział Informatyki i Telekomunikacji, Zespołowe Przedsięwzięcie Informatyczne 2026.
