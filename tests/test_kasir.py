import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kasir import (DB, export_laporan_csv, export_laporan_html,
                   export_produk_csv, export_riwayat_csv, hitung_total,
                   hitung_kembalian, parse_csv_produk, parse_harga, rupiah,
                   teks_struk, validasi_qris_gambar)


class TestLogika(unittest.TestCase):
    def test_total_tanpa_diskon_pajak(self):
        t = hitung_total([{"harga": 2000, "qty": 3}, {"harga": 6000, "qty": 1}])
        self.assertEqual(t["subtotal"], 12000)
        self.assertEqual(t["total"], 12000)

    def test_diskon_dan_pajak(self):
        t = hitung_total([{"harga": 100000, "qty": 1}], diskon_persen=10, pajak_persen=11)
        self.assertEqual(t["diskon"], 10000)
        self.assertEqual(t["pajak"], 9900)
        self.assertEqual(t["total"], 99900)

    def test_kembalian(self):
        self.assertEqual(hitung_kembalian(27000, 50000), 23000)
        with self.assertRaises(ValueError):
            hitung_kembalian(27000, 20000)

    def test_rupiah(self):
        self.assertEqual(rupiah(1500000), "Rp1.500.000")


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_seed_demo_dan_cari(self):
        self.assertGreaterEqual(len(self.db.produk_list()), 10)
        hasil = self.db.produk_list("kopi")
        self.assertEqual(hasil[0]["nama"], "Kopi Sachet")
        self.assertEqual(self.db.produk_list("8992001")[0]["sku"], "MIE-001")

    def test_checkout_tunai_potong_stok(self):
        kopi = self.db.produk_list("kopi")[0]
        r = self.db.checkout([{"produk_id": kopi["id"], "qty": 2}],
                             "tunai", dibayar=10000)
        self.assertEqual(r["total"], 4000)
        self.assertEqual(r["kembalian"], 6000)
        sesudah = self.db.produk_list("kopi")[0]
        self.assertEqual(sesudah["stok"], kopi["stok"] - 2)

    def test_checkout_qris_tanpa_kembalian(self):
        teh = self.db.produk_list("teh botol")[0]
        r = self.db.checkout([{"produk_id": teh["id"], "qty": 1}], "qris", dibayar=0)
        self.assertEqual(r["total"], 6000)
        self.assertEqual(r["kembalian"], 0)
        self.assertEqual(r["dibayar"], 6000)

    def test_stok_tidak_cukup_ditolak(self):
        roti = self.db.produk_list("roti")[0]
        self.assertEqual(roti["stok"], 0)
        with self.assertRaises(ValueError):
            self.db.checkout([{"produk_id": roti["id"], "qty": 1}], "tunai", 50000)

    def test_keranjang_kosong_ditolak(self):
        with self.assertRaises(ValueError):
            self.db.checkout([], "tunai", 10000)

    def test_produk_crud(self):
        pid = self.db.produk_simpan({"nama": "Permen", "sku": "PRM-1",
                                     "harga": 500, "stok": 100})
        self.assertEqual(self.db.produk_list("permen")[0]["id"], pid)
        self.db.produk_simpan({"id": pid, "nama": "Permen", "sku": "PRM-1",
                               "harga": 1000, "stok": 90})
        self.assertEqual(self.db.produk_list("permen")[0]["harga"], 1000)
        self.db.produk_hapus(pid)
        self.assertEqual(self.db.produk_list("permen"), [])

    def test_laporan_harian(self):
        kopi = self.db.produk_list("kopi")[0]
        self.db.checkout([{"produk_id": kopi["id"], "qty": 3}], "tunai", 10000)
        self.db.checkout([{"produk_id": kopi["id"], "qty": 1}], "qris", 0)
        lap = self.db.laporan_harian()
        self.assertEqual(lap["transaksi"], 2)
        self.assertEqual(lap["omzet"], 8000)
        self.assertEqual(lap["per_metode"]["tunai"], 6000)
        self.assertEqual(lap["per_metode"]["qris"], 2000)
        self.assertEqual(lap["terlaris"][0]["nama"], "Kopi Sachet")
        self.assertEqual(lap["terlaris"][0]["qty"], 4)
        nama_menipis = [p["nama"] for p in lap["stok_menipis"]]
        self.assertIn("Roti Tawar", nama_menipis)

    def test_riwayat(self):
        kopi = self.db.produk_list("kopi")[0]
        self.db.checkout([{"produk_id": kopi["id"], "qty": 1}], "tunai", 5000)
        r = self.db.riwayat()
        self.assertEqual(len(r), 1)
        self.assertEqual(r[0]["items"][0]["nama"], "Kopi Sachet")


class TestImportCSV(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_parse_harga_format_warung(self):
        self.assertEqual(parse_harga("15000"), 15000)
        self.assertEqual(parse_harga("15.000"), 15000)
        self.assertEqual(parse_harga("Rp15.000"), 15000)
        self.assertEqual(parse_harga("Rp 1.500.000"), 1500000)
        self.assertEqual(parse_harga("15.000,00"), 15000)
        for jelek in ("", "abc", "-5000", "15.00.0"):
            with self.assertRaises(ValueError):
                parse_harga(jelek)

    def test_parse_header_inggris_titik_koma(self):
        valid, salah = parse_csv_produk(
            "name;sku;price;stock\nPermen Karet;PRM-9;Rp1.500;30\n")
        self.assertEqual(salah, [])
        self.assertEqual(valid[0]["nama"], "Permen Karet")
        self.assertEqual(valid[0]["harga"], 1500)
        self.assertEqual(valid[0]["stok"], 30)

    def test_header_wajib_hilang_ditolak(self):
        with self.assertRaises(ValueError):
            parse_csv_produk("sku,stok\nABC,3\n")
        with self.assertRaises(ValueError):
            parse_csv_produk("")

    def test_import_baru(self):
        h = self.db.import_produk_csv(
            "nama,sku,barcode,harga,stok,kategori\n"
            "Minyak Goreng 1L,MYK-001,8992005,18.500,12,Sembako\n")
        self.assertEqual((h["masuk"], h["baru"], h["dilewati"]), (1, 1, 0))
        p = self.db.produk_list("minyak")[0]
        self.assertEqual((p["harga"], p["stok"], p["kategori"]),
                         (18500, 12, "Sembako"))

    def test_duplikat_sku_update_bukan_dobel(self):
        # KOP-001 sudah ada di data demo (harga 2000, stok 48).
        sebelum = len(self.db.produk_list())
        h = self.db.import_produk_csv(
            "nama;sku;harga;stok\nKopi Sachet;KOP-001;Rp2.500;100\n")
        self.assertEqual((h["baru"], h["diperbarui"]), (0, 1))
        self.assertEqual(len(self.db.produk_list()), sebelum)
        kopi = self.db.produk_list("kopi sachet")[0]
        self.assertEqual((kopi["harga"], kopi["stok"]), (2500, 100))
        # Kolom kategori tidak ada di CSV: kategori lama tidak tertimpa.
        self.assertEqual(kopi["kategori"], "Minuman")

    def test_duplikat_barcode_dan_dalam_file(self):
        h = self.db.import_produk_csv(
            "nama,barcode,harga,stok\n"
            "Teh Botol 450ml,8991002,7000,10\n"   # barcode demo -> update
            "Produk Baru,111,1000,1\n"
            "Produk Baru,111,1500,5\n")           # duplikat di file sama
        self.assertEqual((h["baru"], h["diperbarui"]), (1, 2))
        self.assertEqual(self.db.produk_list("teh botol")[0]["harga"], 7000)
        baru = self.db.produk_list("produk baru")
        self.assertEqual(len(baru), 1)
        self.assertEqual((baru[0]["harga"], baru[0]["stok"]), (1500, 5))

    def test_baris_invalid_dilewati_dengan_laporan(self):
        h = self.db.import_produk_csv(
            "nama,harga,stok\n"
            "Bagus,1000,3\n"
            ",2000,3\n"          # nama kosong
            "Harga Aneh,abc,3\n"  # harga tidak valid
            "Stok Minus,1000,-2\n")
        self.assertEqual((h["masuk"], h["dilewati"]), (1, 3))
        self.assertEqual([k["baris"] for k in h["kesalahan"]], [3, 4, 5])
        self.assertIn("nama kosong", h["kesalahan"][0]["alasan"])
        self.assertEqual(len(self.db.produk_list("bagus")), 1)


class TestExportCSV(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_export_produk_round_trip_import(self):
        teks = export_produk_csv(self.db.produk_list())
        self.assertTrue(teks.startswith("nama,sku,barcode,harga,stok"))
        # Export lalu import ke database kosong: katalog kembali utuh.
        tmp2 = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp2.close()
        os.unlink(tmp2.name)
        try:
            db2 = DB(tmp2.name)
            for p in db2.produk_list():
                db2.produk_hapus(p["id"])
            h = db2.import_produk_csv(teks)
            self.assertEqual(h["dilewati"], 0)
            self.assertEqual(len(db2.produk_list()),
                             len(self.db.produk_list()))
            kopi = db2.produk_list("kopi sachet")[0]
            self.assertEqual((kopi["harga"], kopi["stok"], kopi["sku"]),
                             (2000, 48, "KOP-001"))
        finally:
            os.unlink(tmp2.name)

    def test_export_riwayat_satu_baris_per_item(self):
        kopi = self.db.produk_list("kopi")[0]
        mie = self.db.produk_list("mie instan")[0]
        self.db.checkout([{"produk_id": kopi["id"], "qty": 2},
                          {"produk_id": mie["id"], "qty": 1}],
                         "tunai", dibayar=20000)
        baris = export_riwayat_csv(self.db.riwayat()).strip().splitlines()
        self.assertEqual(len(baris), 3)  # header + 2 item
        self.assertIn("transaksi_id,waktu,metode,produk", baris[0])
        self.assertIn("Kopi Sachet,2000,2,4000", baris[1])
        self.assertIn(",7500,20000,12500", baris[1])  # total,dibayar,kembalian

    def test_export_laporan(self):
        kopi = self.db.produk_list("kopi")[0]
        self.db.checkout([{"produk_id": kopi["id"], "qty": 3}], "qris", 0)
        teks = export_laporan_csv(self.db.laporan_harian())
        self.assertIn("ringkasan,omzet,6000", teks)
        self.assertIn("per_metode,qris,6000", teks)
        self.assertIn("terlaris,1. Kopi Sachet,6000,3 pcs", teks)
        self.assertIn("stok_menipis,Roti Tawar,0", teks)

    def test_transaksi_detail_untuk_cetak_ulang(self):
        kopi = self.db.produk_list("kopi")[0]
        r = self.db.checkout([{"produk_id": kopi["id"], "qty": 1}],
                             "tunai", dibayar=5000)
        d = self.db.transaksi_detail(r["id"])
        self.assertEqual(d["total"], 2000)
        self.assertEqual(d["kembalian"], 3000)
        self.assertEqual(d["items"][0]["nama"], "Kopi Sachet")
        self.assertIsNone(self.db.transaksi_detail(99999))


class TestPengaturanToko(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_bawaan_dan_simpan_persisten(self):
        p = self.db.pengaturan()
        self.assertEqual(p["nama_toko"], "Warung Saya")
        self.assertEqual(p["qris_gambar"], "")
        self.db.pengaturan_simpan({
            "nama_toko": "Warung Bu Sari", "alamat": "Jl. Melati No. 8",
            "telepon": "0812-3456-7890",
            "catatan_struk": "Ditunggu lagi ya!"})
        # Buka ulang database: pengaturan tetap ada (persisten di SQLite).
        db2 = DB(self.tmp.name)
        p2 = db2.pengaturan()
        self.assertEqual(p2["nama_toko"], "Warung Bu Sari")
        self.assertEqual(p2["alamat"], "Jl. Melati No. 8")
        self.assertEqual(p2["telepon"], "0812-3456-7890")
        self.assertEqual(p2["catatan_struk"], "Ditunggu lagi ya!")

    def test_simpan_sebagian_tidak_menimpa_yang_lain(self):
        self.db.pengaturan_simpan({"nama_toko": "Toko A",
                                   "alamat": "Jl. Kenanga"})
        self.db.pengaturan_simpan({"telepon": "0857-0000"})
        p = self.db.pengaturan()
        self.assertEqual((p["nama_toko"], p["alamat"], p["telepon"]),
                         ("Toko A", "Jl. Kenanga", "0857-0000"))
        with self.assertRaises(ValueError):
            self.db.pengaturan_simpan({"nama_toko": "  "})

    def test_qris_gambar_validasi(self):
        png = "data:image/png;base64,iVBORw0KGgo="
        self.assertEqual(validasi_qris_gambar(png), png)
        self.assertEqual(validasi_qris_gambar(""), "")
        for jahat in ("https://contoh.com/qr.png",
                      "data:text/html;base64,PHNjcmlwdD4=",
                      "data:image/svg+xml;base64,PHN2Zz4="):
            with self.assertRaises(ValueError):
                validasi_qris_gambar(jahat)
        with self.assertRaises(ValueError):  # terlalu besar
            validasi_qris_gambar("data:image/png;base64," + "A" * 3_000_001)
        self.db.pengaturan_simpan({"qris_gambar": png})
        self.assertEqual(self.db.pengaturan()["qris_gambar"], png)
        self.db.pengaturan_simpan({"qris_gambar": ""})  # hapus
        self.assertEqual(self.db.pengaturan()["qris_gambar"], "")

    def test_struk_memuat_identitas_toko(self):
        self.db.pengaturan_simpan({
            "nama_toko": "Warung Bu Sari", "alamat": "Jl. Melati No. 8",
            "telepon": "0812-3456-7890",
            "catatan_struk": "Ditunggu lagi ya!"})
        kopi = self.db.produk_list("kopi")[0]
        r = self.db.checkout([{"produk_id": kopi["id"], "qty": 2}],
                             "qris", 0)
        self.assertEqual(r["toko"]["nama_toko"], "Warung Bu Sari")
        self.assertNotIn("qris_gambar", r["toko"])
        teks = teks_struk(r, r["toko"])
        for wajib in ("Warung Bu Sari", "Jl. Melati No. 8",
                      "0812-3456-7890", "Kopi Sachet", "Rp4.000",
                      "Ditunggu lagi ya!"):
            self.assertIn(wajib, teks)
        d = self.db.transaksi_detail(r["id"])  # cetak ulang dari riwayat
        self.assertEqual(d["toko"]["nama_toko"], "Warung Bu Sari")


class TestLaporanRiwayatHapus(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)
        self.kopi = self.db.produk_list("kopi")[0]
        # Transaksi hari ini + dua hari lalu (waktu digeser manual).
        import sqlite3
        r1 = self.db.checkout([{"produk_id": self.kopi["id"], "qty": 2}],
                              "tunai", dibayar=10000)          # 4000
        r2 = self.db.checkout([{"produk_id": self.kopi["id"], "qty": 1}],
                              "qris", 0)                        # 2000, lama
        self.r1, self.r2 = r1, r2
        from datetime import date, timedelta
        self.hari_ini = date.today().isoformat()
        self.lama = (date.today() - timedelta(days=2)).isoformat()
        with sqlite3.connect(self.tmp.name) as c:
            c.execute("UPDATE transaksi SET waktu=? WHERE id=?",
                      (self.lama + "T09:00:00", r2["id"]))

    def tearDown(self):
        os.unlink(self.tmp.name)

    def test_laporan_rentang_agregasi(self):
        lap = self.db.laporan(self.lama, self.hari_ini)
        self.assertEqual((lap["transaksi"], lap["omzet"]), (2, 6000))
        self.assertEqual(lap["item_terjual"], 3)
        self.assertEqual(lap["rata_rata"], 3000)
        self.assertEqual(lap["per_metode"], {"tunai": 4000, "qris": 2000})
        self.assertEqual(len(lap["per_hari"]), 2)
        hanya_lama = self.db.laporan(self.lama, self.lama)
        self.assertEqual((hanya_lama["transaksi"], hanya_lama["omzet"]),
                         (1, 2000))
        with self.assertRaises(ValueError):  # rentang terbalik
            self.db.laporan(self.hari_ini, self.lama)
        with self.assertRaises(ValueError):  # format salah
            self.db.laporan("14-12-2026", self.hari_ini)

    def test_riwayat_filter_tanggal_dan_cari(self):
        self.assertEqual(len(self.db.riwayat()), 2)  # semua, bukan cuma hari ini
        lama = self.db.riwayat(dari=self.lama, sampai=self.lama)
        self.assertEqual([t["id"] for t in lama], [self.r2["id"]])
        self.assertEqual(len(self.db.riwayat(q="kopi")), 2)
        self.assertEqual(len(self.db.riwayat(q="qris")), 1)
        self.assertEqual(len(self.db.riwayat(q=str(self.r1["id"]))), 1)
        self.assertEqual(self.db.riwayat(q="tidak-ada"), [])

    def test_hapus_satu_transaksi_stok_kembali(self):
        stok_sebelum = self.db.produk_list("kopi")[0]["stok"]
        h = self.db.transaksi_hapus(self.r1["id"])
        self.assertEqual(h["dihapus"], 1)
        self.assertTrue(h["stok_dikembalikan"])
        self.assertEqual(self.db.produk_list("kopi")[0]["stok"],
                         stok_sebelum + 2)
        lap = self.db.laporan(self.lama, self.hari_ini)
        self.assertEqual((lap["transaksi"], lap["omzet"]), (1, 2000))
        with self.assertRaises(ValueError):
            self.db.transaksi_hapus(99999)

    def test_hapus_rentang_tanpa_stok_produk_pengaturan_utuh(self):
        self.db.pengaturan_simpan({"nama_toko": "Warung Uji"})
        stok_sebelum = self.db.produk_list("kopi")[0]["stok"]
        h = self.db.riwayat_hapus_rentang(self.lama, self.lama)
        self.assertEqual(h["dihapus"], 1)
        self.assertFalse(h["stok_dikembalikan"])
        self.assertEqual(self.db.produk_list("kopi")[0]["stok"], stok_sebelum)
        self.assertGreaterEqual(len(self.db.produk_list()), 10)
        self.assertEqual(self.db.pengaturan()["nama_toko"], "Warung Uji")
        self.assertEqual(len(self.db.riwayat()), 1)

    def test_bersihkan_semua_dengan_stok_opsional(self):
        stok_sebelum = self.db.produk_list("kopi")[0]["stok"]
        h = self.db.riwayat_bersihkan_semua(kembalikan_stok=True)
        self.assertEqual(h["dihapus"], 2)
        self.assertEqual(self.db.riwayat(), [])
        self.assertEqual(self.db.produk_list("kopi")[0]["stok"],
                         stok_sebelum + 3)
        self.assertEqual(self.db.laporan()["transaksi"], 0)

    def test_unduhan_laporan_csv_terstruktur_dan_html(self):
        self.db.pengaturan_simpan({"nama_toko": "Warung Uji",
                                   "alamat": "Jl. Melati"})
        lap = self.db.laporan(self.lama, self.hari_ini)
        rw = self.db.riwayat(dari=self.lama, sampai=self.hari_ini)
        teks = export_laporan_csv(lap, rw, self.db.pengaturan())
        for wajib in ("judul,toko,Warung Uji",
                      f"judul,periode_dari,{self.lama}",
                      "ringkasan,omzet,6000",          # angka polos
                      "ringkasan,rata_rata_per_transaksi,3000",
                      "per_metode,tunai,4000,1 transaksi",
                      "terlaris,1. Kopi Sachet,6000,3 pcs",
                      f"per_hari,{self.lama},2000,1 transaksi",
                      "transaksi,#"):
            self.assertIn(wajib, teks)
        self.assertNotIn("Rp6.000", teks)  # bukan teks rupiah di CSV
        html = export_laporan_html(lap, rw, self.db.pengaturan())
        for wajib in ("Warung Uji", "Laporan Penjualan", "Rp6.000",
                      "Per metode bayar", "Daftar transaksi", "Kopi Sachet"):
            self.assertIn(wajib, html)


if __name__ == "__main__":
    unittest.main()
