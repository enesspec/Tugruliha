import sys
import os
import json
import sqlite3

from datetime import datetime

from PySide6.QtCore import Qt, QObject, Slot, QFile, QIODevice, QUrl, QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QGridLayout, QLabel, QPushButton,
    QStackedWidget, QLineEdit, QTextEdit, QComboBox,
    QSpinBox, QFileDialog, QMessageBox, QFrame,
    QFormLayout, QGroupBox
)

from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebChannel import QWebChannel


def load_qwebchannel_script():
    """
    Qt'nin kendi QWebChannel JavaScript dosyasını Qt kaynaklarından okur.
    Böylece qrc URL'sinin QWebEngine tarafından yüklenmemesi sorununu önler.
    """
    qwebchannel_file = QFile(":/qtwebchannel/qwebchannel.js")

    if not qwebchannel_file.open(QIODevice.OpenModeFlag.ReadOnly):
        raise RuntimeError(
            "QWebChannel JavaScript dosyası yüklenemedi. "
            "PySide6.QtWebChannel kurulumunu kontrol et."
        )

    try:
        return bytes(qwebchannel_file.readAll()).decode("utf-8")
    finally:
        qwebchannel_file.close()


def prepare_map_html(html):
    """
    Harita HTML'indeki qrc script etiketini, Qt kaynağından okunan
    JavaScript koduyla değiştirir. Script ana harita kodundan önce gelir.
    """
    script_tag = '<script src="qrc:///qtwebchannel/qwebchannel.js"></script>'

    if script_tag not in html:
        raise RuntimeError("Harita HTML'inde QWebChannel script satırı bulunamadı.")

    qwebchannel_js = load_qwebchannel_script()
    inline_script = "<script>\n" + qwebchannel_js + "\n</script>"

    return html.replace(script_tag, inline_script, 1)


# =========================================================
# DOSYA VE VERİTABANI
# =========================================================

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "missions.db")

os.makedirs(DATA_DIR, exist_ok=True)


def get_connection():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def initialize_database():

    connection = get_connection()
    cursor = connection.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS missions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            mission_type TEXT,
            priority TEXT,
            altitude INTEGER,
            geometry TEXT,
            created_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS person_search (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            description TEXT,
            clothing TEXT,
            height TEXT,
            last_location TEXT,
            photo_path TEXT,
            created_at TEXT
        )
    """)

    connection.commit()
    connection.close()


def save_setting(key, value):

    connection = get_connection()

    connection.execute("""
        INSERT OR REPLACE INTO settings (key, value)
        VALUES (?, ?)
    """, (key, value))

    connection.commit()
    connection.close()


def load_setting(key):

    connection = get_connection()

    result = connection.execute(
        "SELECT value FROM settings WHERE key = ?",
        (key,)
    ).fetchone()

    connection.close()

    return result["value"] if result else None


# =========================================================
# HARİTA ORTAK CSS
# =========================================================

MAP_STYLE = """
<style>
html, body, #map {
    height: 100%;
    width: 100%;
    margin: 0;
    padding: 0;
}

.toolbar {
    position: absolute;
    z-index: 1000;
    top: 12px;
    left: 55px;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
    max-width: calc(100% - 75px);
}

.toolbar button {
    background: #172638;
    color: white;
    border: none;
    border-radius: 6px;
    padding: 9px 12px;
    font-size: 13px;
    cursor: pointer;
}

.toolbar button:hover {
    background: #2463a6;
}

.toolbar button.active {
    background: #15966b;
}

.status {
    position: absolute;
    z-index: 1000;
    bottom: 15px;
    left: 15px;
    background: white;
    padding: 9px 13px;
    border-radius: 6px;
    font-size: 12px;
    box-shadow: 0 2px 8px #0003;
}
</style>
"""


# =========================================================
# HARİTA 1: BÖLGE TARAMA
# =========================================================

MAP_HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">

<link rel="stylesheet"
href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">

""" + MAP_STYLE + """

</head>

<body>

<div id="map"></div>

<div class="toolbar">
    <button onclick="startRectangle()" id="rectBtn">
        ▭ Dikdörtgen
    </button>

    <button onclick="startPolygon()" id="polyBtn">
        ⬡ Çokgen
    </button>

    <button onclick="finishPolygon()">
        Tamamla
    </button>

    <button onclick="cancelDrawing()">
        İptal
    </button>
</div>

<div class="status" id="status">
    Çizim aracı seçilmedi.
</div>

<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>

<script>

const map = L.map('map').setView([37.9, 40.2], 7);

L.tileLayer(
    'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    {
        attribution: '© OpenStreetMap',
        maxZoom: 19
    }
).addTo(map);

let bridge = null;

new QWebChannel(qt.webChannelTransport, function(channel) {
    bridge = channel.objects.bridge;
});

var mode = null;
var firstPoint = null;
var polygonPoints = [];
var previewLayer = null;
var savedLayer = null;


function setStatus(text) {
    document.getElementById("status").innerText = text;
}


function setActiveButton(id) {

    document.getElementById("rectBtn").classList.remove("active");
    document.getElementById("polyBtn").classList.remove("active");

    if (id) {
        document.getElementById(id).classList.add("active");
    }
}


function startRectangle() {

    cancelDrawing();

    mode = "rectangle";

    setActiveButton("rectBtn");
    setStatus("Dikdörtgen için ilk köşeye tıkla.");
}


function startPolygon() {

    cancelDrawing();

    mode = "polygon";

    setActiveButton("polyBtn");
    setStatus("Çokgen köşelerini sırayla seç. Sonra Tamamla'ya bas.");
}


function cancelDrawing() {

    mode = null;
    firstPoint = null;
    polygonPoints = [];

    if (previewLayer) {
        map.removeLayer(previewLayer);
        previewLayer = null;
    }

    setActiveButton(null);
    setStatus("Çizim iptal edildi.");
}


function sendGeometry(layer) {

    const geojson = JSON.stringify(layer.toGeoJSON());

    if (bridge) {
        bridge.area_selected(geojson);
    }

}


map.on("click", function(event) {

    if (mode === "rectangle") {

        if (!firstPoint) {

            firstPoint = event.latlng;

            setStatus("İlk köşe seçildi. Şimdi karşı köşeye tıkla.");

            return;
        }

        const bounds = L.latLngBounds(
            firstPoint,
            event.latlng
        );

        if (savedLayer) {
            map.removeLayer(savedLayer);
        }

        if (previewLayer) {
            map.removeLayer(previewLayer);
        }

        savedLayer = L.rectangle(bounds, {
            color: "#15966b",
            weight: 3,
            fillOpacity: 0.2
        }).addTo(map);

        sendGeometry(savedLayer);

        mode = null;
        firstPoint = null;

        setActiveButton(null);
        setStatus("Tarama alanı kaydedildi.");

        return;
    }


    if (mode === "polygon") {

        polygonPoints.push(event.latlng);

        if (previewLayer) {
            map.removeLayer(previewLayer);
        }

        if (polygonPoints.length >= 2) {

            previewLayer = L.polyline(
                polygonPoints,
                {
                    color: "#15966b",
                    weight: 3
                }
            ).addTo(map);

        }

        setStatus(
            polygonPoints.length +
            " köşe seçildi. Tamamla'ya bas."
        );

    }

});


function finishPolygon() {

    if (mode !== "polygon") return;

    if (polygonPoints.length < 3) {

        setStatus("Çokgen için en az 3 köşe gerekli.");
        return;
    }

    if (previewLayer) {
        map.removeLayer(previewLayer);
        previewLayer = null;
    }

    if (savedLayer) {
        map.removeLayer(savedLayer);
    }

    savedLayer = L.polygon(
        polygonPoints,
        {
            color: "#15966b",
            weight: 3,
            fillOpacity: 0.2
        }
    ).addTo(map);

    sendGeometry(savedLayer);

    mode = null;
    polygonPoints = [];

    setActiveButton(null);
    setStatus("Tarama alanı kaydedildi.");

}


function loadArea(geojson) {

    if (savedLayer) {
        map.removeLayer(savedLayer);
        savedLayer = null;
    }

    if (!geojson) return;

    try {

        const data = JSON.parse(geojson);

        savedLayer = L.geoJSON(data, {
            style: {
                color: "#15966b",
                weight: 3,
                fillOpacity: 0.2
            }
        }).addTo(map);

        map.fitBounds(savedLayer.getBounds());

        setStatus("Kayıtlı tarama alanı yüklendi.");

    } catch(error) {
        console.error("Alan yükleme hatası:", error);
    }

}


function clearArea() {

    cancelDrawing();

    if (savedLayer) {
        map.removeLayer(savedLayer);
        savedLayer = null;
    }

    setStatus("Tarama alanı silindi.");

}

</script>

</body>
</html>
"""


# =========================================================
# HARİTA 2: KAYIP İNSAN ARAMA
# =========================================================

SEARCH_MAP_HTML = """
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">

<link rel="stylesheet"
href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">

""" + MAP_STYLE + """

</head>

<body>

<div id="map"></div>

<div class="toolbar">

    <button onclick="startPoint()" id="pointBtn">
        📍 Son Görüldüğü Yer
    </button>

    <button onclick="startRectangle()" id="rectBtn">
        ▭ Arama Dikdörtgeni
    </button>

    <button onclick="startPolygon()" id="polyBtn">
        ⬡ Arama Çokgeni
    </button>

    <button onclick="finishPolygon()">
        Tamamla
    </button>

    <button onclick="cancelDrawing()">
        İptal
    </button>

</div>

<div class="status" id="status">
    Bir işlem seç.
</div>

<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="qrc:///qtwebchannel/qwebchannel.js"></script>

<script>

const map = L.map('map').setView([37.9, 40.2], 7);

L.tileLayer(
    'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    {
        attribution: '© OpenStreetMap',
        maxZoom: 19
    }
).addTo(map);

let bridge = null;

new QWebChannel(qt.webChannelTransport, function(channel) {
    bridge = channel.objects.bridge;
});

var mode = null;
var firstPoint = null;
var polygonPoints = [];

var previewLayer = null;
var lastSeenMarker = null;
var searchAreaLayer = null;


function setStatus(text) {
    document.getElementById("status").innerText = text;
}


function setActiveButton(id) {

    ["pointBtn", "rectBtn", "polyBtn"].forEach(function(buttonId) {
        document.getElementById(buttonId).classList.remove("active");
    });

    if (id) {
        document.getElementById(id).classList.add("active");
    }

}


function cancelDrawing() {

    mode = null;
    firstPoint = null;
    polygonPoints = [];

    if (previewLayer) {
        map.removeLayer(previewLayer);
        previewLayer = null;
    }

    setActiveButton(null);
    setStatus("İşlem iptal edildi.");

}


function startPoint() {

    cancelDrawing();

    mode = "point";

    setActiveButton("pointBtn");
    setStatus("Son görüldüğü noktayı seçmek için haritaya tıkla.");

}


function startRectangle() {

    cancelDrawing();

    mode = "rectangle";

    setActiveButton("rectBtn");
    setStatus("Arama alanının ilk köşesine tıkla.");

}


function startPolygon() {

    cancelDrawing();

    mode = "polygon";

    setActiveButton("polyBtn");
    setStatus("Arama alanının köşelerini seç.");

}


function sendSearchArea(layer) {

    const geojson = JSON.stringify(layer.toGeoJSON());

    if (bridge) {
        bridge.search_area_selected(geojson);
    }

}


map.on("click", function(event) {

    // Son görüldüğü yer

    if (mode === "point") {

        if (lastSeenMarker) {
            map.removeLayer(lastSeenMarker);
        }

        lastSeenMarker = L.marker(event.latlng).addTo(map);

        lastSeenMarker.bindPopup("Son görüldüğü yer").openPopup();

        const coordinates = JSON.stringify({
            lat: event.latlng.lat,
            lng: event.latlng.lng
        });

        if (bridge) {
            bridge.last_seen_selected(coordinates);
        }

        mode = null;

        setActiveButton(null);
        setStatus("Son görüldüğü konum kaydedildi.");

        return;
    }


    // Dikdörtgen arama alanı

    if (mode === "rectangle") {

        if (!firstPoint) {

            firstPoint = event.latlng;

            setStatus("İlk köşe seçildi. Karşı köşeye tıkla.");

            return;
        }

        const bounds = L.latLngBounds(
            firstPoint,
            event.latlng
        );

        if (searchAreaLayer) {
            map.removeLayer(searchAreaLayer);
        }

        searchAreaLayer = L.rectangle(
            bounds,
            {
                color: "#2463a6",
                weight: 3,
                fillOpacity: 0.2
            }
        ).addTo(map);

        sendSearchArea(searchAreaLayer);

        mode = null;
        firstPoint = null;

        setActiveButton(null);
        setStatus("Arama alanı kaydedildi.");

        return;
    }


    // Çokgen arama alanı

    if (mode === "polygon") {

        polygonPoints.push(event.latlng);

        if (previewLayer) {
            map.removeLayer(previewLayer);
        }

        if (polygonPoints.length >= 2) {

            previewLayer = L.polyline(
                polygonPoints,
                {
                    color: "#2463a6",
                    weight: 3
                }
            ).addTo(map);

        }

        setStatus(
            polygonPoints.length +
            " köşe seçildi. Tamamla'ya bas."
        );

    }

});


function finishPolygon() {

    if (mode !== "polygon") return;

    if (polygonPoints.length < 3) {

        setStatus("En az 3 köşe seçmelisin.");
        return;
    }

    if (previewLayer) {
        map.removeLayer(previewLayer);
        previewLayer = null;
    }

    if (searchAreaLayer) {
        map.removeLayer(searchAreaLayer);
    }

    searchAreaLayer = L.polygon(
        polygonPoints,
        {
            color: "#2463a6",
            weight: 3,
            fillOpacity: 0.2
        }
    ).addTo(map);

    sendSearchArea(searchAreaLayer);

    mode = null;
    polygonPoints = [];

    setActiveButton(null);
    setStatus("Arama alanı kaydedildi.");

}


// Kayıtlı konumu yükle

function loadLastSeen(pointJson) {

    if (!pointJson) return;

    try {

        const point = JSON.parse(pointJson);

        if (lastSeenMarker) {
            map.removeLayer(lastSeenMarker);
        }

        lastSeenMarker = L.marker([
            point.lat,
            point.lng
        ]).addTo(map);

        lastSeenMarker.bindPopup("Son görüldüğü yer");

        map.setView([
            point.lat,
            point.lng
        ], 13);

    } catch(error) {
        console.error("Konum yükleme hatası:", error);
    }

}


// Kayıtlı arama alanını yükle

function loadSearchArea(areaJson) {

    if (searchAreaLayer) {
        map.removeLayer(searchAreaLayer);
        searchAreaLayer = null;
    }

    if (!areaJson) return;

    try {

        const data = JSON.parse(areaJson);

        searchAreaLayer = L.geoJSON(data, {
            style: {
                color: "#2463a6",
                weight: 3,
                fillOpacity: 0.2
            }
        }).addTo(map);

        map.fitBounds(searchAreaLayer.getBounds());

    } catch(error) {
        console.error("Arama alanı yükleme hatası:", error);
    }

}


function restoreSearchMap(pointJson, areaJson) {

    loadLastSeen(pointJson);
    loadSearchArea(areaJson);

}


function clearLastSeen() {

    if (lastSeenMarker) {
        map.removeLayer(lastSeenMarker);
        lastSeenMarker = null;
    }

}


function clearSearchArea() {

    cancelDrawing();

    if (searchAreaLayer) {
        map.removeLayer(searchAreaLayer);
        searchAreaLayer = null;
    }

}

</script>

</body>
</html>
"""


# =========================================================
# PYTHON - JAVASCRIPT HABERLEŞMESİ
# =========================================================

class MapBridge(QObject):

    def __init__(self, window):
        super().__init__()
        self.window = window

    @Slot(str)
    def area_selected(self, geojson):
        self.window.save_area(geojson)

    @Slot(str)
    def last_seen_selected(self, coordinates):
        self.window.save_last_seen(coordinates)

    @Slot(str)
    def search_area_selected(self, geojson):
        self.window.save_search_area(geojson)




# =========================================================
# ARDUPILOT MAVLINK TELEMETRI
# =========================================================

class MAVLinkWorker(QThread):
    telemetry_updated = Signal(dict)
    connection_status = Signal(str)

    def __init__(self, connection_string):
        super().__init__()
        self.connection_string = connection_string
        self.running = True

    def stop(self):
        self.running = False

    def run(self):
        try:
            from pymavlink import mavutil

            self.connection_status.emit("ArduPilot bağlantısı kuruluyor...")

            vehicle = mavutil.mavlink_connection(
                self.connection_string,
                autoreconnect=True
            )

            heartbeat = vehicle.wait_heartbeat(timeout=15)

            if heartbeat is None:
                self.connection_status.emit(
                    "Bağlantı zaman aşımına uğradı. heartbeat alınamadı."
                )
                vehicle.close()
                return

            self.connection_status.emit(
                f"Bağlandı | Sistem: {vehicle.target_system}"
            )

            data = {
                "latitude": None,
                "longitude": None,
                "altitude": None,
                "groundspeed": None,
                "climb": None,
                "battery": None,
                "voltage": None,
                "flight_mode": "Bilinmiyor",
                "gps_fix": None,
                "satellites": None,
                "roll": None,
                "pitch": None,
                "yaw": None,
            }

            while self.running:
                message = vehicle.recv_match(blocking=True, timeout=1)

                if message is None:
                    continue

                message_type = message.get_type()

                if message_type == "GLOBAL_POSITION_INT":
                    data["latitude"] = message.lat / 1e7
                    data["longitude"] = message.lon / 1e7
                    data["altitude"] = message.relative_alt / 1000.0

                elif message_type == "VFR_HUD":
                    data["groundspeed"] = message.groundspeed
                    data["climb"] = message.climb

                elif message_type == "SYS_STATUS":
                    if message.battery_remaining >= 0:
                        data["battery"] = message.battery_remaining
                    if message.voltage_battery != 65535:
                        data["voltage"] = message.voltage_battery / 1000.0

                elif message_type == "HEARTBEAT":
                    data["flight_mode"] = mavutil.mode_string_v10(message)

                elif message_type == "GPS_RAW_INT":
                    data["gps_fix"] = message.fix_type
                    data["satellites"] = message.satellites_visible

                elif message_type == "ATTITUDE":
                    import math
                    data["roll"] = math.degrees(message.roll)
                    data["pitch"] = math.degrees(message.pitch)
                    data["yaw"] = math.degrees(message.yaw)

                if message_type in (
                    "GLOBAL_POSITION_INT", "VFR_HUD", "SYS_STATUS",
                    "HEARTBEAT", "GPS_RAW_INT", "ATTITUDE"
                ):
                    self.telemetry_updated.emit(data.copy())

            vehicle.close()
            self.connection_status.emit("Bağlantı kapatıldı.")

        except ImportError:
            self.connection_status.emit(
                "pymavlink kurulu değil. Aktif Python ortamına "
                "'pip install pymavlink' komutunu uygula."
            )
        except Exception as error:
            self.connection_status.emit(f"MAVLink hatası: {error}")



# =========================================================
# ANA PENCERE
# =========================================================

class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle("TUĞRUL İHA | Search & Rescue")
        self.resize(1500, 900)

        self.saved_area = load_setting("scan_area")
        self.saved_last_seen = load_setting("last_seen_point")
        self.saved_search_area = load_setting("search_area")

        self.photo_path = ""
        self.mavlink_worker = None

        self.init_ui()

    # -----------------------------------------------------
    # ARAYÜZ
    # -----------------------------------------------------

    def init_ui(self):

        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        sidebar = QFrame()
        sidebar.setFixedWidth(245)
        sidebar.setObjectName("sidebar")

        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(15, 25, 15, 15)

        logo = QLabel("TUĞRUL İHA")
        logo.setObjectName("logo")

        subtitle = QLabel("SEARCH & RESCUE")
        subtitle.setObjectName("subtitle")

        sidebar_layout.addWidget(logo)
        sidebar_layout.addWidget(subtitle)
        sidebar_layout.addSpacing(30)

        self.stack = QStackedWidget()

        self.dashboard_page = self.create_dashboard_page()
        self.scan_page = self.create_scan_page()
        self.search_page = self.create_search_page()
        self.rescue_page = self.create_rescue_page()
        self.flight_page = self.create_flight_page()

        self.stack.addWidget(self.dashboard_page)
        self.stack.addWidget(self.scan_page)
        self.stack.addWidget(self.search_page)
        self.stack.addWidget(self.rescue_page)
        self.stack.addWidget(self.flight_page)

        menu = [
            ("Görev Merkezi", 0),
            ("Bölge Tarama", 1),
            ("Kayıp İnsan Arama", 2),
            ("İnsan Kurtarma", 3),
            ("Uçuş Verileri", 4)
        ]

        for name, index in menu:

            button = QPushButton(name)
            button.setObjectName("menuButton")

            button.clicked.connect(
                lambda checked=False, i=index: self.change_page(i)
            )

            sidebar_layout.addWidget(button)

        sidebar_layout.addStretch()

        version = QLabel("TUĞRUL İHA | V1.0")
        version.setObjectName("version")

        sidebar_layout.addWidget(version)

        main_layout.addWidget(sidebar)
        main_layout.addWidget(self.stack)

        self.apply_style()

    # -----------------------------------------------------
    # SAYFA DEĞİŞTİRME
    # -----------------------------------------------------

    def change_page(self, index):

        self.stack.setCurrentIndex(index)

        if index == 1:

            self.scan_map.page().runJavaScript(
                "setTimeout(() => map.invalidateSize(), 300);"
            )

        elif index == 2:

            self.search_map.page().runJavaScript(
                "setTimeout(() => map.invalidateSize(), 300);"
            )

    # -----------------------------------------------------
    # GÖREV MERKEZİ
    # -----------------------------------------------------

    def create_dashboard_page(self):

        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("Görev Merkezi")
        title.setObjectName("pageTitle")

        layout.addWidget(title)

        layout.addWidget(QLabel(
            "TUĞRUL İHA arama ve kurtarma görev yönetim sistemi."
        ))

        grid = QGridLayout()

        cards = [
            ("Bölge Tarama", "İHA'nın tarayacağı alanı belirle."),
            ("Kayıp İnsan Arama", "Kişinin son görüldüğü yeri işaretle."),
            ("İnsan Kurtarma", "Kurtarma görevini yönet."),
            ("Uçuş Verileri", "Uçuş bilgilerini takip et.")
        ]

        for i, (name, description) in enumerate(cards):

            card = QFrame()
            card.setObjectName("card")

            card_layout = QVBoxLayout(card)

            label = QLabel(name)
            label.setObjectName("cardTitle")

            text = QLabel(description)
            text.setWordWrap(True)

            card_layout.addWidget(label)
            card_layout.addWidget(text)

            grid.addWidget(card, i // 2, i % 2)

        layout.addLayout(grid)
        layout.addStretch()

        return page

    # -----------------------------------------------------
    # BÖLGE TARAMA
    # -----------------------------------------------------

    def create_scan_page(self):

        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("Bölge Tarama")
        title.setObjectName("pageTitle")

        layout.addWidget(title)

        layout.addWidget(QLabel(
            "Dikdörtgen veya çokgen çizerek tarama alanını belirle."
        ))

        form = QHBoxLayout()

        self.scan_name = QLineEdit()
        self.scan_name.setPlaceholderText("Görev adı")

        self.scan_priority = QComboBox()
        self.scan_priority.addItems(["Düşük", "Orta", "Yüksek", "Acil"])

        self.scan_altitude = QSpinBox()
        self.scan_altitude.setRange(10, 500)
        self.scan_altitude.setValue(80)
        self.scan_altitude.setSuffix(" m")

        form.addWidget(QLabel("Görev:"))
        form.addWidget(self.scan_name)

        form.addWidget(QLabel("Öncelik:"))
        form.addWidget(self.scan_priority)

        form.addWidget(QLabel("İrtifa:"))
        form.addWidget(self.scan_altitude)

        layout.addLayout(form)

        self.scan_map = QWebEngineView()
        self.scan_map.setMinimumHeight(500)

        self.scan_bridge = MapBridge(self)

        self.scan_channel = QWebChannel(self.scan_map.page())
        self.scan_channel.registerObject("bridge", self.scan_bridge)

        self.scan_map.page().setWebChannel(self.scan_channel)

        self.scan_map.loadFinished.connect(self.restore_scan_map)
        self.scan_map.setHtml(prepare_map_html(MAP_HTML), QUrl("https://tuğrul-iha.local/"))

        layout.addWidget(self.scan_map)

        buttons = QHBoxLayout()

        save_button = QPushButton("Görevi Kaydet")
        save_button.clicked.connect(self.save_scan_mission)

        reset_button = QPushButton("Tarama Alanını Sıfırla")
        reset_button.clicked.connect(self.reset_scan_area)

        buttons.addWidget(save_button)
        buttons.addWidget(reset_button)

        layout.addLayout(buttons)

        return page

    # -----------------------------------------------------
    # KAYIP İNSAN ARAMA
    # -----------------------------------------------------

    def create_search_page(self):

        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("Kayıp İnsan Arama")
        title.setObjectName("pageTitle")

        layout.addWidget(title)

        layout.addWidget(QLabel(
            "Son görüldüğü yeri işaretle ve istersen çevresine arama alanı çiz."
        ))

        content = QHBoxLayout()

        # HARİTA

        map_layout = QVBoxLayout()

        self.search_map = QWebEngineView()
        self.search_map.setMinimumHeight(550)
        self.search_map.setMinimumWidth(600)

        self.search_bridge = MapBridge(self)

        self.search_channel = QWebChannel(self.search_map.page())
        self.search_channel.registerObject("bridge", self.search_bridge)

        self.search_map.page().setWebChannel(self.search_channel)

        self.search_map.loadFinished.connect(self.restore_search_map)
        self.search_map.setHtml(prepare_map_html(SEARCH_MAP_HTML), QUrl("https://tuğrul-iha.local/"))

        map_layout.addWidget(self.search_map)

        reset_buttons = QHBoxLayout()

        reset_point = QPushButton("Konumu Sıfırla")
        reset_point.clicked.connect(self.reset_last_seen)

        reset_area = QPushButton("Arama Alanını Sıfırla")
        reset_area.clicked.connect(self.reset_search_area)

        reset_buttons.addWidget(reset_point)
        reset_buttons.addWidget(reset_area)

        map_layout.addLayout(reset_buttons)

        content.addLayout(map_layout, 3)

        # KİŞİ BİLGİLERİ

        group = QGroupBox("Kayıp Kişi Bilgileri")
        form = QFormLayout(group)

        self.person_name = QLineEdit()

        self.person_description = QTextEdit()
        self.person_description.setMaximumHeight(100)

        self.person_clothing = QLineEdit()
        self.person_height = QLineEdit()

        self.last_location = QLineEdit()
        self.last_location.setReadOnly(True)

        self.photo_label = QLabel("Fotoğraf seçilmedi")

        photo_button = QPushButton("Fotoğraf Seç")
        photo_button.clicked.connect(self.select_person_photo)

        photo_layout = QVBoxLayout()
        photo_layout.addWidget(self.photo_label)
        photo_layout.addWidget(photo_button)

        photo_widget = QWidget()
        photo_widget.setLayout(photo_layout)

        form.addRow("İsim:", self.person_name)
        form.addRow("Açıklama:", self.person_description)
        form.addRow("Kıyafet:", self.person_clothing)
        form.addRow("Boy:", self.person_height)
        form.addRow("Son Görüldüğü Yer:", self.last_location)
        form.addRow("Fotoğraf:", photo_widget)

        save_button = QPushButton("Kişi Bilgilerini Kaydet")
        save_button.clicked.connect(self.save_person_search)

        form.addRow(save_button)

        content.addWidget(group, 2)

        layout.addLayout(content)

        return page

    # -----------------------------------------------------
    # İNSAN KURTARMA
    # -----------------------------------------------------

    def create_rescue_page(self):

        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("İnsan Kurtarma")
        title.setObjectName("pageTitle")

        layout.addWidget(title)

        layout.addWidget(QLabel(
            "Tespit edilen kişinin kurtarma sürecini yönet."
        ))

        info = QLabel(
            "Sonraki geliştirme aşamasında:\n\n"
            "• Kişi konumu\n"
            "• RGB ve termal görüntü kanıtları\n"
            "• Kara / su durumu\n"
            "• Can simidi bırakma seçeneği\n"
            "• Operatör onayı"
        )

        info.setObjectName("infoBox")

        layout.addWidget(info)
        layout.addStretch()

        return page

    # -----------------------------------------------------
    # UÇUŞ VERİLERİ
    # -----------------------------------------------------

    def create_flight_page(self):

        page = QWidget()
        layout = QVBoxLayout(page)

        title = QLabel("Uçuş Verileri")
        title.setObjectName("pageTitle")
        layout.addWidget(title)

        connection_group = QGroupBox("ArduPilot / MAVLink Bağlantısı")
        connection_layout = QHBoxLayout(connection_group)

        self.mavlink_address = QLineEdit("tcp:127.0.0.1:5762")
        self.mavlink_address.setPlaceholderText(
            "Örnek: tcp:127.0.0.1:5762 veya udp:127.0.0.1:14550"
        )

        self.mavlink_connect_button = QPushButton("Bağlan")
        self.mavlink_connect_button.clicked.connect(self.toggle_mavlink)

        connection_layout.addWidget(QLabel("Bağlantı adresi:"))
        connection_layout.addWidget(self.mavlink_address, 1)
        connection_layout.addWidget(self.mavlink_connect_button)
        layout.addWidget(connection_group)

        self.flight_status = QLabel("Bağlantı kurulmadı.")
        self.flight_status.setObjectName("infoBox")
        self.flight_status.setWordWrap(True)
        layout.addWidget(self.flight_status)

        telemetry_group = QGroupBox("Canlı Telemetri")
        telemetry_layout = QGridLayout(telemetry_group)

        self.telemetry_labels = {}
        fields = [
            ("flight_mode", "Uçuş modu"),
            ("latitude", "Enlem"),
            ("longitude", "Boylam"),
            ("altitude", "Bağıl irtifa"),
            ("groundspeed", "Yer hızı"),
            ("climb", "Dikey hız"),
            ("battery", "Batarya"),
            ("voltage", "Batarya voltajı"),
            ("gps_fix", "GPS fix"),
            ("satellites", "Uydu sayısı"),
            ("roll", "Roll"),
            ("pitch", "Pitch"),
            ("yaw", "Yaw"),
        ]

        for index, (key, caption) in enumerate(fields):
            value_label = QLabel("--")
            value_label.setObjectName("infoBox")
            value_label.setMinimumWidth(150)
            self.telemetry_labels[key] = value_label

            row = index // 2
            column = (index % 2) * 2
            telemetry_layout.addWidget(QLabel(caption + ":"), row, column)
            telemetry_layout.addWidget(value_label, row, column + 1)

        layout.addWidget(telemetry_group)
        layout.addStretch()
        return page

    # -----------------------------------------------------
    # MAVLINK BAĞLANTISI
    # -----------------------------------------------------

    def toggle_mavlink(self):

        if self.mavlink_worker and self.mavlink_worker.isRunning():
            self.mavlink_worker.stop()
            self.mavlink_worker.wait(2500)
            self.mavlink_connect_button.setText("Bağlan")
            self.flight_status.setText("Bağlantı kapatıldı.")
            return

        connection_string = self.mavlink_address.text().strip()

        if not connection_string:
            QMessageBox.warning(
                self, "Bağlantı adresi eksik",
                "ArduPilot bağlantı adresini gir."
            )
            return

        self.mavlink_connect_button.setEnabled(False)
        self.flight_status.setText("Bağlantı başlatılıyor...")

        self.mavlink_worker = MAVLinkWorker(connection_string)
        self.mavlink_worker.connection_status.connect(
            self.update_mavlink_status
        )
        self.mavlink_worker.telemetry_updated.connect(
            self.update_telemetry
        )
        self.mavlink_worker.finished.connect(
            self.mavlink_thread_finished
        )
        self.mavlink_worker.start()

    def update_mavlink_status(self, message):

        self.flight_status.setText(message)

        if self.mavlink_worker and self.mavlink_worker.isRunning():
            self.mavlink_connect_button.setText("Bağlantıyı Kes")
        else:
            self.mavlink_connect_button.setText("Bağlan")

        self.mavlink_connect_button.setEnabled(True)

    def mavlink_thread_finished(self):

        self.mavlink_connect_button.setText("Bağlan")
        self.mavlink_connect_button.setEnabled(True)

    def update_telemetry(self, data):

        units = {
            "altitude": " m",
            "groundspeed": " m/s",
            "climb": " m/s",
            "battery": " %",
            "voltage": " V",
            "roll": "°",
            "pitch": "°",
            "yaw": "°",
        }

        for key, label in self.telemetry_labels.items():
            value = data.get(key)

            if value is None:
                continue

            if isinstance(value, float):
                display = f"{value:.6f}" if key in (
                    "latitude", "longitude"
                ) else f"{value:.1f}"
            else:
                display = str(value)

            if key == "gps_fix":
                fix_names = {
                    0: "Yok", 1: "GPS yok", 2: "2D", 3: "3D",
                    4: "DGPS", 5: "RTK Float", 6: "RTK Fixed"
                }
                display = fix_names.get(value, str(value))

            label.setText(display + units.get(key, ""))

    # =====================================================
    # HARİTA KAYITLARI
    # =====================================================

    def save_area(self, geojson):

        self.saved_area = geojson
        save_setting("scan_area", geojson)

    def save_last_seen(self, coordinates):

        self.saved_last_seen = coordinates

        save_setting("last_seen_point", coordinates)

        try:

            point = json.loads(coordinates)

            self.last_location.setText(
                f"Enlem: {point['lat']:.6f} | "
                f"Boylam: {point['lng']:.6f}"
            )

        except Exception as error:
            print("Koordinat hatası:", error)

    def save_search_area(self, geojson):

        self.saved_search_area = geojson

        save_setting("search_area", geojson)

    # =====================================================
    # HARİTA GERİ YÜKLEME
    # =====================================================

    def restore_scan_map(self, success):

        if not success:
            print("Tarama haritası yüklenemedi.")
            return

        if self.saved_area:

            data = json.dumps(self.saved_area)

            self.scan_map.page().runJavaScript(
                f"loadArea({data});"
            )

    def restore_search_map(self, success):

        if not success:
            print("Arama haritası yüklenemedi.")
            return

        point = json.dumps(self.saved_last_seen or "")
        area = json.dumps(self.saved_search_area or "")

        self.search_map.page().runJavaScript(
            f"restoreSearchMap({point}, {area});"
        )

        if self.saved_last_seen:

            try:

                coordinates = json.loads(self.saved_last_seen)

                self.last_location.setText(
                    f"Enlem: {coordinates['lat']:.6f} | "
                    f"Boylam: {coordinates['lng']:.6f}"
                )

            except Exception as error:
                print("Konum geri yükleme hatası:", error)

    # =====================================================
    # SIFIRLAMA
    # =====================================================

    def reset_scan_area(self):

        answer = QMessageBox.question(
            self,
            "Tarama Alanı",
            "Tarama alanı silinsin mi?"
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        self.saved_area = None
        save_setting("scan_area", "")

        self.scan_map.page().runJavaScript("clearArea();")

    def reset_last_seen(self):

        answer = QMessageBox.question(
            self,
            "Son Görüldüğü Yer",
            "Kayıtlı konum silinsin mi?"
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        self.saved_last_seen = None
        save_setting("last_seen_point", "")

        self.last_location.clear()

        self.search_map.page().runJavaScript("clearLastSeen();")

    def reset_search_area(self):

        answer = QMessageBox.question(
            self,
            "Arama Alanı",
            "Arama alanı silinsin mi?"
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        self.saved_search_area = None
        save_setting("search_area", "")

        self.search_map.page().runJavaScript("clearSearchArea();")

    # =====================================================
    # GÖREV KAYDETME
    # =====================================================

    def save_scan_mission(self):

        name = self.scan_name.text().strip()

        if not name:
            QMessageBox.warning(
                self,
                "Eksik Bilgi",
                "Görev adı gir."
            )
            return

        if not self.saved_area:
            QMessageBox.warning(
                self,
                "Eksik Bilgi",
                "Önce haritadan tarama alanı çiz."
            )
            return

        connection = get_connection()

        connection.execute("""
            INSERT INTO missions (
                name, mission_type, priority,
                altitude, geometry, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            name,
            "area_scan",
            self.scan_priority.currentText(),
            self.scan_altitude.value(),
            self.saved_area,
            datetime.now().isoformat()
        ))

        connection.commit()
        connection.close()

        QMessageBox.information(
            self,
            "Başarılı",
            "Tarama görevi kaydedildi."
        )

    # =====================================================
    # KİŞİ FOTOĞRAFI
    # =====================================================

    def select_person_photo(self):

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Fotoğraf Seç",
            "",
            "Görseller (*.png *.jpg *.jpeg *.bmp)"
        )

        if path:

            self.photo_path = path
            self.photo_label.setText(os.path.basename(path))

    # =====================================================
    # KİŞİ KAYDETME
    # =====================================================

    def save_person_search(self):

        location = self.last_location.text().strip()

        if not location:
            QMessageBox.warning(
                self,
                "Konum Eksik",
                "Önce haritadan son görüldüğü yeri seç."
            )
            return

        connection = get_connection()

        connection.execute("""
            INSERT INTO person_search (
                name, description, clothing,
                height, last_location, photo_path, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            self.person_name.text(),
            self.person_description.toPlainText(),
            self.person_clothing.text(),
            self.person_height.text(),
            location,
            self.photo_path,
            datetime.now().isoformat()
        ))

        connection.commit()
        connection.close()

        QMessageBox.information(
            self,
            "Başarılı",
            "Kayıp kişi bilgileri kaydedildi."
        )

    # =====================================================
    # TASARIM
    # =====================================================

    def apply_style(self):

        self.setStyleSheet("""
            QMainWindow {
                background-color: #f3f5f8;
            }

            QWidget {
                font-family: Ubuntu;
                font-size: 14px;
                color: #202b3c;
            }

            #sidebar {
                background-color: #172638;
            }

            #logo {
                color: white;
                font-size: 27px;
                font-weight: bold;
            }

            #subtitle {
                color: #9aabba;
                font-size: 12px;
                font-weight: bold;
            }

            #version {
                color: #9aabba;
                font-size: 11px;
            }

            #menuButton {
                color: white;
                background-color: transparent;
                text-align: left;
                padding: 13px;
                border: none;
                border-radius: 7px;
                font-weight: bold;
            }

            #menuButton:hover {
                background-color: #30465d;
            }

            #pageTitle {
                font-size: 27px;
                font-weight: bold;
                color: #172638;
                padding-bottom: 8px;
            }

            #card {
                background-color: white;
                border-radius: 10px;
                border: 1px solid #e0e5eb;
                padding: 15px;
                min-height: 110px;
            }

            #cardTitle {
                font-size: 18px;
                font-weight: bold;
                color: #172638;
            }

            #infoBox {
                background-color: white;
                border: 1px solid #e0e5eb;
                border-radius: 8px;
                padding: 20px;
            }

            QLineEdit, QTextEdit, QComboBox, QSpinBox {
                background-color: white;
                border: 1px solid #ccd4de;
                border-radius: 5px;
                padding: 8px;
            }

            QPushButton {
                background-color: #2463a6;
                color: white;
                border: none;
                border-radius: 6px;
                padding: 10px 14px;
                font-weight: bold;
            }

            QPushButton:hover {
                background-color: #174d86;
            }

            QGroupBox {
                font-weight: bold;
                border: 1px solid #d7dfe8;
                border-radius: 8px;
                margin-top: 10px;
                padding: 12px;
                background-color: white;
            }

            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }
        """)


# =========================================================
# BAŞLAT
# =========================================================

if __name__ == "__main__":

    initialize_database()

    app = QApplication(sys.argv)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())
