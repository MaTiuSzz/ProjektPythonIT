# Frontend (mapa na żywo)

Strona z mapą floty: `index.html` (układ strony), `map.js` (logika), `style.css` (wygląd). Mapę rysuje biblioteka **Leaflet**, a obraz mapy pochodzi z **OpenStreetMap** (oba ładowane z internetu).

Stronę serwuje API (Flask), więc po `docker compose up --build -d` jest pod adresem **http://localhost:8000**.

Jak działa:

- co **2 sekundy** pyta `GET /positions/latest` i przesuwa znaczniki aut (odpytywanie, po angielsku *polling*),
- co **10 sekund** pyta `GET /vehicles`, żeby mieć aktualne nazwy i tablice (auto dodane przez API pojawi się na liście, a usunięte zniknie),
- strzałka w znaczniku pokazuje kierunek jazdy (`heading`), a dymek po kliknięciu: nazwę, tablicę, model, status, prędkość i czas ostatniej pozycji,
- kliknięcie auta (na mapie albo na liście) rysuje jego trasę z ostatnich **10 minut** (`GET /vehicles/{id}/history?from=...`).

Teksty z API (np. nazwy aut) wstawiamy przez `textContent`, a nie `innerHTML`, żeby nikt nie mógł przemycić kodu HTML/JS w nazwie auta.

Po zmianie plików w tym folderze trzeba przebudować obraz API: `docker compose up --build -d api`.
