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
- **Pembayaran tunai / QRIS / kartu** (dicatat sebagai metode untuk
  laporan; QRIS statis toko tetap dipakai seperti biasa — tidak ada
  integrasi gateway dan tidak ada kredensial pembayaran di aplikasi ini).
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
- **Riwayat transaksi** dan **laporan harian** — omzet, jumlah
  transaksi, tunai vs QRIS vs kartu, produk terlaris, stok menipis.
- **Export CSV** — laporan harian, riwayat transaksi (satu baris per
  item), dan katalog produk; file produk hasil export bisa diedit di
  Excel lalu di-import lagi (format sama persis).
- **Data demo** 10 produk warung supaya bisa langsung dicoba.
- **Offline total** — server lokal, database SQLite satu file, mudah
  di-backup (copy file-nya).

## Cara menjalankan

Butuh Python 3.9+ saja.

```bash
python3 kasir.py            # http://127.0.0.1:8765
python3 kasir.py --port 9000 --db toko-saya.db
```

Buka alamatnya di browser HP/tablet/PC di jaringan yang sama
(ganti `127.0.0.1` dengan IP komputer kasir bila perlu mengubah bind
address di kode).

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

## Export laporan & data (CSV)

- Tab **Laporan**: tombol export laporan hari ini + riwayat transaksi.
- Tab **Riwayat**: export riwayat transaksi (satu baris per item:
  waktu, metode, produk, harga, qty, total, dibayar, kembalian).
- Tab **Produk & Stok**: export katalog produk — edit di Excel/Google
  Sheets, lalu import lagi lewat tombol import di tab yang sama.

Lewat API: `GET /api/export/laporan.csv` (opsional `?tanggal=YYYY-MM-DD`),
`GET /api/export/riwayat.csv`, `GET /api/export/produk.csv`. File CSV
memakai BOM UTF-8 supaya Excel membaca huruf Indonesia dengan benar.

## Tes

```bash
python3 -m unittest discover -s tests -v
```

23 tes: logika total/diskon/pajak/kembalian, checkout memotong stok,
penolakan stok tidak cukup, CRUD produk, laporan harian, riwayat,
import CSV (parsing harga/header, duplikat SKU/barcode, baris invalid),
dan export CSV (round-trip produk export→import, riwayat per item,
laporan, detail transaksi untuk cetak ulang struk).

## Roadmap

- Shift kasir + modal awal + Z-report (selisih kas per kasir)
- ~~Import produk CSV~~ (selesai — upload/tempel CSV di halaman Produk)
- ~~Export produk/laporan/riwayat CSV~~ (selesai — tombol unduh di tiap tab)
- ~~Cetak struk thermal 58/80mm~~ (selesai lewat dialog print browser)
- Cetak struk ESC/POS langsung ke printer thermal Bluetooth/USB
  (senyap, tanpa dialog, auto-cutter)
- Multi-user dengan role (owner vs kasir) + PIN
- Split payment dan kasbon pelanggan
- Barcode scanner kamera (HP)

## Lisensi

MIT — lihat [LICENSE](LICENSE).
