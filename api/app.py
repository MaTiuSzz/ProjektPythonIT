"""
REST API systemu zarządzania flotą pojazdów (Flask + MySQL).

Udostępnia dane z bazy MySQL jako JSON i serwuje mapę (folder frontend/)
pod adresem http://localhost:8000/. Endpointy są opisane w README.md
w głównym folderze (sekcja "Kontrakt").

Uruchomienie lokalne (baza z Dockera jest na porcie 3307), z głównego folderu projektu:
    $env:DB_PORT="3307"
    py api/app.py
W Dockerze uruchamia się samo razem z resztą: docker compose up --build
"""

import os
from datetime import datetime, timezone

import mysql.connector
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

# --- Konfiguracja ---------------------------------------------------------
# Dane do połączenia z bazą bierzemy ze zmiennych środowiskowych.
# W Dockerze DB_HOST to "mysql" (nazwa usługi z docker-compose), a port 3306.
# Uruchamiając API na własnym komputerze trzeba ustawić DB_PORT=3307.
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", "3306"))
DB_NAME = os.getenv("MYSQL_DATABASE", "fleet")
DB_USER = os.getenv("MYSQL_USER", "fleet")
DB_PASSWORD = os.getenv("MYSQL_PASSWORD", "fleet_dev_pass")

API_PORT = int(os.getenv("API_PORT", "8000"))

# Kody błędów MySQL, które obsługujemy osobno.
MYSQL_DUPLICATE = 1062  # wartość UNIQUE już istnieje (u nas: tablica rejestracyjna)

# Dozwolone wartości statusu - takie same jak CHECK w db/init.sql.
STATUSES = ("active", "inactive", "maintenance")

# Limity długości - takie same jak VARCHAR(...) w db/init.sql.
MAX_LEN = {"plate": 16, "name": 64, "model": 64}

VEHICLE_COLUMNS = "id, plate, name, model, status"
POSITION_COLUMNS = "vehicle_id, ts, lat, lon, speed_kmh, heading"

# Folder z mapą (frontend): index.html, map.js, style.css.
# Lokalnie to ../frontend obok folderu api/, a w Dockerze /frontend (patrz api/Dockerfile).
FRONTEND_DIR = os.getenv(
    "FRONTEND_DIR",
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend")),
)

# static_url_path="": pliki z frontend/ są dostępne prosto pod adresem strony, np. /map.js.
# Dzięki temu mapa i API są pod jednym adresem i nie trzeba ustawiać CORS.
app = Flask(__name__, static_folder=FRONTEND_DIR, static_url_path="")
app.json.ensure_ascii = False  # polskie znaki w JSON jako "ę", a nie "ę"
app.json.sort_keys = False     # pola w JSON w takiej kolejności, w jakiej je podajemy


# --- Błędy ----------------------------------------------------------------
class ApiError(Exception):
    """Błąd, który zamieniamy na odpowiedź JSON z kodem HTTP, np. 404 albo 409."""

    def __init__(self, status_code, detail):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


@app.errorhandler(ApiError)
def handle_api_error(err):
    return jsonify(detail=err.detail), err.status_code


@app.errorhandler(HTTPException)
def handle_http_error(err):
    """Błędy samego Flaska (np. 404 nieznany adres, 405 zła metoda) też jako JSON."""
    return jsonify(detail=err.description), err.code


def not_found(vehicle_id):
    return ApiError(404, f"Pojazd {vehicle_id} nie istnieje")


def plate_taken(plate):
    return ApiError(409, f"Pojazd z tablicą {plate} już istnieje")


# --- Baza danych ----------------------------------------------------------
def get_conn():
    """Otwiera nowe połączenie z bazą.

    Nowe połączenie przy każdym zapytaniu jest wolniejsze niż pula połączeń,
    ale najprostsze do zrozumienia i w naszym projekcie w zupełności wystarczy.
    autocommit=True: każda zmiana (INSERT/UPDATE/DELETE) od razu trafia na stałe do bazy.
    """
    return mysql.connector.connect(
        host=DB_HOST, port=DB_PORT, database=DB_NAME,
        user=DB_USER, password=DB_PASSWORD, autocommit=True,
    )


def query(sql, params=(), one=False):
    """Wykonuje zapytanie i zwraca wiersze jako słowniki, np. {"id": 1, "plate": "WX 10001", ...}.

    Uwaga: w SQL zawsze używamy %s zamiast wklejać wartości do tekstu zapytania.
    Biblioteka sama bezpiecznie wstawia wartości (ochrona przed SQL injection).
    Zwraca też liczbę zmienionych wierszy (przydaje się przy UPDATE i DELETE).
    """
    conn = get_conn()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(sql, params)
        rows = cursor.fetchall() if cursor.with_rows else []
        affected = cursor.rowcount
        last_id = cursor.lastrowid
        cursor.close()
    finally:
        conn.close()
    if one:
        return (rows[0] if rows else None), affected, last_id
    return rows, affected, last_id


def position_to_json(row):
    """Zamienia wiersz z tabeli positions na słownik gotowy do JSON.

    ts w bazie jest w UTC bez strefy, więc dopisujemy "Z" (tak jak w kontrakcie).
    speed_kmh i heading są w bazie jako FLOAT, który daje np. 47.29999923706055,
    więc zaokrąglamy do 1 miejsca po przecinku.
    """
    return {
        "vehicle_id": row["vehicle_id"],
        "ts": row["ts"].isoformat(timespec="milliseconds") + "Z",
        "lat": row["lat"],
        "lon": row["lon"],
        "speed_kmh": None if row["speed_kmh"] is None else round(row["speed_kmh"], 1),
        "heading": None if row["heading"] is None else round(row["heading"], 1),
    }


# --- Sprawdzanie danych od klienta ----------------------------------------
def read_vehicle_body():
    """Czyta i sprawdza JSON z pojazdem (POST i PUT). Złe dane = błąd 422 z opisem.

    Zwraca słownik z polami plate, name, model, status.
    """
    data = request.get_json(silent=True)  # silent=True: zły JSON daje None zamiast wyjątku
    if not isinstance(data, dict):
        raise ApiError(422, "Treść zapytania musi być obiektem JSON (nagłówek Content-Type: application/json)")

    errors = []
    vehicle = {}

    # Pola wymagane: plate i name (niepusty tekst w limicie długości).
    for field in ("plate", "name"):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"pole '{field}' jest wymagane i musi być niepustym tekstem")
        elif len(value) > MAX_LEN[field]:
            errors.append(f"pole '{field}' może mieć najwyżej {MAX_LEN[field]} znaków")
        else:
            vehicle[field] = value.strip()

    # Pole opcjonalne: model (tekst albo null).
    model = data.get("model")
    if model is not None and not isinstance(model, str):
        errors.append("pole 'model' musi być tekstem albo null")
    elif model is not None and len(model) > MAX_LEN["model"]:
        errors.append(f"pole 'model' może mieć najwyżej {MAX_LEN['model']} znaków")
    else:
        vehicle["model"] = model

    # Status: jeśli klient go nie poda, przyjmujemy "active".
    status = data.get("status", "active")
    if status not in STATUSES:
        errors.append(f"pole 'status' musi być jednym z: {', '.join(STATUSES)}")
    else:
        vehicle["status"] = status

    if errors:
        raise ApiError(422, "; ".join(errors))
    return vehicle


def read_time_param(name):
    """Czyta parametr czasu z adresu (?from=... albo ?to=...) i zamienia go na UTC bez strefy.

    Przykład: 2026-11-24T10:00:00Z. Czas bez strefy traktujemy jako UTC.
    Brak parametru = None (czyli nie filtrujemy).
    """
    text = request.args.get(name)
    if text is None or text == "":
        return None
    try:
        # W adresie "+" zamienia się w spację, więc "...+02:00" przychodzi jako "... 02:00".
        value = datetime.fromisoformat(text.replace(" ", "+"))
    except ValueError:
        raise ApiError(422, f"Parametr '{name}' musi być datą ISO 8601, np. 2026-11-24T10:00:00Z")
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


# --- Endpointy ------------------------------------------------------------
# Dekorator @app.get("/adres") mówi: "gdy przyjdzie zapytanie GET na ten adres,
# wywołaj funkcję poniżej". Fragment <int:vehicle_id> w adresie trafia do funkcji
# jako argument (int: Flask sam sprawdza, że to liczba, inaczej zwraca 404).

@app.get("/")
def index():
    """Strona główna: mapa z autami na żywo (frontend/index.html)."""
    return app.send_static_file("index.html")


@app.get("/health")
def health():
    """Prosty test, czy API w ogóle działa (nie dotyka bazy)."""
    return {"status": "ok"}


@app.get("/vehicles")
def list_vehicles():
    """Lista wszystkich pojazdów floty."""
    rows, _, _ = query(f"SELECT {VEHICLE_COLUMNS} FROM vehicles ORDER BY id")
    return jsonify(rows)


@app.post("/vehicles")
def create_vehicle():
    """Dodaje nowy pojazd. Zwraca go razem z numerem nadanym przez bazę (kod 201)."""
    v = read_vehicle_body()
    try:
        _, _, new_id = query(
            "INSERT INTO vehicles (plate, name, model, status) VALUES (%s, %s, %s, %s)",
            (v["plate"], v["name"], v["model"], v["status"]),
        )
    except mysql.connector.Error as err:
        if err.errno == MYSQL_DUPLICATE:
            raise plate_taken(v["plate"])
        raise
    # MySQL nie ma RETURNING, więc numer nowego pojazdu bierzemy z lastrowid.
    return jsonify(id=new_id, **v), 201


@app.get("/vehicles/<int:vehicle_id>")
def get_vehicle(vehicle_id):
    """Jeden pojazd o podanym numerze."""
    row, _, _ = query(f"SELECT {VEHICLE_COLUMNS} FROM vehicles WHERE id = %s", (vehicle_id,), one=True)
    if row is None:
        raise not_found(vehicle_id)
    return jsonify(row)


@app.put("/vehicles/<int:vehicle_id>")
def update_vehicle(vehicle_id):
    """Zmienia dane pojazdu. Trzeba podać wszystkie pola (tak działa PUT)."""
    v = read_vehicle_body()
    # Najpierw sprawdzamy, czy pojazd istnieje. Nie wystarczy liczba zmienionych wierszy,
    # bo MySQL zwraca 0 także wtedy, gdy pojazd jest, ale nowe dane są takie same jak stare.
    exists, _, _ = query("SELECT 1 FROM vehicles WHERE id = %s", (vehicle_id,), one=True)
    if exists is None:
        raise not_found(vehicle_id)
    try:
        query(
            "UPDATE vehicles SET plate = %s, name = %s, model = %s, status = %s WHERE id = %s",
            (v["plate"], v["name"], v["model"], v["status"], vehicle_id),
        )
    except mysql.connector.Error as err:
        if err.errno == MYSQL_DUPLICATE:
            raise plate_taken(v["plate"])
        raise
    return jsonify(id=vehicle_id, **v)


@app.delete("/vehicles/<int:vehicle_id>")
def delete_vehicle(vehicle_id):
    """Usuwa pojazd. Jego pozycje znikają razem z nim (ON DELETE CASCADE w bazie)."""
    _, deleted, _ = query("DELETE FROM vehicles WHERE id = %s", (vehicle_id,))
    if deleted == 0:
        raise not_found(vehicle_id)
    # 204 No Content = "udało się, ale nie ma nic do odesłania".
    return "", 204


@app.get("/positions/latest")
def latest_positions():
    """Ostatnia znana pozycja każdego pojazdu (z niej korzysta mapa).

    MySQL nie ma DISTINCT ON, więc używamy funkcji okna ROW_NUMBER():
    w obrębie każdego pojazdu (PARTITION BY vehicle_id) numerujemy pozycje
    od najnowszej (ORDER BY ts DESC) i bierzemy tylko numer 1.
    Pojazdy, które nie wysłały jeszcze żadnej pozycji, nie pojawią się w wyniku.
    """
    rows, _, _ = query(
        f"""
        SELECT {POSITION_COLUMNS}
        FROM (
            SELECT p.*, ROW_NUMBER() OVER (PARTITION BY vehicle_id ORDER BY ts DESC, id DESC) AS rn
            FROM positions p
        ) t
        WHERE rn = 1
        ORDER BY vehicle_id
        """
    )
    return jsonify([position_to_json(r) for r in rows])


@app.get("/vehicles/<int:vehicle_id>/history")
def vehicle_history(vehicle_id):
    """Historia pozycji pojazdu, od najstarszej do najnowszej (gotowa do narysowania trasy).

    Parametry ?from=...&to=... są opcjonalne. Bez nich zwracamy całą historię.
    """
    time_from = read_time_param("from")
    time_to = read_time_param("to")
    if time_from is not None and time_to is not None and time_from > time_to:
        raise ApiError(422, "Parametr 'from' musi być wcześniejszy niż 'to'")

    # Najpierw sprawdzamy, czy pojazd istnieje, żeby odróżnić
    # "brak pojazdu" (404) od "pojazd jest, ale nie ma pozycji" (pusta lista).
    exists, _, _ = query("SELECT 1 FROM vehicles WHERE id = %s", (vehicle_id,), one=True)
    if exists is None:
        raise not_found(vehicle_id)

    # Sztuczka: "%s IS NULL OR ts >= %s" - jeśli parametru nie podano (None),
    # warunek jest zawsze prawdziwy, czyli w praktyce nie filtrujemy.
    rows, _, _ = query(
        f"""
        SELECT {POSITION_COLUMNS}
        FROM positions
        WHERE vehicle_id = %s
          AND (%s IS NULL OR ts >= %s)
          AND (%s IS NULL OR ts <= %s)
        ORDER BY ts, id
        """,
        (vehicle_id, time_from, time_from, time_to, time_to),
    )
    return jsonify([position_to_json(r) for r in rows])


if __name__ == "__main__":
    # host="0.0.0.0" jest konieczne w kontenerze, inaczej API nie byłoby widoczne z zewnątrz.
    app.run(host="0.0.0.0", port=API_PORT)
