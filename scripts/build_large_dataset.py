"""Build the large ABROAD dataset from public sources (Milestone 4 data plan).

Sources in data/raw/ (download with scripts/download_datasets.py):
  osm_tr_charging_stations.json   OpenStreetMap, amenity=charging_station in Turkey (ODbL 1.0)
  osm_tr_station_admin_areas.json OpenStreetMap province (admin_level 4) and district (6) per station
  ev_specs_2025.csv               EV Specs Dataset 2025, ev-database.org scrape (CC BY 4.0)
  wa_ev_population.csv            Washington State DOL Electric Vehicle Population Data (Kaggle mirror)
  paloalto_ev_sessions_2011_2020.csv  City of Palo Alto EV charging sessions (AC, Level 2)
  dundee_ev_sessions_2025.csv     Dundee City Council EV charge point usage Jan-Aug 2025 (AC, rapid, ultra rapid)

Mapping (what comes from where):
  ChargingStation   <- OSM: coordinates, name, operator, opening_hours, address; province/district from OSM areas
  StationOperator   <- distinct OSM operator names; tax number and phone are generated
  ChargingPoint     <- OSM socket:* counts and outputs; points without socket tags use capacity and defaults
  Vehicle           <- make/model frequency of WA battery-electric vehicles joined with EV Specs 2025 for
                       battery kWh and fast-charge port; Nissan Leaf and Togg T10X from manufacturer specs
  Reservation/      <- real session start time-of-day, weekday, duration and energy: Palo Alto for AC points,
  ChargingSession      Dundee rapid/ultra-rapid for DC points; moved onto a 2026 calendar keeping weekday and hour
  User, PaymentMethod, Payment, Review <- generated (no open Turkish personal or payment data exists)

Every generated row is checked against the same rules as the triggers before the SQL is written.
Output: sql/seed_large/*.sql and data/processed/*.csv. Run: python scripts/build_large_dataset.py
"""

from __future__ import annotations

import bisect
import csv
import json
import math
import random
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd
from faker import Faker

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
OUT = ROOT / "sql" / "seed_large"

SEED = 302
NOW = datetime(2026, 12, 11, 15, 0)
WINDOW_START = date(2026, 6, 11)
WINDOW_END = date(2026, 12, 25)
TARGET_STATIONS = 300
TARGET_USERS = 1000
ADMINS = 5
TARGET_RESERVATIONS = 40_000
TARGET_REVIEWS = 2_500
TOGG_SHARE = 0.15
MAX_POINTS_PER_STATION = 8
PASSWORD_HASH = "$2b$12$ZnTdt2xW9pg4VuEr5Y53puDL90uU7MUGhp9qx2nJYuToWbBUQ0Phq"  # bcrypt("Test1234!")

OPERATOR_NAMES = {
    "sharz": "Sharz.net", "sharz.net": "Sharz.net", "zes": "ZES", "eşarj": "Eşarj", "esarj": "Eşarj",
    "tesla": "Tesla", "tesla, inc.": "Tesla", "voltrun": "Voltrun", "trugo": "Trugo", "togg": "Togg",
    "wat mobilite": "WAT Mobilite", "wat": "WAT Mobilite", "shell recharge": "Shell Recharge",
    "shell": "Shell Recharge", "astor enerji": "Astor Enerji",
}
# TRY per kWh by charger class; operators shift the base by a small fixed amount.
TARIFF = {"AC": Decimal("10.49"), "DC": Decimal("14.99"), "HPC": Decimal("16.49")}
SUPPLEMENT_SPECS = [  # manufacturer specifications for models missing from EV Specs 2025
    {"brand": "Nissan", "model": "Leaf 40 kWh", "battery_capacity_kWh": 40.0, "fast_charge_port": "CHAdeMO",
     "fast_charging_power_kw_dc": 46.0, "wa_key": ("NISSAN", "LEAF")},
    {"brand": "Nissan", "model": "Leaf e+ 62 kWh", "battery_capacity_kWh": 62.0, "fast_charge_port": "CHAdeMO",
     "fast_charging_power_kw_dc": 70.0, "wa_key": ("NISSAN", "LEAF")},
    {"brand": "Togg", "model": "T10X V1 RWD Standard Range", "battery_capacity_kWh": 52.4, "fast_charge_port": "CCS",
     "fast_charging_power_kw_dc": 150.0, "wa_key": ("TOGG", "T10X")},
    {"brand": "Togg", "model": "T10X V2 RWD Long Range", "battery_capacity_kWh": 88.5, "fast_charge_port": "CCS",
     "fast_charging_power_kw_dc": 180.0, "wa_key": ("TOGG", "T10X")},
]
# WA (make, model) -> (spec brand, spec model prefix)
WA_TO_SPEC = {
    ("TESLA", "MODEL 3"): ("Tesla", "Model 3"), ("TESLA", "MODEL Y"): ("Tesla", "Model Y"),
    ("TESLA", "MODEL S"): ("Tesla", "Model S"), ("TESLA", "MODEL X"): ("Tesla", "Model X"),
    ("VOLKSWAGEN", "ID.4"): ("Volkswagen", "ID.4"), ("FORD", "MUSTANG MACH-E"): ("Ford", "Mustang Mach-E"),
    ("KIA", "NIRO"): ("Kia", "Niro EV"), ("KIA", "EV6"): ("Kia", "EV6"), ("HYUNDAI", "IONIQ 5"): ("Hyundai", "IONIQ 5"),
    ("HYUNDAI", "KONA ELECTRIC"): ("Hyundai", "Kona Electric"), ("FIAT", "500"): ("Fiat", "500e"),
    ("POLESTAR", "PS2"): ("Polestar", "2"), ("MINI", "HARDTOP"): ("MINI", "Cooper"),
    ("VOLVO", "XC40"): ("Volvo", "EX40"), ("VOLVO", "C40"): ("Volvo", "EC40"), ("PORSCHE", "TAYCAN"): ("Porsche", "Taycan"),
    ("BMW", "I4"): ("BMW", "i4"), ("BMW", "IX"): ("BMW", "iX"), ("AUDI", "E-TRON GT"): ("Audi", "e-tron GT"),
    ("JAGUAR", "I-PACE"): ("Jaguar", "I-Pace"), ("TOYOTA", "BZ4X"): ("Toyota", "bZ4X"),
    ("MERCEDES-BENZ", "EQS-CLASS SEDAN"): ("Mercedes-Benz", "EQS"), ("LUCID", "AIR"): ("Lucid", "Air"),
    ("NISSAN", "ARIYA"): ("Nissan", "Ariya"), ("CADILLAC", "LYRIQ"): None,
}
PLATE_LETTERS = "ABCDEFGHJKLMNOPRSTUVYZ"
PROVINCE_CODES = {
    "Adana": 1, "Adıyaman": 2, "Afyonkarahisar": 3, "Ağrı": 4, "Amasya": 5, "Ankara": 6, "Antalya": 7, "Artvin": 8,
    "Aydın": 9, "Balıkesir": 10, "Bilecik": 11, "Bingöl": 12, "Bitlis": 13, "Bolu": 14, "Burdur": 15, "Bursa": 16,
    "Çanakkale": 17, "Çankırı": 18, "Çorum": 19, "Denizli": 20, "Diyarbakır": 21, "Edirne": 22, "Elazığ": 23,
    "Erzincan": 24, "Erzurum": 25, "Eskişehir": 26, "Gaziantep": 27, "Giresun": 28, "Gümüşhane": 29, "Hakkâri": 30,
    "Hatay": 31, "Isparta": 32, "Mersin": 33, "İstanbul": 34, "İzmir": 35, "Kars": 36, "Kastamonu": 37,
    "Kayseri": 38, "Kırklareli": 39, "Kırşehir": 40, "Kocaeli": 41, "Konya": 42, "Kütahya": 43, "Malatya": 44,
    "Manisa": 45, "Kahramanmaraş": 46, "Mardin": 47, "Muğla": 48, "Muş": 49, "Nevşehir": 50, "Niğde": 51,
    "Ordu": 52, "Rize": 53, "Sakarya": 54, "Samsun": 55, "Siirt": 56, "Sinop": 57, "Sivas": 58, "Tekirdağ": 59,
    "Tokat": 60, "Trabzon": 61, "Tunceli": 62, "Şanlıurfa": 63, "Uşak": 64, "Van": 65, "Yozgat": 66,
    "Zonguldak": 67, "Aksaray": 68, "Bayburt": 69, "Karaman": 70, "Kırıkkale": 71, "Batman": 72, "Şırnak": 73,
    "Bartın": 74, "Ardahan": 75, "Iğdır": 76, "Yalova": 77, "Karabük": 78, "Kilis": 79, "Osmaniye": 80, "Düzce": 81,
}
REVIEW_TEXT = {
    5: ["Hızlı şarj oldu, nokta boştu.", "Temiz ve kolay bulunuyor.", "Uygulamayla sorunsuz başladı.",
        "Tam rezervasyon saatinde hazırdı.", "Fiyat ve hız dengeli.", "Gece de güvenli ve aydınlık."],
    4: ["Genel olarak iyi, girişte kısa bekleme oldu.", "Şarj hızı beklenene yakın.", "Konum iyi, tabelalar az.",
        "İyi deneyim, otopark ücreti ayrı.", "Sorunsuz ama kablo kısa."],
    3: ["Ortalama bir istasyon.", "Güç değeri yazılandan düşüktü.", "Yoğun saatte sıra vardı.",
        "Çalışıyor ama bakım ister.", "Uygulama bağlantısı geç kurdu."],
    2: ["Şarj iki kez kesildi.", "Nokta bulunduğumda başka araç park etmişti.", "Yazan güce hiç çıkmadı.",
        "Ödeme ekranı takıldı."],
    1: ["Nokta arızalıydı, şarj başlamadı.", "Rezervasyona rağmen nokta doluydu.", "Kablo hasarlıydı."],
}
RATING_WEIGHTS = [(5, 0.40), (4, 0.32), (3, 0.15), (2, 0.08), (1, 0.05)]


# ------------------------------------------------------------------ data classes

@dataclass
class Station:
    """One ChargingStation row plus the source id it came from."""

    station_id: int
    operator_id: int
    name: str
    address: str
    city: str
    district: str
    latitude: Decimal
    longitude: Decimal
    open_time: time
    close_time: time
    status: str = "active"
    osm_ref: str = ""


@dataclass
class Point:
    """One ChargingPoint row; kind is AC, DC or HPC (>= 150 kW)."""

    point_id: int
    station_id: int
    point_no: str
    connector_type: str
    power_kw: Decimal
    price_per_kwh: Decimal
    kind: str
    status: str = "operational"
    source: str = "osm"


@dataclass
class Vehicle:
    """One Vehicle row with the DC power used to cap session energy."""

    vehicle_id: int
    user_id: int
    plate: str
    make: str
    model: str
    battery_kwh: Decimal
    connector_type: str
    dc_kw: float
    busy: list = field(default_factory=list)


# ------------------------------------------------------------------ helpers

def money(value: float | Decimal) -> Decimal:
    """Round to kuruş.

    Input: number.
    Output: Decimal with two decimals.
    """
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def ascii_slug(text: str) -> str:
    """Turn a Turkish name into an e-mail-safe slug.

    Input: text such as 'Çağla Öztürk'.
    Output: 'cagla.ozturk'.
    """
    table = str.maketrans("çğıöşüÇĞİÖŞÜ", "cgiosuCGIOSU")
    text = unicodedata.normalize("NFKD", text.translate(table)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]+", ".", text.lower()).strip(".")


def sql(value) -> str:
    """Render one value as a SQL literal.

    Input: None, bool, number, Decimal, date/datetime/time or text.
    Output: literal text.
    """
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    if isinstance(value, datetime):
        return "'" + value.strftime("%Y-%m-%d %H:%M:%S") + "'"
    if isinstance(value, time):
        return "'" + value.strftime("%H:%M:%S") + "'"
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def parse_hours(text: str | None) -> tuple[time, time]:
    """Read OSM opening_hours into one same-day window.

    Input: OSM value such as '24/7', 'Mo-Su 10:00-22:00' or None.
    Output: (open, close). Unknown or overnight values become 00:00:00-23:59:59.
    """
    if text:
        match = re.search(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})", text)
        if match and text.strip() != "24/7":
            start = time(int(match[1]) % 24, int(match[2]))
            end_hour = int(match[3])
            end = time(23, 59, 59) if end_hour >= 24 else time(end_hour, int(match[4]))
            if start < end:
                return start, end
    return time(0, 0), time(23, 59, 59)


def kw(text: str | None) -> float | None:
    """Parse an OSM power value.

    Input: '120 kW', '22kW', '7.4 kW' or None.
    Output: kilowatts, or None.
    """
    if not text:
        return None
    match = re.search(r"(\d+(?:[.,]\d+)?)\s*kW", text, re.I)
    return float(match[1].replace(",", ".")) if match else None


def count(text: str | None) -> int:
    """Parse an OSM socket count.

    Input: '2', 'yes' or None.
    Output: integer count (yes = 1).
    """
    if not text:
        return 0
    if text.strip().isdigit():
        return int(text)
    return 1 if text.strip().lower() == "yes" else 0


def overlaps(intervals: list, start: datetime, end: datetime) -> bool:
    """Check a sorted interval list for overlap.

    Input: list of (start, end) sorted by start, and a candidate interval.
    Output: True when the candidate overlaps any interval.
    """
    index = bisect.bisect_left(intervals, (start, start))
    for neighbour in intervals[max(0, index - 1): index + 1]:
        if neighbour[0] < end and neighbour[1] > start:
            return True
    return False


def compatible(vehicle_connector: str, point_connector: str) -> bool:
    """Connector rule of sp_assert_reservation_refs.

    Input: vehicle and point connector.
    Output: True when the car may charge there.
    """
    return (vehicle_connector == point_connector
            or (vehicle_connector == "CCS2" and point_connector == "Type2")
            or (vehicle_connector == "CCS1" and point_connector == "Type1"))


# ------------------------------------------------------------------ stations, operators, points

def load_stations(rng: random.Random) -> tuple[list[Station], list[str], list[Point]]:
    """Select stations from OSM and derive operators and points.

    Input: random generator.
    Output: (stations, operator names in operator_id order, points).
    """
    elements = json.load(open(RAW / "osm_tr_charging_stations.json", encoding="utf-8"))["elements"]
    areas: dict[tuple, dict] = {}
    current = None
    for element in json.load(open(RAW / "osm_tr_station_admin_areas.json", encoding="utf-8"))["elements"]:
        if element["type"] in ("node", "way", "relation"):
            current = (element["type"], element["id"])
            areas[current] = {}
        elif current is not None:
            areas[current][element["tags"].get("admin_level")] = element["tags"].get("name")

    candidates = []
    seen_locations = set()
    for element in elements:
        tags = element.get("tags", {})
        if tags.get("access") in ("private", "customers", "no") or tags.get("disused") == "yes":
            continue
        lat = element.get("lat", element.get("center", {}).get("lat"))
        lon = element.get("lon", element.get("center", {}).get("lon"))
        admin = areas.get((element["type"], element["id"]), {})
        operator_raw = (tags.get("operator") or tags.get("brand") or tags.get("network") or "").strip()
        if lat is None or not operator_raw or not admin.get("4") or not admin.get("6"):
            continue
        location = (Decimal(str(lat)).quantize(Decimal("0.000001")), Decimal(str(lon)).quantize(Decimal("0.000001")))
        if location in seen_locations:
            continue
        seen_locations.add(location)
        sockets = sum(count(tags.get(k)) for k in ("socket:type2_combo", "socket:type2", "socket:chademo"))
        score = (3 if sockets else 0) + (1 if tags.get("name") else 0) + (1 if tags.get("opening_hours") else 0)
        # Milestone 2 plan: stations weighted toward the three largest cities.
        score += 3 if admin["4"] in ("İstanbul", "Ankara", "İzmir") else 0
        candidates.append((score, element["id"], element, tags, location, admin, operator_raw))
    candidates.sort(key=lambda item: (-item[0], item[1]))
    chosen = candidates[:TARGET_STATIONS]

    operators: list[str] = []
    stations: list[Station] = []
    points: list[Point] = []
    for station_id, (_score, osm_id, element, tags, location, admin, operator_raw) in enumerate(
            sorted(chosen, key=lambda item: (item[5]["4"], item[5]["6"], item[1])), start=1):
        operator = OPERATOR_NAMES.get(operator_raw.lower(), operator_raw)[:100]
        if operator not in operators:
            operators.append(operator)
        city, district = admin["4"][:50], admin["6"][:50]
        street = " ".join(filter(None, [tags.get("addr:street"), tags.get("addr:housenumber")]))
        neighbourhood = tags.get("addr:neighbourhood") or tags.get("addr:suburb")
        address = ", ".join(filter(None, [street, neighbourhood, district, city]))
        name = (tags.get("name") or f"{operator} {district}")[:100]
        open_time, close_time = parse_hours(tags.get("opening_hours"))
        station = Station(station_id, operators.index(operator) + 1, name, address, city, district,
                          location[0], location[1], open_time, close_time, osm_ref=f"{element['type']}/{osm_id}")
        stations.append(station)
        points.extend(make_points(station, tags, operator, len(points), rng))
    return stations, operators, points


def make_points(station: Station, tags: dict, operator: str, offset: int, rng: random.Random) -> list[Point]:
    """Create the charging points of one station from its OSM socket tags.

    Input: station, its OSM tags, normalized operator, current point count and random generator.
    Output: points. Without socket tags, capacity (or 2) points are split between DC CCS2 and AC Type2.
    """
    specs: list[tuple[str, float, str]] = []
    ccs = count(tags.get("socket:type2_combo"))
    ac = count(tags.get("socket:type2"))
    chademo = count(tags.get("socket:chademo"))
    if ccs or ac or chademo:
        ccs_kw = kw(tags.get("socket:type2_combo:output")) or (250.0 if operator == "Tesla" else 120.0)
        specs += [("CCS2", min(ccs_kw, 400.0), "osm")] * ccs
        specs += [("Type2", kw(tags.get("socket:type2:output")) or 22.0, "osm")] * ac
        specs += [("CHAdeMO", kw(tags.get("socket:chademo:output")) or 50.0, "osm")] * chademo
    else:
        capacity = count(tags.get("capacity")) or 2
        if operator == "Tesla":
            specs = [("CCS2", 250.0, "inferred")] * capacity
        else:
            dc = max(1, capacity // 2)
            specs = [("CCS2", 120.0, "inferred")] * dc + [("Type2", 22.0, "inferred")] * (capacity - dc)
    specs = specs[:MAX_POINTS_PER_STATION]
    shift = Decimal(str((sum(map(ord, operator)) % 5 - 2) * 0.25))
    labels = Counter()
    points = []
    for connector, power, source in specs:
        kind = "AC" if connector == "Type2" else ("HPC" if power >= 150 else "DC")
        prefix = "AC" if kind == "AC" else "DC"
        labels[prefix] += 1
        points.append(Point(offset + len(points) + 1, station.station_id, f"{prefix}{labels[prefix]}", connector,
                            money(power), TARIFF[kind] + shift, kind, source=source))
    return points


# ------------------------------------------------------------------ users, vehicles, payment methods

def build_users(fake: Faker, rng: random.Random, operator_count: int) -> list[dict]:
    """Generate admins, one operator account per company and drivers.

    Input: Faker (tr_TR), random generator, number of operator companies.
    Output: user dicts in user_id order.
    """
    users, emails = [], set()
    roles = ["admin"] * ADMINS + ["operator"] * operator_count
    roles += ["user"] * (TARGET_USERS - len(roles))
    for user_id, role in enumerate(roles, start=1):
        first, last = fake.first_name(), fake.last_name()
        base = f"{ascii_slug(first)}.{ascii_slug(last)}"
        email, n = f"{base}@abroad.test", 1
        while email in emails:
            n += 1
            email = f"{base}{n}@abroad.test"
        emails.add(email)
        created = datetime(2025, 3, 1) + timedelta(minutes=rng.randrange(0, 455 * 24 * 60))
        users.append({
            "user_id": user_id, "first_name": first[:50], "last_name": last[:50], "email": email,
            "phone": f"+905{rng.randrange(300000000, 599999999)}", "role": role,
            "balance": money(rng.uniform(0, 2000)) if role == "user" else Decimal("0.00"),
            "is_active": role != "user" or rng.random() > 0.05, "created_at": created,
        })
    return users


def spec_pool() -> list[tuple[dict, float]]:
    """Weighted vehicle variants: WA battery-electric frequency joined with EV Specs 2025.

    Input: none. Reads wa_ev_population.csv and ev_specs_2025.csv.
    Output: list of (spec row, weight); Togg gets TOGG_SHARE of the total weight.
    """
    wa = pd.read_csv(RAW / "wa_ev_population.csv", usecols=["Make", "Model", "Electric Vehicle Type", "Model Year"])
    wa = wa[wa["Electric Vehicle Type"].str.startswith("Battery") & (wa["Model Year"] >= 2018)]
    frequency = wa.groupby(["Make", "Model"]).size()
    specs = pd.read_csv(RAW / "ev_specs_2025.csv")
    specs = specs[specs["battery_capacity_kWh"].notna() & specs["fast_charge_port"].notna()]
    pool: list[tuple[dict, float]] = []
    for (make, model), n in frequency.items():
        if (make, model) == ("NISSAN", "LEAF"):
            variants = [s for s in SUPPLEMENT_SPECS if s["wa_key"] == ("NISSAN", "LEAF")]
        else:
            target = WA_TO_SPEC.get((make, model))
            if not target:
                continue
            brand, prefix = target
            rows = specs[(specs["brand"] == brand) & specs["model"].str.startswith(prefix)]
            variants = rows.to_dict("records")
        for variant in variants:
            pool.append((variant, n / len(variants)))
    total = sum(weight for _, weight in pool)
    togg = [s for s in SUPPLEMENT_SPECS if s["brand"] == "Togg"]
    togg_weight = total * TOGG_SHARE / (1 - TOGG_SHARE)
    pool += [(variant, togg_weight / len(togg)) for variant in togg]
    return pool


def build_vehicles(users: list[dict], stations: list[Station], rng: random.Random) -> list[Vehicle]:
    """Give drivers 0-3 vehicles drawn from the weighted spec pool.

    Input: users, stations (plate province codes follow the station provinces) and random generator.
    Output: vehicles.
    """
    pool = spec_pool()
    variants, weights = zip(*pool)
    city_codes = [PROVINCE_CODES.get(station.city, 34) for station in stations]
    vehicles, plates = [], set()
    for user in users:
        if user["role"] != "user":
            continue
        for _ in range(rng.choices([0, 1, 2, 3], [0.05, 0.55, 0.30, 0.10])[0]):
            spec = rng.choices(variants, weights)[0]
            plate = None
            while plate is None or plate in plates:
                # Turkish formats: 1 letter + 4 digits, 2 letters + 3-4 digits, 3 letters + 2-3 digits.
                n_letters = rng.choice([1, 2, 3])
                n_digits = {1: 4, 2: rng.choice([3, 4]), 3: rng.choice([2, 3])}[n_letters]
                letters = "".join(rng.choice(PLATE_LETTERS) for _ in range(n_letters))
                digits = rng.randrange(10 ** (n_digits - 1), 10 ** n_digits)
                plate = f"{rng.choice(city_codes):02d}{letters}{digits}"
            plates.add(plate)
            connector = "CHAdeMO" if spec["fast_charge_port"] == "CHAdeMO" else "CCS2"
            vehicles.append(Vehicle(len(vehicles) + 1, user["user_id"], plate, str(spec["brand"])[:50],
                                    str(spec["model"])[:50], money(spec["battery_capacity_kWh"]), connector,
                                    float(spec.get("fast_charging_power_kw_dc") or 50.0)))
    return vehicles


def build_methods(users: list[dict], rng: random.Random) -> list[dict]:
    """Generate 1-3 saved payment methods per driver with exactly one default.

    Input: users and random generator.
    Output: method dicts.
    """
    banks = ["İş Bankası", "Garanti BBVA", "Yapı Kredi", "Akbank", "Ziraat Bankası", "QNB", "Halkbank", "DenizBank"]
    methods = []
    for user in users:
        if user["role"] != "user":
            continue
        kinds = rng.sample(["credit_card", "debit_card", "wallet"], rng.choices([1, 2, 3], [0.45, 0.40, 0.15])[0])
        default_index = rng.randrange(len(kinds))
        for index, kind in enumerate(kinds):
            masked = "WALLET" if kind == "wallet" else f"**** **** **** {rng.randrange(0, 10000):04d}"
            label = "Cüzdan" if kind == "wallet" else rng.choice(banks)
            methods.append({"method_id": len(methods) + 1, "user_id": user["user_id"], "type": kind,
                            "label": label, "masked_ref": masked, "is_default": index == default_index})
    return methods


# ------------------------------------------------------------------ sessions

def session_profiles() -> tuple[list[tuple], list[tuple], list[tuple]]:
    """Load real session profiles.

    Input: none. Reads the Palo Alto and Dundee CSVs.
    Output: (ac, dc, hpc) lists of (weekday, minute_of_day, plug_minutes, charge_minutes, energy_kwh).
    """
    def minutes(value: str) -> float:
        h, m, s = (int(x) for x in str(value).split(":"))
        return h * 60 + m + s / 60

    pa = pd.read_csv(RAW / "paloalto_ev_sessions_2011_2020.csv", usecols=[
        "Start Date", "Total Duration (hh:mm:ss)", "Charging Time (hh:mm:ss)", "Energy (kWh)", "Port Type"])
    pa = pa[(pa["Port Type"] == "Level 2") & (pa["Energy (kWh)"] >= 1)]
    start = pd.to_datetime(pa["Start Date"], format="%m/%d/%Y %H:%M", errors="coerce")
    ac = [(s.weekday(), s.hour * 60 + s.minute, minutes(d), minutes(c), float(e))
          for s, d, c, e in zip(start, pa["Total Duration (hh:mm:ss)"], pa["Charging Time (hh:mm:ss)"], pa["Energy (kWh)"])
          if pd.notna(s)]
    du = pd.read_csv(RAW / "dundee_ev_sessions_2025.csv")
    du = du[du["Consum(kWh)"] >= 1]
    start = pd.to_datetime(du["Start"], format="%d/%m/%Y %H:%M", errors="coerce")
    rows = [(s.weekday(), s.hour * 60 + s.minute, minutes(d), minutes(d), float(e), kind)
            for s, d, e, kind in zip(start, du["Duration"], du["Consum(kWh)"], du["Connector Type"]) if pd.notna(s)]
    dc = [row[:5] for row in rows if row[5] == "rapid"]
    hpc = [row[:5] for row in rows if row[5] == "ultra_rapid"]
    return ac, dc, hpc


def build_bookings(stations, points, vehicles, users, methods, rng):
    """Place real session profiles onto points and vehicles without overlap.

    Input: generated tables and random generator.
    Output: (reservations, sessions, payments).
    """
    ac, dc, hpc = session_profiles()
    profile = {"AC": ac, "DC": dc, "HPC": hpc}
    station_by_id = {s.station_id: s for s in stations}
    user_by_id = {u["user_id"]: u for u in users}
    by_connector = defaultdict(list)
    for vehicle in vehicles:
        if user_by_id[vehicle.user_id]["is_active"]:
            for connector in ("CCS2", "Type2", "CHAdeMO"):
                if compatible(vehicle.connector_type, connector):
                    by_connector[connector].append(vehicle)
    default_method = {m["user_id"]: m for m in methods if m["is_default"]}
    big_cities = {"İstanbul", "Ankara", "İzmir"}
    weights = [(1.6 if p.kind != "AC" else 1.0) * (1.3 if station_by_id[p.station_id].city in big_cities else 1.0)
               for p in points]
    total_weight = sum(weights)
    days = (WINDOW_END - WINDOW_START).days + 1
    reservations, sessions, payments = [], [], []
    point_busy = defaultdict(list)

    for point, weight in zip(points, weights):
        station = station_by_id[point.station_id]
        retired = point.status != "operational" or station.status != "active"
        quota = round(TARGET_RESERVATIONS * weight / total_weight)
        candidates = by_connector.get(point.connector_type, [])
        if not candidates:
            continue
        attempts = 0
        placed = 0
        while placed < quota and attempts < quota * 6:
            attempts += 1
            weekday, minute, plug, charge, energy = rng.choice(profile[point.kind])
            day = WINDOW_START + timedelta(days=rng.randrange(days))
            day += timedelta(days=(weekday - day.weekday()) % 7)
            if day > WINDOW_END:
                day -= timedelta(days=7)
            start = datetime.combine(day, time(minute // 60, (minute % 60) // 15 * 15))
            length = min(240, max(30, math.ceil(plug / 15) * 15))
            end = start + timedelta(minutes=length)
            open_dt = datetime.combine(day, station.open_time)
            close_dt = datetime.combine(day, station.close_time)
            if start < open_dt or end > close_dt or end.date() != day:
                continue
            if retired and end >= NOW - timedelta(days=3):
                continue
            if overlaps(point_busy[point.point_id], start, end):
                continue
            vehicle = None
            for _ in range(12):
                option = rng.choice(candidates)
                if (not overlaps(option.busy, start, end)
                        and user_by_id[option.user_id]["created_at"] < start - timedelta(days=1)):
                    vehicle = option
                    break
            if vehicle is None:
                continue
            bisect.insort(point_busy[point.point_id], (start, end))
            bisect.insort(vehicle.busy, (start, end))
            created = max(start - timedelta(minutes=rng.randrange(60, 7 * 24 * 60)),
                          user_by_id[vehicle.user_id]["created_at"] + timedelta(hours=1))
            if start >= NOW:
                status = "confirmed"
            else:
                draw = rng.random()
                status = "cancelled" if draw < 0.09 else ("no_show" if draw < 0.13 else "completed")
            reservation = {"reservation_id": len(reservations) + 1, "user_id": vehicle.user_id,
                           "vehicle_id": vehicle.vehicle_id, "point_id": point.point_id,
                           "start_time": start, "end_time": end, "status": status, "created_at": created}
            reservations.append(reservation)
            placed += 1
            if status != "completed":
                continue
            s_start = start + timedelta(minutes=rng.randrange(0, 6))
            s_minutes = max(5, min(charge, (end - s_start).total_seconds() / 60))
            s_end = s_start + timedelta(minutes=round(s_minutes))
            if s_end > end:
                s_end = end
            onboard = 11.0 if point.kind == "AC" else min(float(point.power_kw), vehicle.dc_kw)
            cap = min(float(vehicle.battery_kwh) * 0.95, onboard * 0.9 * (s_end - s_start).total_seconds() / 3600)
            kwh = Decimal(str(round(max(0.05, min(energy, cap)), 3)))
            cost = money(kwh * point.price_per_kwh)
            session_status = "interrupted" if rng.random() < 0.03 else "completed"
            session = {"session_id": len(sessions) + 1, "reservation_id": reservation["reservation_id"],
                       "start_time": s_start, "end_time": s_end, "energy_kwh": kwh, "cost": cost,
                       "status": session_status, "user_id": vehicle.user_id, "station_id": point.station_id}
            sessions.append(session)

    sessions.sort(key=lambda s: s["end_time"])
    for index, session in enumerate(sessions, start=1):
        session["new_id"] = index
    remap = {s["session_id"]: s["new_id"] for s in sessions}
    for session in sessions:
        session["session_id"] = remap[session["session_id"]]
    user_methods = defaultdict(list)
    for method in methods:
        user_methods[method["user_id"]].append(method)
    for session in sessions:
        draw = rng.random()
        status = "failed" if draw < 0.01 else ("refunded" if draw < 0.03 else "completed")
        method = default_method[session["user_id"]] if rng.random() < 0.8 else rng.choice(user_methods[session["user_id"]])
        paid = session["end_time"] + timedelta(minutes=rng.randrange(1, 11))
        payments.append({"payment_id": session["session_id"], "session_id": session["session_id"],
                         "method_id": method["method_id"], "amount": session["cost"], "status": status,
                         "invoice_no": f"INV-{paid.year}-{session['session_id']:06d}",
                         "paid_at": None if status == "failed" else paid})
    return reservations, sessions, payments


def build_reviews(sessions, rng):
    """Generate at most one review per (user, station) with a completed session.

    Input: sessions and random generator.
    Output: review dicts.
    """
    first_visit = {}
    for session in sorted(sessions, key=lambda s: s["end_time"]):
        if session["status"] == "completed":
            first_visit.setdefault((session["user_id"], session["station_id"]), session["end_time"])
    pairs = sorted(first_visit)
    chosen = rng.sample(pairs, min(TARGET_REVIEWS, len(pairs)))
    ratings, rating_weights = zip(*RATING_WEIGHTS)
    reviews = []
    for user_id, station_id in sorted(chosen, key=lambda pair: first_visit[pair]):
        rating = rng.choices(ratings, rating_weights)[0]
        created = min(first_visit[(user_id, station_id)] + timedelta(minutes=rng.randrange(30, 3 * 24 * 60)), NOW)
        reviews.append({"review_id": len(reviews) + 1, "user_id": user_id, "station_id": station_id,
                        "rating": rating, "comment": rng.choice(REVIEW_TEXT[rating]), "created_at": created})
    return reviews


def choose_retired(stations, points, rng):
    """Pick the stations and points that are out of service today.

    Input: tables and random generator.
    Output: (station status updates, point status updates). The statuses are applied in
    11_status_updates.sql after the history is loaded, and build_bookings gives these
    chargers past bookings only, so no upcoming booking points at a closed charger.
    """
    station_updates, point_updates = [], []
    for station in stations:
        draw = rng.random()
        if draw < 0.05:
            station.status = "maintenance"
        elif draw < 0.08:
            station.status = "closed"
        if station.status != "active":
            station_updates.append(station)
    for point in points:
        draw = rng.random()
        if draw < 0.03:
            point.status = "maintenance"
        elif draw < 0.05:
            point.status = "out_of_service"
        if point.status != "operational":
            point_updates.append(point)
    return station_updates, point_updates


# ------------------------------------------------------------------ validation and output

def validate(stations, operators, points, users, vehicles, methods, reservations, sessions, payments, reviews):
    """Assert the rules the schema and triggers enforce.

    Input: all generated tables.
    Output: none. Raises AssertionError with the first broken rule.
    """
    station_by_id = {s.station_id: s for s in stations}
    point_by_id = {p.point_id: p for p in points}
    vehicle_by_id = {v.vehicle_id: v for v in vehicles}
    user_by_id = {u["user_id"]: u for u in users}
    assert len({(s.latitude, s.longitude) for s in stations}) == len(stations), "duplicate station location"
    assert all(s.open_time < s.close_time for s in stations)
    assert len({(p.station_id, p.point_no) for p in points}) == len(points)
    assert all(0 < p.power_kw <= 400 and p.price_per_kwh >= 0 for p in points)
    assert len({u["email"] for u in users}) == len(users)
    assert all(re.fullmatch(r"\+?[0-9]{10,15}", u["phone"]) for u in users)
    assert len({v.plate for v in vehicles}) == len(vehicles)
    assert all(0 < v.battery_kwh <= 250 and user_by_id[v.user_id]["role"] == "user" for v in vehicles)
    defaults = Counter(m["user_id"] for m in methods if m["is_default"])
    assert all(n == 1 for n in defaults.values())
    assert len({(m["user_id"], m["type"], m["masked_ref"]) for m in methods}) == len(methods)
    per_point, per_vehicle = defaultdict(list), defaultdict(list)
    for r in reservations:
        vehicle, point = vehicle_by_id[r["vehicle_id"]], point_by_id[r["point_id"]]
        station = station_by_id[point.station_id]
        assert vehicle.user_id == r["user_id"]
        assert compatible(vehicle.connector_type, point.connector_type)
        assert r["start_time"].date() == r["end_time"].date() and r["end_time"] > r["start_time"]
        assert station.open_time <= r["start_time"].time() and r["end_time"].time() <= station.close_time
        assert r["created_at"] < r["start_time"] and r["created_at"] > user_by_id[r["user_id"]]["created_at"]
        per_point[r["point_id"]].append((r["start_time"], r["end_time"]))
        per_vehicle[r["vehicle_id"]].append((r["start_time"], r["end_time"]))
    for intervals in list(per_point.values()) + list(per_vehicle.values()):
        intervals.sort()
        assert all(a[1] <= b[0] for a, b in zip(intervals, intervals[1:])), "overlap"
    res_by_id = {r["reservation_id"]: r for r in reservations}
    for s in sessions:
        r = res_by_id[s["reservation_id"]]
        assert r["status"] == "completed" and r["start_time"] <= s["start_time"] < s["end_time"] <= r["end_time"]
        assert s["energy_kwh"] <= vehicle_by_id[r["vehicle_id"]].battery_kwh
        assert s["cost"] == money(s["energy_kwh"] * point_by_id[r["point_id"]].price_per_kwh)
    session_by_id = {s["session_id"]: s for s in sessions}
    method_by_id = {m["method_id"]: m for m in methods}
    for p in payments:
        s = session_by_id[p["session_id"]]
        assert p["amount"] == s["cost"] and method_by_id[p["method_id"]]["user_id"] == s["user_id"]
        assert (p["status"] in ("pending", "failed")) == (p["paid_at"] is None)
    assert len({p["invoice_no"] for p in payments}) == len(payments)
    completed_pairs = {(s["user_id"], s["station_id"]) for s in sessions if s["status"] == "completed"}
    assert all((rv["user_id"], rv["station_id"]) in completed_pairs for rv in reviews)
    assert len({(rv["user_id"], rv["station_id"]) for rv in reviews}) == len(reviews)


def write_insert(name: str, table: str, columns: list[str], rows: list[list], header: str) -> None:
    """Write a seed file with multi-row INSERTs of 500 rows.

    Input: file name, table, column names, row values and a header comment.
    Output: none.
    """
    lines = [f"-- {header}", "-- Generated by scripts/build_large_dataset.py. Do not edit by hand.", ""]
    for start in range(0, len(rows), 500):
        chunk = rows[start:start + 500]
        values = ",\n".join("  (" + ", ".join(sql(v) for v in row) + ")" for row in chunk)
        lines.append(f"INSERT INTO {table} ({', '.join(columns)})\nVALUES\n{values};\n")
    (OUT / name).write_text("\n".join(lines), encoding="utf-8")


def write_outputs(stations, operators, points, users, vehicles, methods, reservations, sessions, payments, reviews,
                  station_updates, point_updates, rng) -> None:
    """Write sql/seed_large/*.sql and data/processed/*.csv.

    Input: all tables, status updates and random generator (for operator tax numbers).
    Output: none.
    """
    OUT.mkdir(parents=True, exist_ok=True)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    operator_users = [u for u in users if u["role"] == "operator"]
    taxes = rng.sample(range(1_000_000_000, 9_999_999_999), len(operators))
    operator_rows = [[i + 1, operator_users[i]["user_id"], name, str(taxes[i]), f"+90850{rng.randrange(1000000, 9999999)}"]
                     for i, name in enumerate(operators)]
    write_insert("01_user.sql", "`User`",
                 ["user_id", "first_name", "last_name", "email", "password_hash", "phone", "role", "balance", "is_active", "created_at"],
                 [[u["user_id"], u["first_name"], u["last_name"], u["email"], PASSWORD_HASH, u["phone"], u["role"],
                   u["balance"], u["is_active"], u["created_at"]] for u in users],
                 "Accounts: Faker tr_TR names. Password for every account: Test1234!")
    write_insert("02_station_operator.sql", "StationOperator",
                 ["operator_id", "user_id", "company_name", "tax_no", "contact_phone"], operator_rows,
                 "Operators: company names from OpenStreetMap operator tags; tax number and phone generated.")
    write_insert("03_charging_station.sql", "ChargingStation",
                 ["station_id", "operator_id", "name", "address", "city", "district", "latitude", "longitude",
                  "open_time", "close_time", "status"],
                 [[s.station_id, s.operator_id, s.name, s.address, s.city, s.district, s.latitude, s.longitude,
                   s.open_time, s.close_time, "active"] for s in stations],
                 "Stations: © OpenStreetMap contributors (ODbL 1.0). Province/district from OSM boundaries.")
    write_insert("04_charging_point.sql", "ChargingPoint",
                 ["point_id", "station_id", "point_no", "connector_type", "power_kw", "price_per_kwh", "status"],
                 [[p.point_id, p.station_id, p.point_no, p.connector_type, p.power_kw, p.price_per_kwh, "operational"]
                  for p in points],
                 "Points: OSM socket tags; tariff by charger class (AC/DC/HPC) is an assumption.")
    write_insert("05_vehicle.sql", "Vehicle",
                 ["vehicle_id", "user_id", "plate", "make", "model", "battery_kwh", "connector_type"],
                 [[v.vehicle_id, v.user_id, v.plate, v.make, v.model, v.battery_kwh, v.connector_type] for v in vehicles],
                 "Vehicles: WA DOL EV population (model frequency) + EV Specs 2025 (CC BY 4.0) + manufacturer specs.")
    write_insert("06_payment_method.sql", "PaymentMethod",
                 ["method_id", "user_id", "type", "label", "masked_ref", "is_default"],
                 [[m["method_id"], m["user_id"], m["type"], m["label"], m["masked_ref"], m["is_default"]] for m in methods],
                 "Payment methods: generated; masked references only.")
    write_insert("07_reservation.sql", "Reservation",
                 ["reservation_id", "user_id", "vehicle_id", "point_id", "start_time", "end_time", "status", "created_at"],
                 [[r["reservation_id"], r["user_id"], r["vehicle_id"], r["point_id"], r["start_time"], r["end_time"],
                   r["status"], r["created_at"]] for r in reservations],
                 "Reservations: real session timing from Palo Alto (AC) and Dundee (DC) moved onto 2026.")
    write_insert("08_charging_session.sql", "ChargingSession",
                 ["session_id", "reservation_id", "start_time", "end_time", "energy_kwh", "cost", "status"],
                 [[s["session_id"], s["reservation_id"], s["start_time"], s["end_time"], s["energy_kwh"], s["cost"],
                   s["status"]] for s in sorted(sessions, key=lambda s: s["session_id"])],
                 "Sessions: real energy and charging time, capped by battery and charger power.")
    write_insert("09_payment.sql", "Payment",
                 ["payment_id", "session_id", "method_id", "amount", "status", "invoice_no", "paid_at"],
                 [[p["payment_id"], p["session_id"], p["method_id"], p["amount"], p["status"], p["invoice_no"], p["paid_at"]]
                  for p in payments],
                 "Payments: amount = session cost; simulated statuses.")
    write_insert("10_review.sql", "Review",
                 ["review_id", "user_id", "station_id", "rating", "comment", "created_at"],
                 [[r["review_id"], r["user_id"], r["station_id"], r["rating"], r["comment"], r["created_at"]] for r in reviews],
                 "Reviews: generated Turkish comments; only after a completed session at that station.")
    updates = ["-- Status changes after the history is loaded (status-only updates skip the reservation rules).",
               "-- Generated by scripts/build_large_dataset.py. Do not edit by hand.", ""]
    for status in ("maintenance", "closed"):
        ids = [str(s.station_id) for s in station_updates if s.status == status]
        if ids:
            updates.append(f"UPDATE ChargingStation SET status = '{status}' WHERE station_id IN ({', '.join(ids)});")
    for status in ("maintenance", "out_of_service"):
        ids = [str(p.point_id) for p in point_updates if p.status == status]
        if ids:
            updates.append(f"UPDATE ChargingPoint SET status = '{status}' WHERE point_id IN ({', '.join(ids)});")
    (OUT / "11_status_updates.sql").write_text("\n".join(updates) + "\n", encoding="utf-8")

    with open(PROCESSED / "stations.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["station_id", "osm_ref", "operator", "name", "city", "district", "latitude", "longitude",
                         "open_time", "close_time", "status"])
        for s in stations:
            writer.writerow([s.station_id, s.osm_ref, operators[s.operator_id - 1], s.name, s.city, s.district,
                             s.latitude, s.longitude, s.open_time, s.close_time, s.status])
    with open(PROCESSED / "points.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["point_id", "station_id", "point_no", "connector_type", "power_kw", "price_per_kwh", "kind",
                         "status", "source"])
        for p in points:
            writer.writerow([p.point_id, p.station_id, p.point_no, p.connector_type, p.power_kw, p.price_per_kwh,
                             p.kind, p.status, p.source])


def main() -> None:
    """Build, validate and write the large dataset.

    Input: none.
    Output: none. Prints row counts.
    """
    rng = random.Random(SEED)
    Faker.seed(SEED)
    fake = Faker("tr_TR")
    stations, operators, points = load_stations(rng)
    users = build_users(fake, rng, len(operators))
    vehicles = build_vehicles(users, stations, rng)
    methods = build_methods(users, rng)
    station_updates, point_updates = choose_retired(stations, points, rng)
    reservations, sessions, payments = build_bookings(stations, points, vehicles, users, methods, rng)
    reviews = build_reviews(sessions, rng)
    validate(stations, operators, points, users, vehicles, methods, reservations, sessions, payments, reviews)
    write_outputs(stations, operators, points, users, vehicles, methods, reservations, sessions, payments, reviews,
                  station_updates, point_updates, rng)
    counts = {
        "User": len(users), "StationOperator": len(operators), "ChargingStation": len(stations),
        "ChargingPoint": len(points), "Vehicle": len(vehicles), "PaymentMethod": len(methods),
        "Reservation": len(reservations), "ChargingSession": len(sessions), "Payment": len(payments),
        "Review": len(reviews),
    }
    for table, n in counts.items():
        print(f"{table:16} {n:7,}")
    print(f"{'Total':16} {sum(counts.values()):7,}")
    print("reservation status:", Counter(r["status"] for r in reservations))
    print("points by kind:", Counter(p.kind for p in points), "source:", Counter(p.source for p in points))
    print("vehicles by connector:", Counter(v.connector_type for v in vehicles))
    print("top cities:", Counter(s.city for s in stations).most_common(8))
    print("out of service:", Counter(s.status for s in station_updates), Counter(p.status for p in point_updates))


if __name__ == "__main__":
    sys.exit(main())
