# Pokaz aplikacji na przykładowych danych

Pliki w tym katalogu pozwalają pokazać aplikację od importu danych do symulacji domu. Uruchomienie aplikacji
opisuje [README](../../README.md).

## Pliki

| Plik | Co to jest |
|---|---|
| `1_licznik_Tauron_2025.csv` | odczyt godzinowy z eLicznika Tauron, 13.06–08.08.2025 (dane płatnika zanonimizowane) |
| `2_urzadzenia_z_licznika.json` | urządzenia tego samego domu, wygenerowane z licznika (`generate_devices_file.py --from-meter`) |
| `4_dom_demo_2026_caly_rok.json` | dom z panelami, autem elektrycznym, pompą ciepła i bojlerem, 01.01–29.11.2026 |
| `generuj_dom_demo.py`, `pogoda_wroclaw_2026.json` | generator pliku 4 i pogoda, z której liczy produkcję paneli (komenda w nagłówku skryptu) |

## Przygotowanie

1. Uruchom aplikację, załaduj cennik i pobierz ceny dynamiczne za okres plików (README, „Uruchomienie”, kroki 1–4).
2. Zarejestruj konto. Żeby pokazać dom Smart Home, wpisz ten e-mail w `HUB_HOME_USER_EMAIL` w `.env`
   i wykonaj `docker compose up -d`.
3. Uzupełnij profil. Do domu z pliku 4 najlepiej pasuje taryfa G13 z ceną dynamiczną i fotowoltaika
   w net-billingu (np. 6 kWp na południe).
4. Wgraj na ekranie Import wszystkie trzy pliki, zanim zaczniesz liczyć optymalizację. Każdy nowy plik
   zmienia dane wejściowe, więc zapisane wcześniej wyniki trzeba by liczyć od nowa.
5. W ustawieniach planu zaznacz urządzenia, które mają być w planie. Zmywarka, pralka, suszarka i auto
   są domyślnie odznaczone. Autu warto dać przedział na całą dobę (00:00–00:00), żeby mogło ładować się w dzień.

Optymalizację całego okresu pliku 4 (ok. 2 minuty) warto policzyć przed pokazem. Gotowy wynik otwiera się
od razu, dopóki nie zmienisz plików, profilu ani ustawień planu.

## Co pokazać

1. **Pulpit i Taryfy** dla pliku 1: zużycie z licznika i porównanie rachunków we wszystkich taryfach operatora.
2. **Optymalizacja** pliku 2: plan idealny całego okresu, czyli ile dom zaoszczędziłby, przesuwając urządzenia.
3. **Plan na jutro** dla pliku 4, opcja „Wybrany dzień” (np. 16.10.2026): plan idealny doby z cenami,
   produkcją z paneli, rachunkiem całego domu i tabelą przesuniętych urządzeń.
4. **Optymalizacja** pliku 4 za cały okres.
5. **Zatwierdź plan**, **Uruchom symulację**, potem **Mój dom**: urządzenia w symulatorze ruszają według planu.
