# REST API

API we Flasku, które udostępnia dane z bazy MySQL jako JSON i serwuje mapę (`frontend/`). Cały kod jest w `app.py` (z komentarzami po polsku). Do bazy łączy się przez `mysql-connector-python`, czystym SQL-em, bez ORM.

## Uruchomienie

W Dockerze, razem z resztą (z głównego folderu projektu):

```
docker compose up --build -d
```

API działa pod `http://localhost:8000`, np. `http://localhost:8000/positions/latest`.

Lokalnie, np. do debugowania w PyCharmie (broker i baza muszą działać w Dockerze, a port bazy na komputerze to 3307). Najpierw zatrzymaj kontener API (`docker compose stop api`), bo zajmuje port 8000:

```
py -m pip install -r api/requirements.txt
$env:DB_PORT="3307"
py api/app.py
```

## Endpointy

| Endpoint | Sukces | Błędy |
|---|---|---|
| `GET /health` | 200 `{"status":"ok"}` (nie dotyka bazy) | |
| `GET /vehicles` | 200, lista pojazdów | |
| `POST /vehicles` | 201, utworzony pojazd z `id` | 409 tablica zajęta, 422 złe dane |
| `GET /vehicles/{id}` | 200 | 404 |
| `PUT /vehicles/{id}` | 200 (trzeba podać wszystkie pola) | 404, 409, 422 |
| `DELETE /vehicles/{id}` | 204 (pozycje znikają przez `ON DELETE CASCADE`) | 404 |
| `GET /positions/latest` | 200, ostatnia pozycja każdego pojazdu | |
| `GET /vehicles/{id}/history?from=&to=` | 200, pozycje od najstarszej; `from` i `to` opcjonalne, ISO 8601 | 404 brak pojazdu, 422 zła data lub `from > to` |

Błędy zwracane są jako JSON: `{"detail": "opis błędu"}`.

Przykładowe ciało `POST` / `PUT` (nagłówek `Content-Type: application/json`):

```json
{"plate": "WX 10006", "name": "Dostawczy F", "model": "Iveco Daily", "status": "active"}
```

`plate` i `name` są wymagane, `model` jest opcjonalny, `status` to `active` (domyślnie), `inactive` albo `maintenance`. Limity długości są takie same jak w `db/init.sql`.

Szczegóły:

- Pojazd bez żadnych pozycji nie występuje w `/positions/latest`, a jego `/history` zwraca `[]` (nie 404).
- `ts` w odpowiedziach jest w UTC, np. `2026-11-24T10:00:00.000Z`. Parametry `from`/`to` bez strefy są traktowane jako UTC.
- MySQL nie ma `DISTINCT ON`, więc `/positions/latest` używa funkcji okna `ROW_NUMBER() OVER (PARTITION BY vehicle_id ORDER BY ts DESC)`.
- `/history` bez `from`/`to` zwraca całą historię (1 wiersz na sekundę na auto).

## Testowanie

Flask nie ma wbudowanego Swaggera, więc endpointy testujemy w **Postmanie** albo przez `curl`, np.:

```
curl http://localhost:8000/vehicles
curl -X POST http://localhost:8000/vehicles -H "Content-Type: application/json" -d "{\"plate\":\"WX 10006\",\"name\":\"Dostawczy F\"}"
```

Gotowa kolekcja zapytań z testami: `docs/postman/flota_api.postman_collection.json`. W Postmanie: *Import*, wybierz plik, potem *Run collection*. Zapytania idą po kolei: dodają pojazd testowy, zmieniają go i usuwają, a każde sprawdza kod odpowiedzi.

## Mapa

Flask serwuje też mapę z folderu `frontend/` pod adresem `http://localhost:8000/` (dzięki temu mapa i API są pod jednym adresem i nie trzeba CORS). Dlatego obraz API budujemy z głównego folderu projektu (`context: .` w `docker-compose.yml`), a nie z `api/`. Po zmianie plików w `frontend/` trzeba przebudować obraz: `docker compose up --build -d api`.
