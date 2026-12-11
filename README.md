# ABROAD

BBF302E veritabanı projesi. ABROAD, elektrikli araç sürücülerinin şarj istasyonu arayıp rezervasyon açtığı bir sistemin veritabanıdır. Ödeme ve cüzdan simülasyondur. Gerçek kart numarası tutulmaz.

Milestone 2 teslimi şunları içerir: 10 InnoDB tablosu, kısıtlar, tetikleyiciler, prosedürler, örnek veri, beş ham SQL CRUD dosyası, 10 karmaşık sorgu ve MySQL'e bağlı bir Flask sayfası.

ORM yok. SQLite yok. Veritabanı MySQL 8.0.16 veya daha yeni, InnoDB, `utf8mb4` / `utf8mb4_turkish_ci`. Ham SQL kalır.

## Ne işe yarar

Bir sürücü hesabı açar, aracını kaydeder, şehirdeki uygun şarj noktasını görür ve saat aralığı ayırır. İstasyon bir operatöre aittir. Rezervasyon başlayınca şarj oturumu açılır. Oturum bitince enerji ve tutar kayda geçer, ödeme ve fatura satırı yazılır. Sürücü, tamamlanmış bir oturumu olan istasyona bir kez yorum bırakır.

Uygulamada kayıt, giriş, profil, araç, yönetici, istasyon arama, boş nokta, rezervasyon, şarj oturumu, ödeme ve rapor sayfaları vardır. Operatör şirket profili ve panosu, kullanıcı yorumları ve Q-07 sayfası da Flask üzerinden kullanılabilir. Kurallar veritabanındadır. Uygulama onları atlayamaz.

## Nasıl çalışır

1. `.env` yerel MySQL hesabını verir. Uygulama bu dosyayı okur. `.env.example` yalnızca şablondur.
2. `python scripts/init_db.py` `abroad` veritabanını kurar. Başka veritabanına dokunmaz.
3. Yükleyici dosyaları şu sırayla çalıştırır: `sql/schema` (önce `00_drop.sql`), `sql/procedures`, `sql/triggers`, `sql/seed`.
4. `python run.py` Flask'ı `http://127.0.0.1:5000` adresinde açar.
5. `/` ve `/stations` aynı sayfadır. Şehir seçilince `sql/queries/flask_list_stations.sql` parametreli çalışır. Boş şehir filtresi tüm aktif istasyonları getirir.
6. `/operator/profile` operatör şirket bilgisini oluşturur veya günceller. `/operator/dashboard` yalnızca oturum açmış operatörün Q-08 sonuçlarını gösterir.
7. `/reviews` kullanıcının tamamlanmış şarj oturumu olduğu istasyonlara yorum yazmasını, kendi yorumunu düzenlemesini veya silmesini sağlar. İstasyon yorumları `/stations/<station_id>/reviews` adresindedir.
8. `/reports/top-stations` Q-07 sonuçlarını şehir başına en yüksek puanlı beş istasyon olarak gösterir.

Örnek hesapların şifresi `Test1234!` değeridir. Veritabanında bcrypt özeti durur. Bu, MySQL `root` şifresi değildir.

## Kurulum

MySQL 8 kurulur. Bu bilgisayarda MySQL Scoop ile kuruludur ve Windows servisi değildir. Sunucu kapalıysa bağlantı `2003 (HY000)` ve Windows `10061` verir. `.env` doğru olsa da sunucu dinlemiyorsa sonuç aynıdır.

Kök dizinde:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

| Komut | Ne yapar |
|---|---|
| `python -m venv .venv` | Projeye özel Python ortamını kurar. Sistem paketlerine karışmaz. |
| `.venv\Scripts\activate` | Sonraki `python` ve `pip` çağrılarını bu ortama alır. |
| `pip install -r requirements.txt` | Flask, `mysql-connector-python` ve bcrypt kurar. ORM kurulmaz. |
| `copy .env.example .env` | Şablondan yerel ayar dosyasını üretir. `.env` git'e girmez. |

`.env` alanları:

| Anahtar | Anlam |
|---|---|
| `MYSQL_HOST` | Sunucu. Yerelde `localhost`. |
| `MYSQL_PORT` | Port. `3306`. |
| `MYSQL_USER` | MySQL kullanıcısı. Bu makinede `root`. |
| `MYSQL_PASSWORD` | Yerel MySQL hesabının şifresi. Repodaki örnek `change-me` değeridir. `.env` kopyalandıktan sonra kendi şifrenle değiştirilir. Gerçek şifre repoya yazılmaz. |
| `MYSQL_DATABASE` | Proje veritabanı: `abroad`. |
| `FLASK_SECRET_KEY` | Flask oturum anahtarı. `app/__init__.py` bu değeri `.env` dosyasından okur. Anahtar yoksa `dev-change-me` kullanılır. |

MySQL'i açmak için ayrı bir terminal açık kalır:

```powershell
mysqld --console --port=3306
```

`ready for connections` ve `port: 3306` yazınca sunucu hazırdır. Sonra proje terminalinde:

```powershell
python scripts/init_db.py
python run.py
```

Tarayıcı: `http://127.0.0.1:5000/stations`

Kapatmak için üçüncü bir terminalde:

```powershell
mysqladmin --protocol=TCP -h 127.0.0.1 -P 3306 -u root -p shutdown
```

`Shutdown complete` yazınca sunucu durur. `mysqld` penceresi de kapanır.

| Komut | Ne yapar |
|---|---|
| `mysqld --console --port=3306` | MySQL sunucusunu öne alır. Pencere kapanırsa sunucu da kapanır. |
| `python scripts/init_db.py` | `abroad` veritabanını silip şema, rutin ve örnek veriyle yeniden kurar. Bittiğinde `Loaded database abroad with 10 tables.` yazar. |
| `python run.py` | Flask geliştirme sunucusunu `127.0.0.1:5000` üzerinde açar. Dosya değişince süreç yeniden yüklenir. |
| `python scripts/test_sql_split.py` | SQL ayırıcısını MySQL olmadan dener. Tetikleyici gövdesindeki noktalı virgülün yanlış kesilmediğini kontrol eder. |
| `python -m unittest discover -s tests -v` | Hesap, araç ve yönetici sayfalarını yerel MySQL üzerinde dener. Başta ve sonda `init_db.py` çalışır, seed aynı kalır. |
| `mysqladmin ... shutdown` | Çalışan sunucuya kapanma emri gönderir. |

Flask, `.env` dosyasını kendi yüklemez. Bağlantı `scripts/sql_exec.py` içindeki `load_env` ile okunur. Konsoldaki `Install python-dotenv` uyarısı bu yüzden çıkar. Ek paket gerekmez.

## Dosyalar nerede

| Klasör veya dosya | İçerik |
|---|---|
| `sql/schema/` | `CREATE TABLE` ve `00_drop.sql`. Tablo tanımı burada değişir. |
| `sql/procedures/` | `CREATE PROCEDURE`. Çakışma kontrolü ve ortak kontroller. |
| `sql/triggers/` | `CREATE TRIGGER`. Satır yazılırken çalışan kurallar. |
| `sql/seed/` | Toplantı verisi. `INSERT` listesi elle değiştirilmez. |
| `sql/seed_large/` | Açık kaynaklardan üretilen büyük veri (`--seed large`). Elle değiştirilmez. |
| `data/processed/` | Seçilen istasyon ve noktaların OSM kimlikleriyle CSV dökümü. |
| `sql/queries/` | On analitik sorgu ve Flask'ın istasyon sorgusu. |
| `sql/crud/` | Her üyenin kendi tabloları için ham SQL örneği. |
| `scripts/init_db.py` | Veritabanını baştan kuran yükleyici. |
| `scripts/sql_exec.py` | `.env` okur, SQL dosyasını ifadelerine böler, rutini tek komut gönderir. |
| `scripts/seed_model.py` | Örnek satırları ve tetikleyici kurallarını Python'da üretir. |
| `scripts/test_sql_split.py` | Ayırıcının birim testi. |
| `app/` | Flask uygulaması ve MySQL bağlantısı. |
| `templates/` | Sayfaların Jinja şablonları. `base.html` ortak menüyü ve giriş durumunu taşır. |
| `tests/` | Hesap, araç ve yönetici sayfalarının testleri. |
| `run.py` | Uygulamayı başlatır. |
| `.env.example` | Ayar şablonu. Repoda durur. |
| `.env` | Yerel sır. Repoda durmaz. |

Bir tabloyu değiştirmek için ilgili `sql/schema/*.sql` dosyası açılır, `CREATE TABLE` düzenlenir ve `python scripts/init_db.py` yeniden çalıştırılır. Yükleyici önce tabloları siler, sonra şemayı, rutinleri ve seed'i baştan yazar. Canlı sunucuda elle yapılan satırlar bu komutla gider.

Örnek veriyi değiştirmek için `scripts/seed_model.py` düzenlenir ve seed dosyaları yeniden üretilir. Seed dosyasındaki `INSERT` listesini elle kesmek, tetikleyici kurallarıyla çelişen satır üretebilir.

Bir kuralı değiştirmek için o kuralın tetikleyici veya prosedür dosyası düzenlenir, sonra yine `init_db.py` çalıştırılır.

## Tablolar

İlişki zinciri: `User` aracını `Vehicle` tablosuna yazar. Operatörün şirket kartı `StationOperator` satırıdır. Şirketin istasyonu `ChargingStation`, istasyonun prize `ChargingPoint` denir. Sürücü bir prize `Reservation` ayırır. Rezervasyondan en fazla bir `ChargingSession` çıkar. Oturumun faturası `Payment` satırıdır ve bir `PaymentMethod` kullanır. `Review`, kullanıcı ile istasyon arasındaki çoka çok bağı çözer.

| Tablo | Dosya | Sahip | Ne tutar |
|---|---|---|---|
| `User` | `sql/schema/01_user.sql` | Tufan Kaan İsli | Sürücü, operatör ve yönetici hesabı. `role` üç değer alır. `balance` sanal cüzdandır ve negatif olamaz. E-posta tekildir. |
| `Vehicle` | `sql/schema/05_vehicle.sql` | Tufan Kaan İsli | Kullanıcının aracı. Plaka boşluksuz ve büyük harftir, örneğin `34ABC123`. Konnektör `Type2`, `CCS2`, `CHAdeMO`, `Type1`, `CCS1` veya `GBT` olur. |
| `StationOperator` | `sql/schema/02_station_operator.sql` | Muhammed Eymen Aydın | `role = operator` olan kullanıcıya bağlı şirket. Kullanıcı başına bir profil. Vergi numarası 10 veya 11 hanedir. |
| `ChargingStation` | `sql/schema/03_charging_station.sql` | Muhammed Emin Adıyaman | İstasyonun yeri, şehri, çalışma saati ve durumu (`active`, `maintenance`, `closed`). Gece yarısını aşan saat yoktur. Doluluk burada tutulmaz. |
| `ChargingPoint` | `sql/schema/04_charging_point.sql` | Muhammed Emin Adıyaman | İstasyonun içindeki prize. Güç, kWh fiyatı, konnektör ve teknik durum. Dolu olup olmadığı rezervasyondan hesaplanır. |
| `PaymentMethod` | `sql/schema/06_payment_method.sql` | Mert Arda Duran | Kayıtlı ödeme yöntemi. Yalnızca maskeli referans durur. Tür `credit_card`, `debit_card` veya `wallet`. Kartta biçim `**** **** **** 1234`, cüzdanda `WALLET` olur. Kullanıcı başına bir varsayılan yöntem. |
| `Reservation` | `sql/schema/07_reservation.sql` | Tuna Yıldız | Bir aracın bir prize ayırdığı aralık. Durum `confirmed`, `in_progress`, `completed`, `cancelled` veya `no_show`. |
| `ChargingSession` | `sql/schema/08_charging_session.sql` | Tuna Yıldız | Rezervasyondan doğan oturum. İlişki bire birdir. `cost`, bitişteki enerji çarpı fiyattır. |
| `Payment` | `sql/schema/09_payment.sql` | Mert Arda Duran | Oturumun tahsilatı ve faturası. Oturum başına bir satır. Fatura numarası `INV-YYYY-NNNNNN` biçimindedir. |
| `Review` | `sql/schema/10_review.sql` | Muhammed Eymen Aydın | Kullanıcının bir istasyona 1 ile 5 arası puanı. Aynı çift bir kez yazılır. |

`User` MySQL'de ayrılmış sözcüktür. Sorguda ters tırnakla yazılır: `` `User` ``.

Silme sırası çocuk tablodan başlar. `sql/schema/00_drop.sql` bunu yapar. Sahip Tufan Kaan İsli'dir. `FOREIGN_KEY_CHECKS` geçici olarak kapanır, on tablo düşer, kontrol geri açılır.

## Kurallar

| Nesne | Dosya | Sahip | Ne zorlar |
|---|---|---|---|
| `trg_user_role_lock` | `sql/triggers/01_user_role_lock.sql` | Tufan | Operatör profili dururken rol değişmez. |
| `trg_operator_role` | `sql/triggers/02_operator_role.sql` | Eymen | Operatör satırı yalnızca `operator` rolündeki kullanıcıya bağlanır. |
| `trg_review_bi` | `sql/triggers/07_review_completed_session.sql` | Eymen | Yorum, o istasyonda tamamlanmış oturumdan sonra yazılır. |
| `trg_review_bu` | `sql/triggers/08_review_update.sql` | Eymen | Kullanıcı veya istasyon değişirse, yeni istasyonda tamamlanmış oturum aranır. |
| `sp_assert_reservation_refs` | `sql/procedures/01_assert_reservation_refs.sql` | Tuna | Araç sahibi, konnektör uyumu, istasyon durumu ve çalışma saati. |
| `trg_reservation_bi` | `sql/triggers/03_reservation_insert.sql` | Tuna | Bu kontrolleri eklemede çalıştırır. |
| `trg_reservation_bu` | `sql/triggers/04_reservation_update.sql` | Tuna | Aynı kontrolleri güncellemede, yalnızca kullanıcı, araç, nokta veya saat değişince çalıştırır. Yalnızca durum değişikliği (iptal, tamamlama, `no_show`) bakımdaki istasyonda da yapılabilir. |
| `sp_create_reservation` | `sql/procedures/02_create_reservation.sql` | Tuna | Prizi ve aracı kilitler. Aynı prizde ya da aynı araçta çakışan `confirmed` veya `in_progress` rezervasyonu reddeder, sonra satırı ekler. |
| `sp_assert_payment_owner` | `sql/procedures/03_assert_payment_owner.sql` | Mert | Ödeme yöntemi ile oturum aynı kullanıcıya aittir. Oturum bitmiştir (`active` değildir). Tutar oturumun ücretine eşittir. |
| `trg_payment_bi` | `sql/triggers/05_payment_insert.sql` | Mert | Bunu eklemede denetler. |
| `trg_payment_bu` | `sql/triggers/06_payment_update.sql` | Mert | Bunu güncellemede denetler. Durum yalnızca `pending` → `completed`/`failed`, `failed` → `pending`/`completed` ve `completed` → `refunded` yönünde değişir. |

Rezervasyon çakışması tetikleyicide değil, `sp_create_reservation` içindedir. Prosedür önce prizi ve aracı kilitler, sonra çakışmaya bakar. Böylece aynı anda gelen iki istek aynı boş slotu alamaz. Yeni rezervasyon uygulamada bu prosedürle açılır. Seed, prosedürü çağırmaz. Doğrudan `INSERT` kullanır. `scripts/seed_model.py` çakışmasız satır üretir.

Aynı sınır varsayılan ödeme yöntemi için de geçerlidir. Tetikleyici eski varsayılanın bayrağını kapatamaz. Yeni varsayılan, aynı transaction içinde eski bayrağı kapatarak yazılır. Mert'in CRUD dosyası bunu gösterir. Kullanıcı başına tek varsayılan kuralını `uq_method_one_default` indeksi zorlar. Eski bayrak kapanmadan yazılan ikinci varsayılan reddedilir.

CCS2 aracı CCS2 ve Type2 prize gidebilir. CCS1 aracı CCS1 ve Type1 prize gidebilir. Tersi ve CHAdeMO uyuşmazlığı reddedilir.

## Kim neyi üstlendi

| Üye | Üstlendiği iş |
|---|---|
| Tufan Kaan İsli | `User`, `Vehicle`, rol kilidi, bu iki tablonun seed'i, veritabanını silen ve kuran yükleyici, Flask istasyon sayfası, Q-09, Q-10 ve kullanıcı/araç CRUD'u. |
| Muhammed Eymen Aydın | `StationOperator`, `Review`, operatör rolü ve tamamlanmış oturum tetikleyicileri, bu iki tablonun seed'i, operatör/yorum CRUD'u, Q-07, Q-08. |
| Muhammed Emin Adıyaman | `ChargingStation`, `ChargingPoint`, bu iki tablonun seed'i, istasyon/nokta CRUD'u, Q-01, Q-02. |
| Mert Arda Duran | `PaymentMethod`, `Payment`, sahip kontrolü ve ödeme tetikleyicileri, bu iki tablonun seed'i, ödeme CRUD'u, Q-05, Q-06. |
| Tuna Yıldız | `Reservation`, `ChargingSession`, rezervasyon prosedürleri ve tetikleyicileri, bu iki tablonun seed'i, rezervasyon/oturum CRUD'u, Q-03, Q-04. |

3 Aralık prova günüdür. Yeni dosya gerekmez. `init_db.py`, Flask sayfası, beş CRUD dosyası ve sorgular mysql istemcisinde bir kez çalıştırılır.

## Örnek veri

Seed on dosyadadır, `sql/seed/01_user.sql` ile `sql/seed/10_review.sql` arasında. Toplantıda görülen hesaplar:

| Kim | E-posta | Rol |
|---|---|---|
| Ayşe Demir, Can Kaya | `ayse.admin@abroad.test`, `can.admin@abroad.test` | admin |
| Deniz, Ece, Emre | `deniz.acar@zorlu.test`, `ece.bulut@esarj.test`, `emre.koc@voltrun.test` | operator |
| Elif, Burak, Selin ve diğer sürücüler | `*@abroad.test` | user |

Şifre hepsinde `Test1234!` değeridir. İstasyonlardan ikisi toplantıda öne çıkar: Zorlu Center Şarj ve Kadıköy Rıhtım Şarj. Hakan Çelik yüksek iptal oranıyla Q-04'te görünür. Derya Uçar ve Cem Aslan Q-10'da hareketsiz kullanıcıdır.

## Sorgular

Hepsi `sql/queries/` altındadır. mysql istemcisinde `SOURCE` ile çalışır. Dosyanın başındaki yorum beklenen satırı yazar.

| Sorgu | Dosya | Sahip | Soru |
|---|---|---|---|
| Flask | `flask_list_stations.sql` | Tufan | Aktif istasyonlar. İsteğe bağlı şehir filtresi. |
| Flask | `flask_reservation_options.sql` | Tuna | Rezervasyon formundaki kullanıcı, araç ve nokta listeleri. |
| Flask | `flask_list_reservations.sql` | Tuna | Rezervasyonlar ve varsa şarj oturumları. İsteğe bağlı kullanıcı filtresi. |
| Flask | `flask_create_reservation.sql` | Tuna | `sp_create_reservation` çağrısı. |
| Flask | `flask_cancel_reservation.sql` | Tuna | Henüz başlamamış onaylı rezervasyonu `cancelled` yapar. Satır silinmez. |
| Flask | `flask_start_session.sql` | Tuna | Rezervasyonu kilitler, oturumu açar, rezervasyonu `in_progress` yapar. |
| Flask | `flask_finish_session.sql` | Tuna | Enerjiyi ve o anki fiyatla tutarı yazar, rezervasyonu `completed` yapar. |
| Q-01 | `q01_available_points.sql` | Emin | Şehir, konnektör ve saat aralığına uygun boş prizler. |
| Q-02 | `q02_utilization.sql` | Emin | Son 30 günde istasyon doluluk oranı. |
| Q-03 | `q03_peak_hours.sql` | Tuna | İstasyon başına en yoğun üç saat. |
| Q-04 | `q04_cancel_rate.sql` | Tuna | En az beş rezervasyonu olup iptal veya gelmeme oranı yüzde 30'u geçen kullanıcı. Örnekte Hakan Çelik. |
| Q-05 | `q05_monthly_revenue.sql` | Mert | Operatörün aylık tamamlanmış tahsilatı. İade ve başarısız ödeme dışarıda. |
| Q-06 | `q06_payment_share.sql` | Mert | Tamamlanmış ödemelerin yönteme göre payı. Yüzdeler 100 eder. |
| Q-07 | `q07_top_stations.sql` | Eymen | Şehir başına en yüksek puanlı istasyonlar. En az beş yorum gerekir. |
| Q-08 | `q08_operator_dashboard.sql` | Eymen | Bir operatörün istasyon özeti. `@operator_id` 2 veya 3 yapılınca diğer şirket görünür. |
| Q-09 | `q09_vehicle_activity.sql` | Tufan | Bir kullanıcının araç başına şarjı. Oturumu olmayan araç da sıfırla listelenir. |
| Q-10 | `q10_dormant_users.sql` | Tufan | Son 90 günde rezervasyonu olmayan aktif kullanıcılar. |

## CRUD denemesi

`sql/crud/` altındaki dosya kendi transaction'ını açar ve `ROLLBACK` ile biter. Seed bozulmaz. Dosya tekrar çalıştırılabilir.

mysql istemcisi `abroad` veritabanındayken:

```text
SOURCE sql/crud/tufan_user_vehicle.sql;
SOURCE sql/crud/emin_station_point.sql;
SOURCE sql/crud/tuna_reservation_session.sql;
SOURCE sql/crud/mert_payment.sql;
SOURCE sql/crud/eymen_operator_review.sql;
```

İstemciye girmek için:

```powershell
mysql --protocol=TCP -h 127.0.0.1 -P 3306 -u root -p abroad
```

| Dosya | Sahip | Ne gösterir |
|---|---|---|
| `tufan_user_vehicle.sql` | Tufan | Kullanıcı ve araç ekleme. Tekrarlanan e-posta ve plaka, `ROLLBACK` kaldırılırsa görünür. |
| `emin_station_point.sql` | Emin | İstasyon ve ilk prizleri aynı transaction'da ekleme. |
| `tuna_reservation_session.sql` | Tuna | Boş slota rezervasyon. Dolu slot `sp_create_reservation` ile reddedilir. |
| `mert_payment.sql` | Mert | Yeni varsayılan yöntem eskisini kapatır. Cüzdan yüklenir. Başarısız ödeme yeniden denenir, tamamlanmış ödeme iade edilir. Kullanılmayan demo kart silinir. Hepsi geri alınır. |
| `eymen_operator_review.sql` | Eymen | Yeni operatör profili ve tamamlanmış oturuma dayanan yorum. |

Tabloyu mysql içinde görmek için:

```sql
USE abroad;
SHOW TABLES;
SHOW CREATE TABLE `User`;
SHOW CREATE TABLE Vehicle;
```

Her üye toplantıda `SHOW CREATE TABLE` ile kendi iki tablosunu açar.

## Toplantıda sıra

1. Bu README'deki şema ve Milestone 2 ER diyagramı.
2. `SHOW CREATE TABLE` ile her üyenin kendi tabloları.
3. Tarayıcıda `/stations`. Şehir filtresi `flask_list_stations.sql` sorgusunu çalıştırır.
4. Beş CRUD dosyası `SOURCE` ile. İşlem `ROLLBACK` ile biter.
5. Q-01, Q-04, Q-07 ve Q-10 satır döndürür. Diğer sorgular da seed üzerinde çalışır.
6. `git log`. Her dosya sahibinin kendi hesabından gelmiştir.

## Rezervasyon ve oturum sayfaları

Sahibi Tuna. Giriş henüz yok, bu yüzden sayfa işlemi yapan kullanıcıyı listeden seçtirir.

| Adres | Ne yapar |
|---|---|
| `GET /reservations` | Kullanıcı seçilince araçları ve noktalarıyla rezervasyon formunu, altında rezervasyon listesini gösterir. |
| `POST /reservations` | `sp_create_reservation` tek işlem içinde çağrılır. Çakışma, araç sahibi, soket, istasyon durumu ve çalışma saati veritabanında denetlenir. Hata Türkçe mesajla döner. Geçmiş saat formda reddedilir. |
| `POST /reservations/<id>/cancel` | Yalnızca başlangıcı gelmemiş `confirmed` rezervasyonu `cancelled` yapar. |
| `POST /reservations/<id>/start` | Rezervasyon saatinden 15 dakika önceden saat bitene kadar oturum açar. Aynı rezervasyona ikinci oturum açılamaz. |
| `POST /sessions/<id>/finish` | Girilen kWh ile oturumu kapatır. Tutar, enerji çarpı noktanın o anki fiyatıdır. Enerji aracın batarya kapasitesini aşamaz. |
| `GET /reports/peak-hours` | Q-03 sonucunu istasyon istasyon gösterir. |
| `GET /reports/cancel-rate` | Q-04 sonucunu gösterir. |

Demo: `/reservations` sayfasında Elif Yılmaz seçilir, Zorlu A2'ye şu anki saati kapsayan bir rezervasyon açılır, şarj başlatılır, birkaç saniye sonra 12.5 kWh ile bitirilir. Tutar 123.75 TL çıkar.

## Hesap, araç ve yönetici sayfaları

Sahibi Tufan. Giriş `auth_user_id` oturum anahtarını yazar. Aynı id ödeme sayfalarının okuduğu `user_id` anahtarına da yazılır. Rol ve aktiflik her istekte MySQL'den yeniden okunur. Pasifleştirilen hesap bir sonraki istekte oturumdan düşer.

| Adres | Kim | Ne yapar | SQL |
|---|---|---|---|
| `GET/POST /register` | Herkes | Sürücü hesabı açar, şifreyi bcrypt ile saklar, e-postayı küçük harfe çevirir. Aynı e-posta `uq_user_email` ile reddedilir. | `flask_auth.sql` |
| `GET/POST /login` | Herkes | E-posta ve bcrypt özetini karşılaştırır. Pasif hesap girmez. Yanlış e-posta ve yanlış şifre aynı mesajı verir. | `flask_auth.sql` |
| `POST /logout` | Giriş yapan | Oturumu temizler. | — |
| `GET/POST /profile` | Giriş yapan | Ad, soyad ve telefonu günceller. | `flask_profile.sql` |
| `POST /profile/password` | Giriş yapan | Mevcut şifre doğruysa yenisini yazar. | `flask_profile.sql` |
| `GET/POST /vehicles` | Giriş yapan | Araçları listeler, araç ekler. Aynı sayfada Q-09 araç başına şarj özeti. | `flask_vehicles.sql`, `q09_vehicle_activity.sql` |
| `POST /vehicles/<id>/edit` | Aracın sahibi | Marka, model, batarya, soket. Yaklaşan rezervasyonu olan aracın soketi değişmez. | `flask_vehicles.sql` |
| `POST /vehicles/<id>/delete` | Aracın sahibi | Rezervasyon geçmişi olan araç `fk_res_vehicle` ile korunur. | `flask_vehicles.sql` |
| `GET/POST /admin/users` | Yönetici | Rol, durum ve e-posta filtresi, 10'arlı sayfa. Seçilen rolle hesap açar. | `flask_admin_users.sql` |
| `POST /admin/users/<id>/role` | Yönetici | Rol değiştirir. Operatör profili varsa `trg_user_role_lock` reddeder. | `flask_admin_users.sql` |
| `POST /admin/users/<id>/active` | Yönetici | Hesabı aktifleştirir veya pasifleştirir. Geçmiş satırlar durur. | `flask_admin_users.sql` |
| `POST /admin/users/<id>/delete` | Yönetici | Geçmişi olmayan hesabı siler. Araç, ödeme yöntemi ve yorum `CASCADE` ile gider. Rezervasyonu olan hesap silinmez. | `flask_admin_users.sql` |
| `GET /reports/dormant-users` | Yönetici | Q-10: son 90 günde rezervasyonu olmayan aktif sürücüler. | `q10_dormant_users.sql` |

Yönetici kendi rolünü değiştiremez, kendini pasifleştiremez, kendini silemez. Sürücü yönetici sayfasında 403 alır. Giriş yapmamış ziyaretçi girişe yönlendirilir, girişten sonra istediği sayfaya döner.

Demo: `ayse.admin@abroad.test` ile giriş, `/admin/users?role=operator`, Deniz'in rolünü `Sürücü` yapmayı dene, tetikleyici reddeder. Sonra `elif.yilmaz@abroad.test` ile giriş, `/vehicles`, Q-09 tablosunda iki araç görünür.

## Büyük veri seti (açık kaynaklardan)

Varsayılan seed küçük ve elle doğrulanmış 152 satırdır; testler ve demo onu kullanır. M2 planındaki hacim `sql/seed_large/` altındadır: 111.710 satır.

```powershell
python scripts/download_datasets.py      # kaynakları data/raw/ altına indirir (git'e girmez)
python scripts/build_large_dataset.py    # dönüştürür, eşler, kuralları denetler, sql/seed_large/ yazar
python scripts/init_db.py --seed large   # büyük veriyi gerçek tetikleyicilerden geçirerek yükler (~17 s)
python scripts/init_db.py                # küçük demo seed'ine geri döner
```

| Tablo | Kaynak | Ne alındı, ne değişti |
|---|---|---|
| `ChargingStation` (300) | OpenStreetMap, Türkiye `amenity=charging_station` (© OpenStreetMap katkıcıları, ODbL 1.0) | Konum, ad, operatör, çalışma saati, adres. İl ve ilçe OSM idari sınırlarından. Operatörü olmayan veya özel erişimli istasyon alınmaz. İstanbul, Ankara ve İzmir önceliklidir. |
| `StationOperator` (32) | OSM `operator` etiketi | Şirket adı gerçek (ZES, Eşarj, Sharz.net, Tesla, Trugo…). Vergi no ve telefon üretilir. |
| `ChargingPoint` (662) | OSM `socket:type2_combo`, `socket:type2`, `socket:chademo` ve `:output` | Soket sayısı ve kW gerçek. Soket etiketi olmayan istasyonda `capacity` ile varsayılan CCS2/Type2 karışımı. Tarife AC 10,49 / DC 14,99 / ≥150 kW 16,49 TL varsayımdır. |
| `Vehicle` (1.351) | Washington DOL EV Population (Kaggle) + EV Specs Dataset 2025 (ev-database.org, CC BY 4.0) | Marka/model sıklığı WA tam elektrikli araçlarından, batarya ve soket özellik verisinden. Nissan Leaf ve Togg T10X üretici değerleriyle eklenir; Togg payı Türkiye pazarı için %15'tir. Plaka üretilir. |
| `Reservation` (39.999), `ChargingSession` (32.126) | City of Palo Alto EV charging sessions (AC) ve Dundee City Council EV usage 2025 (DC, ultra hızlı) | Gerçek oturumun haftanın günü, saati, süresi ve kWh'i 2026 takvimine taşınır. Enerji batarya ve şarj gücüyle sınırlanır. Aynı noktada ve aynı araçta çakışma yoktur. |
| `User`, `PaymentMethod`, `Payment`, `Review` | Üretilir (Faker `tr_TR`) | Türkiye için açık kişisel, ödeme veya yorum verisi yok. Tutar = oturum ücreti; yorum yalnız o istasyonda tamamlanmış oturumdan sonra. |

Bakıma alınan 22 istasyon ve 31 nokta yalnız geçmiş rezervasyon taşır. Durumları geçmiş yüklendikten sonra `11_status_updates.sql` ile değişir. Bu veride on sorgunun en yavaşı yaklaşık 199 ms sürer (NFR-05 sınırı 500 ms).

Dundee verisinin portalında lisans belirtilmemiştir; ders projesi kapsamında kaynak gösterilerek kullanılır.

## 11 Aralık

Milestone 3 raporu ve sayfalar bu tarihe kadar biter. Toplantıda kalan iş olarak anlatılır.

- Tufan: kayıt, giriş, profil, araç, yönetici hesap listesi, Q-09 ve Q-10 sayfaları.
- Emin: istasyon arama, priz filtresi, operatör istasyon ve priz formları, Q-01 ve Q-02.
- Tuna: rezervasyon açma ve iptal, oturum başlatma ve bitirme, Q-03 ve Q-04.
- Mert: ödeme yöntemi, ödeme, cüzdan yükleme, fatura, Q-05 ve Q-06.
- Eymen: operatör profili, yorum, operatör panosu, Q-07 ve Q-08.

Ham SQL kalır. Formlar Jinja şablonudur. Yeni rezervasyon `sp_create_reservation` ile açılır.
