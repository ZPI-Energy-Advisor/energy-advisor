# Prezentacja ZPI Day: krok po kroku

Konto demo: login i hasło trzymamy poza repozytorium (`C:\ZPI\pliki_demo\konto_demo.json`, skrypty czytają ścieżkę
z `KONTO_DEMO`). Na konto wgrywamy pliki z tego folderu, a dom Smart Home podłączamy do tego konta
(`HUB_HOME_USER_EMAIL` w `.env`).
Profil na start: taryfa **G11**. Dzień do planu i symulacji: **środa 20.05.2026** (ceny cały dzień dodatnie, 0,35–1,63 zł/kWh, słonecznie).

## Pliki

| Plik | Co to jest |
|---|---|
| `1_licznik_Tauron_2025.csv` | godzinowy odczyt licznika z eLicznika Tauron (13.06–08.08.2025), numer płatnika i PPE zanonimizowane |
| `2_urzadzenia_z_licznika.json` | urządzenia dopasowane do licznika (`generate_devices_file.py --from-meter … --with-water-heater`) |
| `3_dom_demo_kwiecien_maj_2026.json` | dom demo na slajdy 7–8 (`generuj_dom_demo.py`, seed 11, 01.04–31.05.2026) |
| `4_dom_demo_2026_caly_rok.json` | ten sam typ domu na 01.01–29.11.2026 (seed 21); te same `device_id` co plik 3, więc na koncie trzymamy jeden z nich |
| `pogoda_wroclaw_*.json` | pogoda z archiwum Open-Meteo do generatora |
| `skrypty/` | zrzuty ekranu i GIF doby przez Chrome w tle (`node skrypty/zrzuty.mjs`, `node skrypty/gif_doby.mjs`, `python skrypty/zloz_gif.py`); zapis do `ZRZUTY_DIR`, domyślnie `Pictures\ZPI_prezentacja_zrzuty\zrzuty` |

## Slajdy

| Slajd | Ekran | Plik u góry strony | Wynik |
|---|---|---|---|
| 4 | Pulpit | `1_licznik_Tauron_2025.csv` | 57 dni, 13.06–08.08.2025, 727,95 kWh |
| 5 | Taryfy | ten sam | G11 768,46 zł → G13 z ceną dynamiczną 613,70 zł, −154,76 zł (20,1%) |
| 6 | Optymalizacja | `2_urzadzenia_z_licznika.json`, taryfa G13 + „Z ceną dynamiczną”, „Cały okres pliku” | 121,43 → 63,97 zł, −57,46 zł |
| 7 | Profil: G13 + „Umowa z ceną dynamiczną”; Plan na jutro → Wybrany dzień → 20.05.2026 → Ułóż plan idealny | `3_dom_demo_kwiecien_maj_2026.json` | cały dom po odjęciu depozytu 13,88 → 0,54 zł, oszczędność 13,34 zł; prąd z sieci 22,22 → 6,82 zł (przesuwalne 18,44 → 3,04, stałe 3,78), depozyt 8,34 → 6,28 zł |
| 8 | Zatwierdź plan → Uruchom symulację → Mój dom, tempo „doba w 12 min”, nagrać ok. 9:30–13:30 | ten sam | auto (17:30 → 10:00) i zmywarka (23:30 → 12:45) przy słońcu |

Nagranie: PowerPoint → Wstaw → Nagranie ekranu.
