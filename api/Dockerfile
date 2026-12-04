# Przepis na obraz API (taki sam schemat jak w simulator/Dockerfile i ingestor/Dockerfile).
# Uwaga: obraz budujemy z GŁÓWNEGO folderu projektu (context: . w docker-compose.yml),
# bo oprócz api/ potrzebujemy też folderu frontend/ z mapą.
FROM python:3.14-slim

# Wszystko dzieje się w folderze /app wewnątrz kontenera.
WORKDIR /app

# Najpierw biblioteki (osobny krok, żeby Docker mógł je zapamiętać i nie instalować przy każdej zmianie kodu).
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Dopiero potem kod programu i mapa (Flask szuka mapy w ../frontend, czyli w /frontend).
COPY api/app.py .
COPY frontend/ /frontend/

# -u wyłącza buforowanie, dzięki czemu logi pojawiają się od razu w "docker compose logs".
CMD ["python", "-u", "app.py"]
