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
- **Struk printable** — format sempit siap cetak dari browser
  (printer thermal 58/80mm lewat dialog print).
- **Riwayat transaksi** dan **laporan harian** — omzet, jumlah
  transaksi, tunai vs QRIS vs kartu, produk terlaris, stok menipis.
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

## Tes

```bash
python3 -m unittest discover -s tests -v
```

12 tes: logika total/diskon/pajak/kembalian, checkout memotong stok,
penolakan stok tidak cukup, CRUD produk, laporan harian, riwayat.

## Roadmap

- Shift kasir + modal awal + Z-report (selisih kas per kasir)
- Import/export produk CSV (untuk ratusan SKU)
- Cetak struk ESC/POS langsung ke printer thermal Bluetooth/USB
- Multi-user dengan role (owner vs kasir) + PIN
- Split payment dan kasbon pelanggan
- Backup/export laporan CSV
- Barcode scanner kamera (HP)

## Lisensi

MIT — lihat [LICENSE](LICENSE).
