# kasir-lite

Aplikasi kasir (POS) **offline** untuk warung, toko kelontong, dan UMKM
Indonesia. Satu file Python, **tanpa dependency** (stdlib saja:
`http.server` + `sqlite3`), tanpa cloud, tanpa akun, tanpa biaya bulanan.
Data tersimpan lokal di file SQLite milikmu sendiri.

![Layar kasir](docs/screenshot-kasir.png)

## Kenapa dibuat begini

Riset POS UMKM Indonesia (catatan lengkap di
[docs/research.md](docs/research.md)) menunjukkan pola yang sama di
semua aplikasi kasir yang bagus: kasir tetap jalan saat internet putus,
checkout hitungan detik dengan tombol besar, pembayaran tunai + QRIS,
stok terpotong otomatis dengan peringatan menipis, dan laporan harian
yang menjawab "omzet hari ini berapa". kasir-lite mengambil inti itu
dalam bentuk paling sederhana yang bisa dijalankan di komputer/HP lama
sekalipun.

## Fitur

- **Layar kasir cepat** — ketuk kartu produk atau cari nama/SKU/barcode
  (shortcut `/`), keranjang dengan qty +/−, total besar selalu terlihat,
  tombol bayar besar (shortcut `F2`).
- **Diskon % dan pajak %** opsional per transaksi.
- **Pengaturan toko** — nama toko, alamat, telepon/WhatsApp, dan catatan
  kaki struk bisa diubah di tab **Pengaturan**; muncul di kepala aplikasi
  dan di struk (tersimpan di SQLite).
- **Pembayaran tunai / QRIS / kartu** — tempel payload QRIS statis toko di
  tab Pengaturan dan checkout menampilkan QR **dinamis dengan nominal
  sudah tertanam** (pembeli tinggal scan, tanpa mengetik nominal); gambar
  QR statis tetap bisa diupload sebagai cadangan (lihat "QRIS" di bawah).
  Tidak ada kredensial pembayaran di aplikasi ini.
- **Kembalian otomatis** untuk pembayaran tunai.
- **Stok otomatis** — terpotong tiap transaksi, kartu produk menandai
  stok menipis (kuning) dan habis (merah), checkout menolak qty melebihi
  stok.
- **Produk & stok** — tambah/ubah/hapus produk, SKU, barcode, stok
  minimum, kategori, peringatan stok menipis.
- **Import produk dari CSV** — upload/tempel CSV di halaman Produk untuk
  memasukkan ratusan SKU sekaligus (lihat bagian di bawah).
- **Cetak struk thermal 58/80mm** — pilih lebar kertas di layar kasir,
  tombol **Cetak struk** setelah bayar, dan **Cetak ulang** dari riwayat
  (lihat "Cetak struk" di bawah).
- **Laporan per periode** — preset Hari ini/Kemarin/7 hari/30 hari atau
  rentang tanggal bebas; kartu ringkasan (omzet, transaksi, rata-rata,
  item terjual), per metode bayar dengan bar proporsi, produk terlaris
  berperingkat, omzet per hari, stok menipis, dan tombol cetak laporan.
- **Riwayat transaksi selamanya** — semua transaksi tersimpan di SQLite
  lokal, bukan hanya hari ini, sampai kamu menghapusnya sendiri. Filter
  rentang tanggal + pencarian produk/metode/nomor, tergrup per hari
  dengan subtotal harian.
- **Hapus riwayat** — hapus satu transaksi (stok dikembalikan, untuk
  koreksi salah input), hapus rentang tanggal, atau hapus semua riwayat
  (konfirmasi ganda + ketik `HAPUS`; produk & pengaturan tidak ikut
  terhapus; stok massal hanya dikembalikan bila kotaknya dicentang).
- **Unduhan laporan rapi** — CSV terstruktur (judul toko, periode,
  ringkasan, per metode, terlaris, per hari, daftar transaksi, stok
  menipis; angka polos siap diolah di Excel/Google Sheets) dan laporan
  **HTML** mandiri siap cetak/simpan PDF. Export riwayat (satu baris per
  item) dan katalog produk juga ada; file produk bisa diedit di Excel
  lalu di-import lagi (format sama persis).
- **Data demo** 10 produk warung supaya bisa langsung dicoba.
- **HP + PC satu data (mode LAN)** — jalankan `python3 kasir.py --lan`
  di PC kasir; HP/tablet/PC lain di Wi-Fi yang sama membuka alamatnya di
  browser (tanpa instal), login PIN, dan berbagi produk/stok/riwayat yang
  sama. Checkout dua kasir bersamaan tidak bisa oversell stok.
- **Offline total** — server lokal, database SQLite satu file, mudah
  di-backup (copy file-nya).

## Cara menjalankan

Butuh Python 3.9+ saja.

```bash
python3 kasir.py            # http://127.0.0.1:8765
python3 kasir.py --port 9000 --db toko-saya.db
```

Mode bawaan hanya bisa dibuka dari komputer itu sendiri
(`127.0.0.1`) — paling aman untuk satu kasir.

## Pakai di HP + PC (satu Wi-Fi)

Satu PC jadi "server kasir", HP/tablet/PC lain jadi layar kasir
tambahan dengan data yang sama persis (produk, stok, riwayat, laporan).
Tidak ada yang perlu diinstal di HP.

**PC Windows?** Ikuti [Panduan Windows](PANDUAN-WINDOWS.md) bahasa
awam: pasang Python, unduh ZIP, klik dua kali **Mulai-Kasir.bat**,
izinkan Firewall untuk Private networks, lalu pindai QR dari HP.

1. Di PC kasir, jalankan mode LAN:

   ```bash
   python3 kasir.py --lan            # PIN dibuat acak, tampil di terminal
   python3 kasir.py --lan --pin 123456   # atau tentukan PIN sendiri
   ```

   Terminal menampilkan alamat untuk HP, misalnya
   `http://192.168.1.10:8765`, beserta PIN login.

2. Sambungkan HP ke **Wi-Fi yang sama** dengan PC kasir, lalu buka
   alamat itu di browser HP. Cara gampang: di PC buka
   `http://127.0.0.1:8765/connect` (atau tombol **HP/PC** di aplikasi)
   dan pindai QR-nya dengan kamera HP.
3. Masukkan PIN kasir. Sesi berlaku 12 jam per perangkat; tombol
   **Keluar** mengakhirinya. PIN salah dibatasi 5x per 5 menit.
4. Selesai — transaksi dari HP langsung memotong stok yang sama dan
   muncul di riwayat/laporan PC, begitu juga sebaliknya. Dua kasir
   checkout bersamaan tidak bisa menjual stok yang sama dua kali.

Catatan jujur soal batasnya:

- Ini **jaringan lokal toko saja**, bukan internet. PC kasir harus
  menyala dan HP harus satu Wi-Fi; dari luar toko tidak bisa dibuka.
- Karena data penjualan terbuka ke jaringan Wi-Fi, mode LAN **wajib
  PIN**. Pakai Wi-Fi toko yang berpassword, jangan Wi-Fi publik, dan
  jangan teruskan (port-forward) port kasir ke internet — koneksinya
  HTTP biasa tanpa enkripsi.
- Alamat IP PC bisa berubah setelah restart router; kalau alamat lama
  tidak terbuka, lihat alamat baru di terminal atau halaman `/connect`.
  (IP statis/DHCP reservation di router membuatnya tetap.)
- Multi-cabang / akses dari mana saja butuh versi cloud (VPS + HTTPS +
  akun per pengguna) — itu roadmap, belum ada di kasir-lite.

## Import produk dari CSV

Di tab **Produk & Stok**, upload file `.csv` atau tempel isinya, lalu klik
**Import CSV**. Contoh siap pakai: [docs/contoh-produk.csv](docs/contoh-produk.csv).

Formatnya fleksibel untuk file dari Excel warung:

- Header Indonesia/Inggris: `nama`/`name` dan `harga`/`price` wajib;
  `sku`, `barcode`, `stok`/`stock`, `kategori`/`category`, `stok_min`
  opsional.
- Pemisah koma atau titik koma terdeteksi otomatis (Excel Indonesia
  biasanya titik koma).
- Harga boleh `15000`, `15.000`, atau `Rp15.000`.
- SKU/barcode yang sudah ada **di-update** stok + harganya, bukan dobel;
  kolom opsional yang kosong tidak menimpa data lama.
- Baris invalid (nama kosong, harga/stok tidak valid) dilewati dan
  dilaporkan: berapa masuk, berapa baru/diperbarui, berapa dilewati
  beserta nomor baris + alasannya.

```csv
nama;sku;barcode;harga;stok;kategori
Beras 1kg;BRS-001;8992002;Rp15.000;20;Sembako
Minyak Goreng 1L;MYK-001;8992005;18.500;12;Sembako
```

Lewat API juga bisa (body mentah `text/csv`, atau JSON `{"csv": "..."}`):

```bash
curl -X POST -H "Content-Type: text/csv" \
  --data-binary @docs/contoh-produk.csv \
  http://127.0.0.1:8765/api/produk/import
# {"masuk": 3, "baru": 1, "diperbarui": 2, "dilewati": 0, "kesalahan": []}
```

## Pengaturan toko & QRIS

Tab **Pengaturan** berisi identitas toko (nama, alamat, telepon/WhatsApp,
catatan kaki struk) dan QRIS toko. Identitas toko tampil di kepala
aplikasi dan tercetak di struk, termasuk cetak ulang dari riwayat.

Ada dua cara mengintegrasikan QRIS ke aplikasi kasir:

### a) QRIS statis → dinamis lokal — sudah jalan di kasir-lite (gratis, konfirmasi manual)

1. Daftar jadi merchant QRIS di bank/e-wallet yang kamu pakai (DANA,
   OVO, GoPay, BRI, BCA, Mandiri, dll — biasanya gratis lewat aplikasi
   merchant-nya), lalu ambil QR statis tokomu.
2. Di kasir-lite buka tab **Pengaturan** → tempel **payload** QRIS statis
   tokomu: teks panjang diawali `00020101...` hasil decode gambar QR
   merchant (mis. scan QR tokomu pakai aplikasi pembaca QR lalu salin
   teksnya). kasir-lite memvalidasi payload-nya (struktur EMV + CRC16)
   dan menampilkan nama merchant + kota yang terdeteksi, jadi kamu bisa
   memastikan itu benar QR tokomu sebelum dipakai. Payload tersimpan
   lokal di database.
3. Saat pembeli bayar, pilih metode **QRIS** lalu tekan **BAYAR**:
   kasir-lite mengubah payload statis itu jadi QR **dinamis** secara
   lokal (nominal transaksi ditanam di QR) dan menampilkannya besar.
   Pembeli tinggal scan dan konfirmasi di aplikasi pembayaran — nominal
   sudah terisi persis, tidak ada ketik manual yang bisa salah. Kasir
   memastikan uang masuk di aplikasi merchant, lalu menekan
   **✓ Sudah dibayar** untuk menyelesaikan transaksi.

Belum punya payload-nya? Gambar QR statis tetap bisa diupload di tab
yang sama (PNG/JPG/WebP, maks sekitar 2 MB) sebagai cadangan: gambar
ditampilkan besar beserta nominalnya dan pembeli memasukkan nominal
sendiri. Payload selalu didahulukan bila keduanya terpasang.

Kelebihan: gratis, tanpa akun gateway, tanpa API key, nominal tidak bisa
salah ketik. Kekurangan: konfirmasi masih manual oleh kasir (aplikasi
tidak tahu sendiri uang sudah masuk). Biaya MDR QRIS dari penyedia
(umumnya sekitar 0,7% untuk usaha kecil/menengah, usaha mikro lebih
rendah) tetap berlaku sesuai ketentuan bank/e-wallet merchant-mu — itu
urusanmu dengan penyedia, aplikasi ini tidak menyentuh uangnya.

### b) Konfirmasi otomatis via payment gateway — roadmap, belum dibuat

Nominal tertanam sudah jalan lewat cara (a) di atas. Yang belum bisa
tanpa payment gateway (Midtrans, Xendit, DOKU, dll) adalah konfirmasi
otomatis: pembayaran terkonfirmasi lewat webhook sehingga kasir tidak
perlu cek manual dan menekan "Sudah dibayar".
Syaratnya: akun merchant di gateway, API key (rahasia, jangan pernah
ditaruh di kode/repo), server yang bisa menerima webhook dari internet,
dan biaya MDR sekitar 0,7% per transaksi. Karena kasir-lite offline dan
lokal, jalur ini butuh komponen online tambahan; belum diimplementasikan
dan tidak kami pura-purakan sudah ada.

## Cetak struk

Bisa, lewat dialog print browser:

1. Pasang printer thermal (58mm atau 80mm) ke komputer/HP kasir seperti
   biasa — USB, atau Bluetooth yang sudah di-pairing ke sistem operasi —
   sampai printer itu muncul sebagai pilihan printer di OS.
2. Di layar kasir pilih **Lebar kertas struk** (58mm/80mm, tersimpan
   otomatis), selesaikan transaksi, klik **Cetak struk**. Struk lama bisa
   dicetak ulang dari tab **Riwayat** → **Cetak ulang**.
3. Di dialog print browser pilih printer thermal itu, kertas sesuai
   lebar roll, margin **None/Tidak ada**, skala 100%.

Jujur soal batasnya: ini cetak lewat browser, jadi dialog print selalu
muncul (tidak bisa senyap satu klik) dan tidak ada perintah potong kertas
otomatis (auto-cutter). Cetak langsung ESC/POS ke printer Bluetooth/USB
tanpa dialog ada di roadmap — itu butuh agen lokal/driver khusus, belum
dibuat dan tidak kami pura-purakan sudah ada.

## Export laporan & data (CSV/HTML)

- Tab **Laporan**: unduh laporan periode yang sedang ditampilkan sebagai
  **CSV terstruktur** (bagian berurutan: judul toko + periode, ringkasan,
  per metode bayar, produk terlaris, omzet per hari, daftar transaksi,
  stok menipis — kolom `bagian,nama,nilai,detail`, semua angka polos
  tanpa "Rp" supaya bisa dijumlah/diolah di Excel/Google Sheets) atau
  **HTML rapi** siap cetak/simpan PDF dari browser. Ada juga export
  riwayat periode itu.
- Tab **Riwayat**: export riwayat yang sedang tampil (filter tanggal +
  pencarian ikut terbawa; satu baris per item: waktu, metode, produk,
  harga, qty, total, dibayar, kembalian).
- Tab **Produk & Stok**: export katalog produk — edit di Excel/Google
  Sheets, lalu import lagi lewat tombol import di tab yang sama.

Lewat API: `GET /api/export/laporan.csv?dari=YYYY-MM-DD&sampai=YYYY-MM-DD`
(atau `?tanggal=` untuk satu hari), `GET /api/export/laporan.html`
(parameter sama), `GET /api/export/riwayat.csv` (opsional
`?dari=&sampai=&q=`), `GET /api/export/produk.csv`. File CSV memakai BOM
UTF-8 supaya Excel membaca huruf Indonesia dengan benar.

## Riwayat & menghapusnya

Riwayat menyimpan **semua** transaksi selamanya di file SQLite lokal —
bukan hanya hari ini. Yang memilih hari/periode adalah laporan dan
filter riwayat. Untuk membersihkan:

- **Satu transaksi**: tombol **Hapus** di baris riwayat → konfirmasi →
  transaksi hilang dari laporan dan **stok produknya dikembalikan**
  (cocok untuk koreksi salah input).
- **Rentang tanggal / semua riwayat**: panel merah di bawah tab Riwayat
  → konfirmasi → ketik `HAPUS`. Produk dan pengaturan toko tidak ikut
  terhapus. Stok secara bawaan **tidak** dikembalikan untuk hapus massal
  (riwayat lama yang dibersihkan bukan penjualan batal); centang
  kotaknya bila memang ingin stok dikembalikan.
- Penghapusan tidak bisa dibatalkan — export CSV dulu kalau ragu.

## Tes

```bash
python3 -m unittest discover -s tests -v
```

50 tes: logika total/diskon/pajak/kembalian, checkout memotong stok,
penolakan stok tidak cukup, CRUD produk, laporan harian, riwayat,
import CSV (parsing harga/header, duplikat SKU/barcode, baris invalid),
export CSV (round-trip produk export→import, riwayat per item,
laporan, detail transaksi untuk cetak ulang struk), pengaturan toko
(persisten, simpan sebagian, validasi gambar QRIS, struk memuat
identitas toko), laporan/riwayat (agregasi rentang tanggal, filter
+ pencarian riwayat, hapus satu transaksi mengembalikan stok, hapus
rentang/semua tanpa menyentuh produk & pengaturan, unduhan laporan CSV
terstruktur + HTML), dan QRIS dinamis (vektor CRC16, validasi payload
tolak CRC salah/bukan QRIS, konversi statis→dinamis nominal tertanam +
buang tag tip + ganti nominal lama, nama merchant dari payload, encoder
QR matriks acuan + format bit + SVG), dan mode LAN (parser --lan/--pin,
login PIN benar/salah/batas percobaan, HTTP tanpa login ditolak 401,
sesi cookie + logout, halaman /connect, checkout dua kasir bersamaan
dan baris duplikat tidak oversell). Encoder QR juga diverifikasi di
luar test suite: hasil render di-decode kembali persis (zxing-cpp) untuk
payload QRIS 162–302 karakter dan satu payload per versi QR 1–20, dan
matriks kapasitas penuh versi 4–20 identik dengan library segno.

## Roadmap

- Shift kasir + modal awal + Z-report (selisih kas per kasir)
- ~~Import produk CSV~~ (selesai — upload/tempel CSV di halaman Produk)
- ~~Export produk/laporan/riwayat CSV~~ (selesai — tombol unduh di tiap tab)
- ~~Cetak struk thermal 58/80mm~~ (selesai lewat dialog print browser)
- ~~Pengaturan toko + QRIS statis~~ (selesai — tab Pengaturan, QR tampil
  besar saat checkout, konfirmasi manual "Sudah dibayar")
- ~~QRIS dinamis nominal tertanam~~ (selesai — payload statis divalidasi
  EMV+CRC lalu diubah lokal jadi QR dinamis per transaksi; konfirmasi
  tetap manual, gambar statis jadi cadangan)
- ~~Laporan per periode + unduhan rapi + hapus riwayat~~ (selesai —
  preset/rentang tanggal, CSV terstruktur + HTML siap cetak, filter &
  pencarian riwayat, hapus satu/rentang/semua dengan konfirmasi)
- Konfirmasi QRIS otomatis via payment gateway (Midtrans/Xendit/dll:
  webhook pembayaran masuk, butuh akun merchant + API key + komponen
  online)
- Cetak struk ESC/POS langsung ke printer thermal Bluetooth/USB
  (senyap, tanpa dialog, auto-cutter)
- ~~HP + PC satu data (mode LAN)~~ (selesai — `python3 kasir.py --lan`,
  login PIN, QR sambungan di `/connect`, checkout bersamaan anti-oversell)
- Multi-user dengan role (owner vs kasir) + PIN per pengguna
- Versi cloud multi-cabang (VPS + HTTPS + akun) untuk akses dari
  luar jaringan toko
- Split payment dan kasbon pelanggan
- Barcode scanner kamera (HP)

## Lisensi

MIT — lihat [LICENSE](LICENSE).
