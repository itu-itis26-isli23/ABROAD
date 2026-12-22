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
│   ├── reservations.py     # /reservations booking & cancel (sp_create_reservation), /admin/reservations delete
│   ├── charging_sessions.py# /reservations/<id>/start and /sessions/<id>/finish
│   ├── payments.py         # /payment-methods, /wallet/top-up, /payments, /invoices
│   ├── payment_reports.py  # /reports/monthly-revenue (Q-05) & /reports/payment-share (Q-06)
│   ├── operator_stations.py# /operator/stations CRUD (stations & points in single txn)
│   ├── operator.py         # /operator/profile & /operator/dashboard (Q-08)
│   ├── reviews.py          # /reviews & /stations/<id>/reviews
│   └── reports.py          # /reports/peak-hours (Q-03), cancel-rate (Q-04), top-stations (Q-07)
├── templates/              # 33 dark-mode Jinja2 HTML templates (shared shell in base.html)
├── sql/
│   ├── schema/             # 00_drop.sql + 10 CREATE TABLE files (01_user.sql .. 10_review.sql)
│   ├── procedures/         # 3 stored procedures (overlap lock, ref checks, payment owner)
│   ├── triggers/           # 9 BEFORE INSERT/UPDATE business-rule triggers
│   ├── events/             # ev_reservation_no_show: marks missed bookings every 15 minutes
│   ├── queries/            # Analytical queries (Q-01..Q-10) and Flask parameterized SQL files
│   ├── crud/               # 5 standalone raw-SQL CRUD demos (each ends with ROLLBACK)
│   └── seed_large/         # 111,710-row public-data seed
├── data/
│   ├── raw/                # Downloaded public datasets (OpenStreetMap, EV specs, Palo Alto, etc.)
│   └── processed/          # Cleaned Turkish station & point CSVs (stations.csv, points.csv)
├── scripts/
│   ├── init_db.py          # Rebuilds database schema, procedures, triggers, loads sql/seed_large/, then creates the event
│   ├── sql_exec.py         # .env reader and SQL statement splitter
│   ├── download_datasets.py# Downloads public datasets into data/raw/
│   ├── build_large_dataset.py # Cleans, validates, and builds sql/seed_large/ (111,710 rows)
│   └── test_sql_split.py   # Offline SQL splitter & all-7-directory parse check
├── tests/                  # 79 automated tests across 11 modules (unit, route, cross-actor concurrency, security, DB invariants, NFR SLAs)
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

### Step 3: Load the Database
Loads the full dataset (**111,710 rows** across all 10 tables, ~10 seconds):

```powershell
python scripts/init_db.py
```

### Step 4: Start the Flask App
```powershell
python run.py
```

Open your browser to: **http://127.0.0.1:5000**

### Step 5: Running Tests & Stopping MySQL
```powershell
python scripts/test_sql_split.py          # offline SQL & all 7 SQL directories check
python -m unittest discover -s tests -v   # 78 tests (1 optional isolated-DB test skipped unless MYSQL_TEST_DATABASE is set)
```

Test modules included in `tests/`:
- `test_accounts.py` (17): auth, bcrypt, profile, vehicles CRUD, admin panel, Q-09/Q-10 (date-independent via `tests/booking.py`)
- `test_station_pages.py` (17): FULLTEXT search, Q-01/Q-02, operator station & point CRUD, atomic rollback
- `test_access_rules.py` (8): RBAC, driver isolation, operator report scoping, admin-only refunds
- `test_reservation_admin.py` (6): `ev_reservation_no_show` 15-min event, `/admin/reservations` list & delete
- `test_operator_review_features.py` (3): operator dashboard scoping, review ownership, optional live-MySQL integration test
- `test_compliance_and_crud.py` (5): AST zero-ORM/SQLite check, parameterized SQL check, `.env` hygiene, 16 blueprints / 33 templates parse, live `sql/crud/*.sql` rollback verification
- `test_db_invariants.py` (4): 10 InnoDB tables (`111,710` rows), 13 FKs, 9 triggers, 3 procedures, 1 event, 11 cross-table consistency invariants, rolled-back trigger probes
- `test_payments.py` (5): payment method CRUD, single-default promotion, `1451` restrict, wallet top-up boundaries, fail/retry/invoice/refund & card refund workflows
- `test_reservations_sessions.py` (4): booking/cancel/start-window/finish cost (`ROUND_HALF_UP`), plus 8-thread point & 6-thread vehicle `FOR UPDATE` concurrency race tests (`NFR-03`)
- `test_analytics_and_performance.py` (3): `Q-01`..`Q-10` accuracy & exact `Q-05 == Q-06` reconciliation, operator tenant isolation, `<500 ms` median latency SLAs (`NFR-02`/`NFR-05`)
- `test_niche_races_and_security.py` (7): adjacent slots & cancel-vs-rebook hand-off, station hours shrink vs booking, point/station delete vs booking & last-point double-delete, vehicle connector edit vs booking, wallet double-spend/double-pay/invoice-seq/double-refund/default-toggle races, session double-start/finish, mid-flight deactivation/role change, open-redirect/headers/cookie flags, SQLi/XSS/Turkish Unicode & URL fuzzing

The operator/review suite also includes real-MySQL integration coverage. It is
skipped unless `MYSQL_TEST_DATABASE` names a separate database containing
`test` in its name and different from `MYSQL_DATABASE`. To prepare it, point
`MYSQL_DATABASE` in `.env` at a dedicated database such as `abroad_test` and
run `python scripts/init_db.py`; that script rebuilds the project tables in
the selected database. Restore the normal `MYSQL_DATABASE` value afterward,
then run:

```sh
MYSQL_TEST_DATABASE=abroad_test python -m unittest \
  tests.test_operator_review_features.RealMySQLOperatorReviewIntegrationTests -v
```

The integration tests connect only to `MYSQL_TEST_DATABASE`, never initialize
or truncate it, and remove only the fixture rows they create. Do not point it
at a database containing application data.

To shut down standalone MySQL cleanly:

```powershell
mysqladmin --protocol=TCP -h 127.0.0.1 -P 3306 -u root -p shutdown
```

---

## 3. What the App Shows & How to Use It

### Ready-to-Use Login Accounts
All seeded accounts share the password **`Test1234!`**:

| Role | Email |
|---|---|
| **Driver** | `egenur.bilgin@abroad.test` |
| **Operator** | `ozokcu.akar@abroad.test` |
| **Admin** | `isin.duran@abroad.test` |

### Main Pages & Flows
Every page that reads or changes a user's own rows takes the account from the login session, never from a form field or the URL. Visitors are sent to `/login`; a signed-in account with the wrong role gets HTTP 403. The menu only shows the pages of the signed-in role, and long lists are paginated.

- **Browse & Search Stations (`/`, `/stations`, `/stations/search`, `/points/available`):**
  Filter active charging stations by city, district, or keyword (FULLTEXT prefix search on name and address; the list shows operational/total points and socket types), or run `Q-01` to find connector-compatible free charging points for a chosen date and time window (`CCS2` matches `CCS2` and `Type2`; `CCS1` matches `CCS1` and `Type1`).
- **Account & Vehicles (`/register`, `/login`, `/profile`, `/vehicles`):**
  Drivers sign up (bcrypt password hashing), update contact info/passwords, and manage EVs (plate normalization, battery capacity checks, connector lock when an active upcoming booking exists, plus per-vehicle charging totals via `Q-09`).
- **Reservations & Charging Sessions (`/reservations`, `/sessions/<id>/finish`):**
  Drivers only. Book slots backed by stored procedure `sp_create_reservation` (locks point + vehicle rows to prevent double-booking, verifies connector compatibility and opening hours via triggers), start a charging session, cancel upcoming bookings, or finish an active session with metered kWh. Points are listed per city; a `Q-01` result row links straight to the booking form. The MySQL event `ev_reservation_no_show` runs every 15 minutes and marks confirmed bookings whose slot ended without a session as `no_show` (needs `event_scheduler = ON`, the MySQL 8 default). Seed bookings run until 25 Dec 2026, so the `no_show` and `Q-04` numbers grow until then.
- **Payments & Simulated Wallet (`/payment-methods`, `/wallet/top-up`, `/payments`, `/payments/<id>/invoice`):**
  Drivers save masked card references (`**** **** **** 1234`) or wallet methods (enforcing one default per user), top up virtual balance, pay or retry failed invoices, and print their own invoices. Refunds are admin-only: an admin looks up a driver by id or e-mail on `/payments` and refunds a completed payment (wallet payments go back to the driver's balance).
- **Reviews (`/reviews`, `/stations/<id>/reviews`):**
  Drivers (not operators or admins) can write, edit, or delete 1–5 star reviews **only** for stations where they have at least one completed charging session (enforced by database triggers).
- **Operator Tools (`/operator/profile`, `/operator/stations`, `/operator/dashboard`):**
  Operators manage company details, add stations together with their initial charging points in one atomic transaction, edit a station's name, address and opening hours in one form (nothing is saved while an upcoming booking would fall outside the new hours), change station status, add points, edit point prices/statuses, delete points (never the station's last point, never a point with booking history) and delete stations without booking history (others are set to `closed`), and view company-scoped metrics via `Q-08`.
- **Admin Tools (`/admin/users`, `/admin/reservations`, `/reports/dormant-users`):**
  Admins filter/paginate accounts, create users, toggle active status (`is_active`), change roles (blocked by `trg_user_role_lock` if an operator profile exists), delete history-free accounts, filter all bookings and delete one that has no charging session (`fk_session_reservation` is `ON DELETE RESTRICT`), and run `Q-10` to find inactive drivers.
- **Analytical Reports (`/reports/...`):**
  All report pages share one report menu and show the SQL they run. `Q-07` is public; `Q-02`, `Q-03`, `Q-05` and `Q-06` are for operators and admins (an operator only sees the own company in `Q-02`, `Q-03` and `Q-05`); `Q-04` and `Q-10` are admin-only.
  - `Q-01` (`/points/available`): Available compatible charging points for a time slot
  - `Q-02` (`/reports/utilization`): Station utilization percentage over the last 30 days
  - `Q-03` (`/reports/peak-hours`): Top 3 busiest booking hours per station (`RANK()` CTE)
  - `Q-04` (`/reports/cancel-rate`): Drivers with `>= 5` bookings and `> 30%` cancel/no-show rate
  - `Q-05` (`/reports/monthly-revenue`): Monthly completed operator revenue
  - `Q-06` (`/reports/payment-share`): Completed transaction share by payment method (`OVER ()`)
  - `Q-07` (`/reports/top-stations`): Top 5 rated stations per city (`>= 5` reviews, `ROW_NUMBER()`)
  - `Q-08` (`/operator/dashboard`): Operator station session count, kWh, and average rating
  - `Q-09` (`/vehicles`): Per-vehicle kWh, spending, and average session duration
  - `Q-10` (`/reports/dormant-users`): Active drivers dormant for 90+ days with lifetime vehicle/booking/kWh/spend metrics and `DENSE_RANK()` segment ranking (3 CTEs, 5 tables)

---

## 4. Where the Dataset Lives & Where It Comes From

The dataset is stored right inside the project:
- **`data/raw/`**: Original downloaded public files (`osm_tr_charging_stations.json`, `osm_tr_station_admin_areas.json`, `ev_specs_2025.csv`, `wa_ev_population.csv`, `paloalto_ev_sessions_2011_2020.csv`, `dundee_ev_sessions_2025.csv`)
- **`data/processed/`**: Filtered and normalized `stations.csv` and `points.csv`
- **`sql/seed_large/`**: Generated SQL files (`01_user.sql` .. `11_status_updates.sql`) totaling **111,710 rows**

To re-download or rebuild the large dataset from scratch:

```powershell
python scripts/download_datasets.py      # fetches public datasets into data/raw/
python scripts/build_large_dataset.py    # cleans, validates rules, writes sql/seed_large/
python scripts/init_db.py                # loads all 111,710 rows through triggers
```

### Large Dataset Breakdown (111,710 Rows) & Sources

| Table | Rows | Source & Method |
|---|---:|---|
| `User` | 1,000 | Faker `tr_TR` (963 drivers, 32 operators, 5 admins; password `Test1234!`) |
| `StationOperator` | 32 | Real Turkish operators extracted from OpenStreetMap `operator` tags (ZES, Eşarj, Sharz.net, Tesla, Trugo, etc.) |
| `ChargingStation` | 300 | OpenStreetMap Turkey `amenity=charging_station` (ODbL 1.0) + OSM city/district boundaries |
| `ChargingPoint` | 662 | OpenStreetMap `socket:type2_combo` / `type2` / `chademo` & `:output` power tags |
| `Vehicle` | 1,351 | Washington State DOL EV Population + EV Specs 2025 (`ev-database.org`, CC BY 4.0) + Togg T10X (15%) & Nissan Leaf |
| `PaymentMethod` | 1,614 | Faker masked card references (`**** **** **** NNNN`) & `WALLET` (1 default per user) |
| `Reservation` | 39,999 | Real EV session day/hour/duration distributions from Palo Alto EV Sessions (AC) & Dundee City Council 2025 (DC/HPC), shifted to 2026 with zero point/vehicle overlaps |
| `ChargingSession` | 32,126 | Derived from completed reservations; kWh capped by vehicle battery and charger power × duration |
| `Payment` | 32,126 | Derived 1:1 from finished sessions (`amount = cost`, sequential `INV-2026-NNNNNN`) |
| `Review` | 2,500 | Faker `tr_TR` reviews generated strictly for users with a completed session at that station |

Every row in the dataset passes all schema `CHECK` constraints, foreign keys (`CASCADE` on ownership links, `RESTRICT` on operational history), 3 stored procedures, and 9 triggers.
