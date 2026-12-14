# Riset: aplikasi kasir/POS yang bagus untuk UMKM Indonesia

Catatan riset sebelum membangun kasir-lite (14 Des 2026). Sumber di bawah.

## Temuan utama

1. **Offline-first itu wajib, bukan fitur tambahan.** POS UMKM Indonesia
   (Lapak+, Bisakasir, ASABOS, Warungkas) dan POS open-source (NodeDR,
   FloCafe, Posnic) semuanya menekankan kasir tetap jalan saat internet
   putus, data lokal, sinkron belakangan. Untuk warung/toko kecil, data
   lokal di SQLite sudah cukup dan tidak butuh cloud.
2. **Checkout harus hitungan detik.** Scan barcode atau ketuk produk,
   bayar tunai/QRIS/e-wallet, kembalian otomatis tanpa kalkulator.
   UX riset: target sentuh besar (min. 44–56px), total selalu terlihat
   (sticky), sedikit pilihan di layar (Hick's Law), alur linear
   tambah item → total → bayar → selesai, shortcut keyboard untuk kasir
   yang pakai PC.
3. **Pembayaran Indonesia = tunai + QRIS.** Hampir semua POS lokal
   menonjolkan QRIS (statis milik toko atau dinamis per transaksi),
   sebagian split payment dan kasbon. Integrasi gateway itu urusan
   belakangan; mencatat metode bayar saja sudah berguna untuk laporan
   tunai vs QRIS.
4. **Stok terpotong otomatis + peringatan menipis.** Ini pembeda kasir
   serius dari sekadar kalkulator: stok berkurang tiap transaksi,
   notifikasi stok rendah, kartu stok/riwayat pergerakan, stock opname.
   Warungkas menandai sisa stok dengan warna (merah habis, kuning
   menipis) — pola yang kami tiru.
5. **Laporan harian yang menjawab pertanyaan owner:** omzet hari ini,
   jumlah transaksi, produk terlaris, tunai vs QRIS, selisih kas per
   shift (Z-report). Ekspor Excel/PDF umum di paket berbayar.
6. **Struk thermal** (Bluetooth/USB, 58/80mm) adalah ekspektasi dasar;
   struk digital/WhatsApp mulai umum.
7. **Fitur lanjutan** (bukan MVP): multi-cabang, shift kasir + modal
   awal, resep/HPP untuk F&B, meja + KDS untuk resto, loyalty/member,
   akuntansi SAK EMKM, pajak PPN/PB1, import produk Excel, multi-user
   dengan role, kasbon/piutang.

## Jebakan umum

- Layar kasir penuh menu/dashboard — kasir butuh permukaan kerja, bukan
  laporan. Hierarki: item, total, bayar.
- Memaksa online/cloud untuk transaksi dasar.
- Input produk satu-satu tanpa import untuk toko dengan ratusan SKU.
- Stok boleh minus tanpa peringatan, atau sebaliknya kasir terblokir
  total saat stok data tidak akurat — perlu peringatan yang jelas,
  bukan jalan buntu.
- Tidak ada jalan keluar saat barcode tidak terbaca: pencarian nama/SKU
  harus jadi warga kelas satu.

## Keputusan scope kasir-lite (MVP)

Masuk: katalog produk + cari nama/SKU/barcode, keranjang, qty,
diskon %, pajak % opsional, bayar tunai/QRIS/kartu (label metode),
kembalian otomatis, stok terpotong + peringatan stok menipis/habis,
struk printable, riwayat transaksi, laporan harian (omzet, transaksi,
tunai vs QRIS, produk terlaris), data demo, offline total (lokal).
Roadmap: shift kasir/Z-report, import CSV, printer thermal ESC/POS,
multi-user role, kasbon, split payment, backup/export.

## Sumber

- Lapak+ — https://lapakplus.com/
- Bisakasir — https://bisakasir.id/
- ASABOS POS — https://pos.asabos.com/
- Warungkas — https://warungkas.my.id/
- ERPOSYS Lite — https://erposys-lite.antasi.id/lite
- NodeDR POS (open source) — https://pos.nodedr.com/
- FloCafe (open source) — https://github.com/FreeOpenSourcePOS/FloCafe
- Posnic POS (open source) — https://github.com/Posnic/POS
- Klat Kasir — https://klat.asia/klatkasir.html
- POS UX: https://www.uspayrun.com/the-psychology-of-checkout-how-pos-design-increases-sales/
- POS UX: https://vimal.design/case-studies/propello-pos.html
