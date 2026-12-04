// Mapa floty na żywo.
//
// Co 2 sekundy pytamy API o ostatnie pozycje aut (GET /positions/latest)
// i przesuwamy znaczniki. To się nazywa odpytywanie (polling).
// Listę aut (nazwy, tablice) pobieramy rzadziej, co 10 sekund (GET /vehicles).
// Po kliknięciu auta rysujemy jego trasę z ostatnich 10 minut (GET /vehicles/{id}/history).
//
// Strona jest serwowana przez to samo API (Flask), więc adresy są względne, np. "/vehicles".

const POSITIONS_EVERY_MS = 2000;
const VEHICLES_EVERY_MS = 10000;
const HISTORY_MINUTES = 10;

// Kolory aut (auto o numerze 1 dostaje pierwszy kolor itd., potem kolory się powtarzają).
const COLORS = ["#e53935", "#1e88e5", "#43a047", "#fb8c00", "#8e24aa", "#00897b", "#6d4c41", "#3949ab"];

// --- Mapa -----------------------------------------------------------------
// Środek mapy: Warszawa (tam jeżdżą auta z symulatora), przybliżenie 13.
const map = L.map("map").setView([52.2297, 21.0122], 13);

// Obraz mapy z darmowego OpenStreetMap (trzeba podać autorów - taki jest warunek licencji).
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
}).addTo(map);

// --- Stan strony ----------------------------------------------------------
const vehicles = {};   // numer auta -> dane z /vehicles (plate, name, model, status)
const positions = {};  // numer auta -> ostatnia pozycja z /positions/latest
const markers = {};    // numer auta -> znacznik Leaflet na mapie
let selectedId = null; // auto, którego trasę pokazujemy
let routeLine = null;  // linia trasy na mapie
let firstFit = true;   // przy pierwszych danych dopasuj widok mapy do wszystkich aut

const statusEl = document.getElementById("status");
const listEl = document.getElementById("vehicle-list");

function colorOf(id) {
    return COLORS[(id - 1) % COLORS.length];
}

function setStatus(text, isError) {
    statusEl.textContent = text;
    statusEl.classList.toggle("error", Boolean(isError));
}

// Pobiera JSON z API. Przy błędzie (np. API nie działa) rzuca wyjątek.
async function getJson(url) {
    const response = await fetch(url);
    if (!response.ok) {
        throw new Error(`${url}: kod ${response.status}`);
    }
    return response.json();
}

// --- Znaczniki ------------------------------------------------------------
// Ikona auta: kolorowe kółko ze strzałką obróconą zgodnie z kierunkiem jazdy
// (heading: 0 = północ, 90 = wschód), a pod nim nazwa auta.
function makeIcon(id, heading) {
    const wrapper = document.createElement("div");

    const arrow = document.createElement("div");
    arrow.className = "arrow";
    arrow.style.background = colorOf(id);
    arrow.style.transform = `rotate(${heading || 0}deg)`;
    arrow.textContent = "▲";
    wrapper.appendChild(arrow);

    const label = document.createElement("div");
    label.className = "label";
    // textContent (a nie innerHTML), bo nazwę auta może wpisać ktoś przez API.
    label.textContent = vehicles[id] ? vehicles[id].name : `Auto ${id}`;
    wrapper.appendChild(label);

    return L.divIcon({
        className: "vehicle-marker",
        html: wrapper,
        iconSize: [28, 28],
        iconAnchor: [14, 14],
    });
}

// Treść dymka po kliknięciu auta na mapie.
function popupContent(id) {
    const v = vehicles[id];
    const p = positions[id];
    const box = document.createElement("div");

    const title = document.createElement("strong");
    title.textContent = v ? `${v.name} (${v.plate})` : `Auto ${id}`;
    box.appendChild(title);

    const lines = [];
    if (v && v.model) lines.push(`Model: ${v.model}`);
    if (v) lines.push(`Status: ${v.status}`);
    if (p) {
        lines.push(`Prędkość: ${p.speed_kmh ?? "?"} km/h`);
        lines.push(`Kierunek: ${p.heading ?? "?"}°`);
        lines.push(`Ostatnia pozycja: ${new Date(p.ts).toLocaleTimeString("pl-PL")}`);
    }
    for (const line of lines) {
        box.appendChild(document.createElement("br"));
        box.appendChild(document.createTextNode(line));
    }
    return box;
}

function updateMarker(id) {
    const p = positions[id];
    const latlng = [p.lat, p.lon];

    if (!markers[id]) {
        // Nowe auto: tworzymy znacznik.
        markers[id] = L.marker(latlng, { icon: makeIcon(id, p.heading) })
            .addTo(map)
            .bindPopup(popupContent(id), { offset: [0, -10] })
            .on("click", () => selectVehicle(id));
        return;
    }

    // Znane auto: przesuwamy znacznik i obracamy tylko strzałkę.
    // (Nie podmieniamy całej ikony, bo wtedy otwarty dymek by migał.)
    const marker = markers[id];
    marker.setLatLng(latlng);
    const arrow = marker.getElement() && marker.getElement().querySelector(".arrow");
    if (arrow) arrow.style.transform = `rotate(${p.heading || 0}deg)`;
    marker.setPopupContent(popupContent(id)); // aktualna prędkość i czas w dymku
}

// --- Lista aut w panelu ---------------------------------------------------
function renderList() {
    listEl.replaceChildren();
    const ids = Object.keys(vehicles).map(Number).sort((a, b) => a - b);

    for (const id of ids) {
        const v = vehicles[id];
        const p = positions[id];

        const li = document.createElement("li");
        if (id === selectedId) li.classList.add("selected");
        li.addEventListener("click", () => selectVehicle(id, true));

        const dot = document.createElement("span");
        dot.className = "dot";
        dot.style.background = colorOf(id);
        li.appendChild(dot);

        const info = document.createElement("div");
        info.className = "vehicle-info";

        const name = document.createElement("strong");
        name.textContent = v.name;
        info.appendChild(name);
        info.appendChild(document.createElement("br"));

        const details = document.createElement("span");
        details.className = "muted";
        details.textContent = p
            ? `${v.plate} · ${p.speed_kmh ?? "?"} km/h`
            : `${v.plate} · brak pozycji`;
        info.appendChild(details);

        li.appendChild(info);
        listEl.appendChild(li);
    }
}

// --- Trasa wybranego auta -------------------------------------------------
async function selectVehicle(id, centerOnIt) {
    selectedId = id;
    renderList();
    if (centerOnIt && markers[id]) {
        map.panTo(markers[id].getLatLng());
        markers[id].openPopup();
    }
    await drawRoute();
}

async function drawRoute() {
    if (selectedId === null) return;
    const from = new Date(Date.now() - HISTORY_MINUTES * 60 * 1000).toISOString();
    try {
        const history = await getJson(`/vehicles/${selectedId}/history?from=${encodeURIComponent(from)}`);
        const points = history.map((p) => [p.lat, p.lon]);
        if (routeLine) routeLine.remove();
        routeLine = L.polyline(points, { color: colorOf(selectedId), weight: 4, opacity: 0.7 }).addTo(map);
    } catch (err) {
        console.error("Nie udało się pobrać trasy:", err);
    }
}

// --- Pobieranie danych z API ----------------------------------------------
async function refreshVehicles() {
    try {
        const list = await getJson("/vehicles");
        // Usunięte auta znikają z listy i z mapy.
        for (const id of Object.keys(vehicles)) delete vehicles[id];
        for (const v of list) vehicles[v.id] = v;
        for (const id of Object.keys(markers)) {
            if (!vehicles[id]) {
                markers[id].remove();
                delete markers[id];
                delete positions[id];
            }
        }
        renderList();
        // Nazwa auta mogła się zmienić (PUT w API), więc odświeżamy podpisy pod znacznikami.
        for (const id of Object.keys(markers)) {
            const label = markers[id].getElement() && markers[id].getElement().querySelector(".label");
            if (label) label.textContent = vehicles[id].name;
        }
    } catch (err) {
        setStatus(`Brak połączenia z API (${err.message})`, true);
    }
}

async function refreshPositions() {
    try {
        const latest = await getJson("/positions/latest");
        for (const p of latest) {
            if (!vehicles[p.vehicle_id]) continue; // auto spoza listy (np. dopiero dodane) pokażemy po odświeżeniu listy
            positions[p.vehicle_id] = p;
            updateMarker(p.vehicle_id);
        }
        renderList();

        // Za pierwszym razem ustaw mapę tak, żeby było widać wszystkie auta.
        if (firstFit && latest.length > 0) {
            map.fitBounds(L.latLngBounds(latest.map((p) => [p.lat, p.lon])), { padding: [60, 60] });
            firstFit = false;
        }

        setStatus(`Aut na mapie: ${latest.length} · odświeżono ${new Date().toLocaleTimeString("pl-PL")}`);
        if (selectedId !== null) drawRoute();
    } catch (err) {
        setStatus(`Brak połączenia z API (${err.message})`, true);
    }
}

// --- Start ----------------------------------------------------------------
async function start() {
    await refreshVehicles();   // najpierw lista aut, żeby znaczniki miały nazwy
    await refreshPositions();
    setInterval(refreshPositions, POSITIONS_EVERY_MS);
    setInterval(refreshVehicles, VEHICLES_EVERY_MS);
}

start();
