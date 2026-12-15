# Frontend Energy Advisor

Aplikacja webowa w React (Vite, Tailwind CSS, Recharts), instalowana na telefonie jako PWA. Uruchomienie całego
systemu i konfiguracja: [README w katalogu głównym](../README.md).

```bash
npm install
npm run dev     # serwer Vite z przeładowaniem na żywo, http://localhost:5173
npm test        # testy Vitest
npm run lint    # ESLint
npm run build   # wersja produkcyjna w dist/
```

Serwer Vite przekazuje zapytania `/api/v1` do backendu, więc `VITE_API_URL` w `.env` zostaje puste.

| Katalog | Zawartość |
|---|---|
| `src/pages` | Ekrany aplikacji (pulpit, taryfy, ceny dynamiczne, fotowoltaika, optymalizacja, mój dom, plan na jutro, profil, import) |
| `src/components` | Wspólne komponenty i wykresy |
| `src/api` | Klient HTTP (Axios) z odświeżaniem sesji |
| `src/context` | Stan wspólny: zalogowany użytkownik i wybrany plik |
| `src/hooks`, `src/utils` | Hooki pobierające dane z API i funkcje pomocnicze |
| `src/pwa` | Rejestracja service workera |
| `public/samples` | Przykładowe pliki do pobrania na ekranie importu |

Wspólne zasady wyglądu i formatów: [docs/frontend-ui.md](../docs/frontend-ui.md).
