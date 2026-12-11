# ABROAD — EV Charging Station Reservation System

ABROAD is a MySQL + Flask web application for finding electric vehicle (EV) charging stations, booking compatible charging points without overlaps, tracking charging sessions, managing simulated wallets and payments, and rating stations.

- **Database:** MySQL 8.0.16+ (tested on MySQL 9.7 LTS), InnoDB, `utf8mb4` / `utf8mb4_turkish_ci`
- **Backend:** Python 3.10+, Flask 3.1, `mysql-connector-python`, `bcrypt`
- **SQL Policy:** 100% raw parameterized SQL (`%s`) — **no ORM, no SQLite**
- **UI:** Dark-mode Jinja2 HTML5/CSS templates

---

## 1. Project Structure

```text
ABROAD/
├── run.py                  # Starts the Flask server on http://127.0.0.1:5000
├── requirements.txt        # Flask, mysql-connector-python, bcrypt
├── .env.example            # Template for local MySQL & Flask credentials (.env stays untracked)
├── app/                    # Flask application factory, MySQL connection helper, 16 blueprints
│   ├── __init__.py         # create_app(): loads .env and registers all 16 blueprints
│   ├── db.py               # get_connection(): opens per-request MySQL connection (utf8mb4 +03:00)
│   ├── auth.py             # /register, /login, /logout, session reload, role decorators
│   ├── profile.py          # /profile, /profile/password
│   ├── vehicles.py         # /vehicles CRUD + Q-09 charging summary
│   ├── admin.py            # /admin/users + Q-10 dormant drivers
│   ├── stations.py         # / and /stations active station list
│   ├── station_search.py   # /stations/search
│   ├── available_points.py # /points/available (Q-01)
│   ├── utilization.py      # /reports/utilization (Q-02)
│   ├── reservations.py     # /reservations booking & cancel (sp_create_reservation)
│   ├── charging_sessions.py# /reservations/<id>/start and /sessions/<id>/finish
│   ├── payments.py         # /payment-methods, /wallet/top-up, /payments, /invoices
│   ├── payment_reports.py  # /reports/monthly-revenue (Q-05) & /reports/payment-share (Q-06)
│   ├── operator_stations.py# /operator/stations CRUD (stations & points in single txn)
│   ├── eymen.py            # /operator/profile & /operator/dashboard (Q-08)
│   ├── reviews.py          # /reviews & /stations/<id>/reviews
│   └── reports.py          # /reports/peak-hours (Q-03), cancel-rate (Q-04), top-stations (Q-07)
├── templates/              # 29 dark-mode Jinja2 HTML templates (shared shell in base.html)
├── sql/
│   ├── schema/             # 00_drop.sql + 10 CREATE TABLE files (01_user.sql .. 10_review.sql)
│   ├── procedures/         # 3 stored procedures (overlap lock, ref checks, payment owner)
│   ├── triggers/           # 8 BEFORE INSERT/UPDATE business-rule triggers
│   ├── queries/            # Analytical queries (Q-01..Q-10) and Flask parameterized SQL files
│   ├── crud/               # 5 standalone raw-SQL CRUD demos (each ends with ROLLBACK)
│   ├── seed/               # 152-row compact demo seed (default for unit tests)
│   └── seed_large/         # 111,710-row public-data seed (--seed large)
├── data/
│   ├── raw/                # Downloaded public datasets (OpenStreetMap, EV specs, Palo Alto, etc.)
│   └── processed/          # Cleaned Turkish station & point CSVs (stations.csv, points.csv)
├── scripts/
│   ├── init_db.py          # Rebuilds database schema, procedures, triggers, and loads chosen seed
│   ├── sql_exec.py         # .env reader and SQL statement splitter
│   ├── seed_model.py       # Generates and validates the 152-row demo seed
│   ├── download_datasets.py# Downloads public datasets into data/raw/
│   ├── build_large_dataset.py # Cleans, validates, and builds sql/seed_large/ (111,710 rows)
│   └── test_sql_split.py   # Offline SQL splitter test
├── tests/                  # 19 automated integration & validation unit tests
└── docs/er/                # Chen ER diagram (PNG, SVG, draw_er.py)
```

---

## 2. How to Start & Run

### Step 1: Install dependencies & configure `.env`
From the project root:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Edit `.env` with your local MySQL credentials:

```env
MYSQL_HOST=localhost
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=your_mysql_password
MYSQL_DATABASE=abroad
FLASK_SECRET_KEY=any_random_secret_string
```

### Step 2: Start MySQL
Keep a terminal running MySQL (if installed via Scoop / standalone binary rather than a Windows service):

```powershell
mysqld --console --port=3306
```

Wait until you see `ready for connections` on `port: 3306`.

### Step 3: Load the Database (`--seed large` vs default small seed)
- **Full dataset (111,710 rows across all 10 tables, ~10 seconds):**
  ```powershell
  python scripts/init_db.py --seed large
  ```
- **Compact demo seed (152 rows, deterministic IDs for quick demos):**
  ```powershell
  python scripts/init_db.py
  ```

> **Important:** Running the unit tests automatically resets the database to the compact 152-row demo seed. If you run tests and then want the 111,710-row dataset back in the browser, run `python scripts/init_db.py --seed large` again.

### Step 4: Start the Flask App
```powershell
python run.py
```

Open your browser to: **http://127.0.0.1:5000**

### Step 5: Running Tests & Stopping MySQL
```powershell
python scripts/test_sql_split.py          # offline SQL & seed check
python -m unittest discover -s tests -v   # 19 Flask & DB tests (uses small seed)
```

To shut down standalone MySQL cleanly:

```powershell
mysqladmin --protocol=TCP -h 127.0.0.1 -P 3306 -u root -p shutdown
```

---

## 3. What the App Shows & How to Use It

### Ready-to-Use Login Accounts
All seeded accounts (in both the small seed and the large dataset) share the password **`Test1234!`**:

| Role | Large Dataset (`--seed large`) | Compact Demo Seed (`--seed small`) |
|---|---|---|
| **Driver** | `egenur.bilgin@abroad.test` | `elif.yilmaz@abroad.test` |
| **Operator** | `ozokcu.akar@abroad.test` | `deniz.acar@zorlu.test` |
| **Admin** | `isin.duran@abroad.test` | `ayse.admin@abroad.test` |

### Main Pages & Flows
- **Browse & Search Stations (`/`, `/stations`, `/stations/search`, `/points/available`):**
  Filter active charging stations by city, district, or keyword, or run `Q-01` to find connector-compatible free charging points for a chosen date and time window (`CCS2` matches `CCS2` and `Type2`; `CCS1` matches `CCS1` and `Type1`).
- **Account & Vehicles (`/register`, `/login`, `/profile`, `/vehicles`):**
  Drivers sign up (bcrypt password hashing), update contact info/passwords, and manage EVs (plate normalization, battery capacity checks, connector lock when an active upcoming booking exists, plus per-vehicle charging totals via `Q-09`).
- **Reservations & Charging Sessions (`/reservations`, `/sessions/<id>/finish`):**
  Book slots backed by stored procedure `sp_create_reservation` (locks point + vehicle rows to prevent double-booking, verifies connector compatibility and opening hours via triggers), start a charging session, cancel upcoming bookings, or finish an active session with metered kWh.
- **Payments & Simulated Wallet (`/payment-methods`, `/wallet/top-up`, `/payments`, `/payments/<id>/invoice`):**
  Save masked card references (`**** **** **** 1234`) or wallet methods (enforcing one default per user), top up virtual balance, pay or retry failed invoices, refund completed payments, and print invoices.
- **Reviews (`/reviews`, `/stations/<id>/reviews`):**
  Drivers can write, edit, or delete 1–5 star reviews **only** for stations where they have at least one completed charging session (enforced by database triggers).
- **Operator Tools (`/operator/profile`, `/operator/stations`, `/operator/dashboard`):**
  Operators manage company details, add stations together with their initial charging points in one atomic transaction, edit point prices/statuses (guarded against deleting a station's last point or points with history), and view company-scoped metrics via `Q-08`.
- **Admin Tools (`/admin/users`, `/reports/dormant-users`):**
  Admins filter/paginate accounts, create users, toggle active status (`is_active`), change roles (blocked by `trg_user_role_lock` if an operator profile exists), delete history-free accounts, and run `Q-10` to find inactive drivers.
- **Analytical Reports (`/reports/...`):**
  - `Q-01` (`/points/available`): Available compatible charging points for a time slot
  - `Q-02` (`/reports/utilization`): Station utilization percentage over the last 30 days
  - `Q-03` (`/reports/peak-hours`): Top 3 busiest booking hours per station (`RANK()` CTE)
  - `Q-04` (`/reports/cancel-rate`): Drivers with `>= 5` bookings and `> 30%` cancel/no-show rate
  - `Q-05` (`/reports/monthly-revenue`): Monthly completed operator revenue
  - `Q-06` (`/reports/payment-share`): Completed transaction share by payment method (`OVER ()`)
  - `Q-07` (`/reports/top-stations`): Top 5 rated stations per city (`>= 5` reviews, `ROW_NUMBER()`)
  - `Q-08` (`/operator/dashboard`): Operator station session count, kWh, and average rating
  - `Q-09` (`/vehicles`): Per-vehicle kWh, spending, and average session duration
  - `Q-10` (`/reports/dormant-users`): Active drivers with zero bookings in the last 90 days

---

## 4. Where the Dataset Lives & Where It Comes From

The dataset is stored right inside the project:
- **`data/raw/`**: Original downloaded public files (`osm_tr_charging_stations.json`, `osm_tr_station_admin_areas.json`, `ev_specs_2025.csv`, `wa_ev_population.csv`, `paloalto_ev_sessions_2011_2020.csv`, `dundee_ev_sessions_2025.csv`)
- **`data/processed/`**: Filtered and normalized `stations.csv` and `points.csv`
- **`sql/seed_large/`**: Generated SQL files (`01_user.sql` .. `11_status_updates.sql`) totaling **111,710 rows**
- **`sql/seed/`**: Generated 152-row demo SQL files (`01_user.sql` .. `10_review.sql`)

To re-download or rebuild the large dataset from scratch:

```powershell
python scripts/download_datasets.py      # fetches public datasets into data/raw/
python scripts/build_large_dataset.py    # cleans, validates rules, writes sql/seed_large/
python scripts/init_db.py --seed large   # loads all 111,710 rows through triggers
```

### Large Dataset Breakdown (111,710 Rows) & Sources

| Table | Rows (Large) | Rows (Demo) | Source & Method |
|---|---:|---:|---|
| `User` | 1,000 | 15 | Faker `tr_TR` (963 drivers, 32 operators, 5 admins; password `Test1234!`) |
| `StationOperator` | 32 | 3 | Real Turkish operators extracted from OpenStreetMap `operator` tags (ZES, Eşarj, Sharz.net, Tesla, Trugo, etc.) |
| `ChargingStation` | 300 | 6 | OpenStreetMap Turkey `amenity=charging_station` (ODbL 1.0) + OSM city/district boundaries |
| `ChargingPoint` | 662 | 16 | OpenStreetMap `socket:type2_combo` / `type2` / `chademo` & `:output` power tags |
| `Vehicle` | 1,351 | 12 | Washington State DOL EV Population + EV Specs 2025 (`ev-database.org`, CC BY 4.0) + Togg T10X (15%) & Nissan Leaf |
| `PaymentMethod` | 1,614 | 12 | Faker masked card references (`**** **** **** NNNN`) & `WALLET` (1 default per user) |
| `Reservation` | 39,999 | 28 | Real EV session day/hour/duration distributions from Palo Alto EV Sessions (AC) & Dundee City Council 2025 (DC/HPC), shifted to 2026 with zero point/vehicle overlaps |
| `ChargingSession` | 32,126 | 22 | Derived from completed reservations; kWh capped by vehicle battery and charger power × duration |
| `Payment` | 32,126 | 22 | Derived 1:1 from finished sessions (`amount = cost`, sequential `INV-2026-NNNNNN`) |
| `Review` | 2,500 | 16 | Faker `tr_TR` reviews generated strictly for users with a completed session at that station |

Every row in both seeds passes all schema `CHECK` constraints, foreign keys (`CASCADE` on ownership links, `RESTRICT` on operational history), 3 stored procedures, and 8 triggers.
