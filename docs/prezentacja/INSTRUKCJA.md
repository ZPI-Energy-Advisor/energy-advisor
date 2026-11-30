# Prezentacja ZPI Day: przygotowanie i pokaz na żywo

Instrukcja dla osoby, która pokazuje aplikację na żywo z czystego repozytorium (`main`). Najpierw jednorazowe
przygotowanie (ok. 20 min), potem kroki pokazu zgodne ze slajdami prezentacji `EnergyAdvisor_ZPI-Day.pptx`.
Kwoty poniżej sprawdziliśmy na próbie generalnej; u Ciebie mają wyjść takie same.

Najważniejsze: **optymalizacja zapamiętuje wynik dla konkretnych danych** (pliki na koncie, profil, ustawienia planu,
taryfa). Dlatego najpierw wgrywasz wszystkie pliki i ustawiasz plan, liczysz wyniki przy dokładnie tych profilach,
których użyjesz na pokazie, a w trakcie pokazu tylko przełączasz profil na te same wartości. Wtedy wyniki otwierają się
od razu.

## Pliki w tym folderze

| Plik | Co to jest | Na pokazie |
|---|---|---|
| `1_licznik_Tauron_2025.csv` | prawdziwy odczyt godzinowy z eLicznika Tauron, 13.06–08.08.2025 (numer płatnika i PPE zanonimizowane) | slajdy 4–5 |
| `2_urzadzenia_z_licznika.json` | urządzenia tego domu, wygenerowane z licznika (`generate_devices_file.py --from-meter`) | slajd 6 |
| `4_dom_demo_2026_caly_rok.json` | dom demo z panelami, autem, pompą ciepła i bojlerem, 01.01–29.11.2026 (`generuj_dom_demo.py`, seed 21) | slajdy 7–9 |
| `3_dom_demo_kwiecien_maj_2026.json` | starsza wersja domu demo (kwiecień–maj); **nie wgrywaj** razem z plikiem 4 (te same urządzenia) | – |
| `pogoda_wroclaw_*.json`, `generuj_dom_demo.py` | dane i skrypt do generowania plików domu demo | – |
| `skrypty/` | zrzuty ekranu i GIF doby przez Chrome w tle (konto z `KONTO_DEMO`, zapis do `ZRZUTY_DIR`) | – |

## Przygotowanie (raz, przed pokazem)

### 1. Aplikacja i ceny
1. `git pull` na `main`, potem w katalogu repozytorium: `docker compose up -d --build`.
2. Plik `.env` jak w `.env.example` (jeśli jeszcze go nie masz). Poczekaj, aż backend wstanie (http://localhost:5173 się otwiera).
3. Ceny rynkowe RCE za oba okresy plików (worker sam pobiera tylko ostatnie dni). Po kilku minutach od startu
   (po synchronizacji startowej, patrz `README.md`, „Ceny historyczne”):
   ```
   docker compose exec price-worker python -m app.workers.price_sync_worker backfill 2025-06-01 2026-12-01
   ```
   Jeśli zgłosi „Synchronizacja cen jest już w toku”, poczekaj minutę i uruchom ponownie.

### 2. Konto i dom Smart Home
1. Zarejestruj konto w aplikacji (dowolny e-mail).
2. W `.env` ustaw `HUB_HOME_USER_EMAIL=<ten e-mail>` i wykonaj `docker compose up -d` (dom Smart Home podłączy się
   do tego konta; potrzebny na slajdzie 9).

### 3. Profil „krok 3” (dom z panelami i ceną dynamiczną)
Profil → wypełnij i **Zapisz**. Te same wartości wpiszesz później na pokazie, więc zapisz je sobie:

| Pole | Wartość |
|---|---|
| Typ nieruchomości | Dom jednorodzinny |
| Rok budowy | 2010 |
| Powierzchnia ogrzewana | 120 m² |
| Liczba mieszkańców | 4 |
| Miejscowość / Kod pocztowy | Wrocław / 50-370 (lokalizacja domu ustawi się z kodu) |
| Operator dystrybucyjny | TAURON |
| Liczba faz | 1 faza |
| Moc umowna | 17 kW |
| Cykl rozliczeniowy | 1 mies. |
| Początek okresu rozliczeniowego | 2026-01-01 |
| Grupa taryfowa | **G13** |
| Umowa z ceną dynamiczną | **zaznaczona** |
| Fotowoltaika | **Net-billing**, wycena energii oddanej **RCE** |
| Instalacja PV | Jak podajesz moc paneli: **Moc w kWp**; moc **6**; kierunek **Południe**; nachylenie **35**; moc falownika pusta |

### 4. Pliki
Wgraj (Import) trzy pliki z tego folderu: `1_licznik_Tauron_2025.csv`, `2_urzadzenia_z_licznika.json`,
`4_dom_demo_2026_caly_rok.json`. **Wszystkie teraz**: każdy nowy plik zmienia dane wejściowe i zapisane wyniki
optymalizacji byłyby nieaktualne.

### 5. Ustawienia planu
Plan na jutro → **Edytuj ustawienia** → **Ładowarka EV**: jeden przedział **00:00–00:00** (cała doba, auto może
ładować się w dzień). Reszta urządzeń bez zmian → Zapisz.

### 6. Optymalizacja roku (liczy się ok. 2 min)
Wybierz u góry plik `4_dom_demo_2026_caly_rok.json` → Optymalizacja → „Cały okres pliku” (01.01–29.11, 333 dni) →
taryfa **G13 (z profilu) + Z ceną dynamiczną** → **Policz plan idealny okresu**. Poczekaj do końca paska postępu.
Wynik:

| | Bez planu | Z planem idealnym |
|---|---|---|
| Cały dom (do zapłaty, z opłatami miesięcznymi 474,48 zł) | **7 702,62 zł** | **5 051,93 zł** |
| Oszczędność | | **2 650,69 zł (34,4%)**, średnio 7,96 zł dziennie, 241,98 zł miesięcznie |

7 702,62 zł to dokładnie kwota G13 z ceną dynamiczną z ekranu Taryfy dla tego pliku.

### 7. Profil „krok 1” (stała taryfa, bez paneli) i optymalizacja slajdu 6
1. Profil → Grupa taryfowa **G11**, umowa z ceną dynamiczną **odznaczona**, Fotowoltaika **Brak** → Zapisz.
   Pozostałe pola bez zmian.
2. Plik `2_urzadzenia_z_licznika.json` → Optymalizacja → „Cały okres pliku” → taryfa **G13** + **Z ceną dynamiczną**
   (wybór na ekranie, profil zostaje G11) → **Policz plan idealny okresu** (ok. 15 s). Wynik w tabeli niżej (slajd 6).

Konto zostaje w stanie „krok 1”, od którego zaczyna się pokaz. Nie wgrywaj już plików i nie zmieniaj ustawień planu.

## Pokaz

| Slajd | Profil | Co pokazać | Co ma wyjść |
|---|---|---|---|
| 4 | krok 1 | **Pulpit**, plik `1_licznik_Tauron_2025.csv` | 57 dni, 13.06–08.08.2025, 727,95 kWh, średnio 12,8 kWh na dobę, 1 368 odczytów |
| 5 | krok 1 | **Taryfy**, ten sam plik | G11 **766,24 zł** (Twoja) → najtańsza G13 z ceną dynamiczną **606,10 zł**, oszczędność **160,14 zł (20,9%)** |
| 6 | krok 1 | **Optymalizacja**, plik `2_urzadzenia_z_licznika.json`, „Cały okres pliku”, G13 + **Z ceną dynamiczną** | otwiera się od razu: cały dom **606,23 → 550,16 zł**, oszczędność **56,07 zł**; razem ze zmianą taryfy ok. 216 zł w 57 dni |
| – | **zmiana na krok 3** | Profil: G13, umowa z ceną dynamiczną zaznaczona, Fotowoltaika Net-billing RCE, 6 kWp, Południe, 35° → Zapisz | dokładnie te same wartości co w przygotowaniu (pkt 3) |
| 7 | krok 3 | Plik `4_dom_demo_2026_caly_rok.json` → **Plan na jutro** → Wybrany dzień → **20.05.2026** → Ułóż plan idealny; wykres ceny i produkcji z paneli | ceny 0,35–1,63 zł/kWh (najtańsze w południe), z paneli ok. 33 kWh |
| 8 | krok 3 | ten sam plan: kafle i tabela „Rachunek całego domu”, tabela urządzeń | cały dom **17,61 → 2,14 zł**; prąd z sieci 26,67 → 7,25 zł; depozyt 9,06 → 5,11 zł. Auto 18:00 → 10:00, zmywarka 22:15 → 12:00, pralka 06:30 → 14:00, bojler 06:45 → 08:45 i 20:45 → 22:45, pompa ciepła 00:00 → 03:00 |
| 8 (opcjonalnie) | krok 3 | **Optymalizacja** pliku `4_dom_demo_2026_caly_rok.json`, „Cały okres pliku”, G13 z ceną dynamiczną | otwiera się od razu: **7 702,62 → 5 051,93 zł**, **−2 650,69 zł (34,4%)**, 241,98 zł miesięcznie |
| 9 | krok 3 | Plan z 20.05 → **Zatwierdź plan** → **Uruchom symulację** → **Mój dom**, tempo „doba w 12 min” | urządzenia startują wtedy, gdy świeci słońce (ok. 9:30–13:30 czasu symulacji) |

Uwagi do pokazu:
- Na slajdzie 6 jest 606,23 zł, a na slajdzie 5 606,10 zł: plik urządzeń wygenerowano z licznika i ma 0,17 kWh więcej.
  Optymalizacja liczy dokładnie tak jak Taryfy dla tego samego pliku (wybierz plik 2 na ekranie Taryfy, będzie 606,23 zł).
- Nie klikaj „Przelicz ponownie”, nie wgrywaj plików i nie zmieniaj ustawień planu w trakcie pokazu.
- Jeśli Optymalizacja pokaże ostrzeżenie „zmieniły się pliki, profil albo ustawienia planu”, wynik pod spodem jest
  dalej ten zapisany. Zwykle to znaczy, że któreś pole profilu ma inną wartość niż przy liczeniu: popraw je według
  tabel wyżej i odśwież ekran.

## Dla asystenta (czatu), który pomaga przy przygotowaniu
Przeprowadź użytkownika przez sekcję „Przygotowanie” krok po kroku, w tej kolejności, i po każdym kroku sprawdź wynik
z tabel (w razie różnicy szukaj przyczyny w profilu, ustawieniach planu albo cenach RCE z backfillu). Kolejność ma
znaczenie: profil „krok 3”, wszystkie pliki i ustawienia planu przed liczeniem roku, na końcu profil „krok 1”.
