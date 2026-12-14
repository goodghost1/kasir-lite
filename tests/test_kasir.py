import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kasir import (DB, SesiPIN, buat_handler, buat_parser, buat_qr_matrix,
                   crc16_ccitt, export_laporan_csv,
                   export_laporan_html, export_produk_csv,
                   export_riwayat_csv, hitung_total, hitung_kembalian,
                   info_payload_qris, parse_csv_produk, parse_harga,
                   parse_payload_qris, qr_ke_svg, qris_dinamis, rupiah,
                   teks_struk, validasi_qris_gambar,
                   validasi_qris_payload)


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



def _tlv(tag, nilai):
    return f"{tag}{len(nilai):02d}{nilai}"


def _payload_statis(tambahan_tag=""):
    """Payload QRIS statis sintetis (merchant fiktif) dengan CRC benar."""
    merchant = (_tlv("00", "ID.CO.QRIS.WWW")
                + _tlv("01", "936009153123456789")
                + _tlv("02", "12345678901234567890")
                + _tlv("03", "UMI"))
    badan = (_tlv("00", "01") + _tlv("01", "11") + _tlv("26", merchant)
             + _tlv("52", "5411") + _tlv("53", "360") + tambahan_tag
             + _tlv("58", "ID") + _tlv("59", "WARUNG BU SARI")
             + _tlv("60", "JAKARTA SELATAN") + _tlv("61", "10110")
             + "6304")
    return badan + f"{crc16_ccitt(badan):04X}"


class TestPayloadQRIS(unittest.TestCase):
    def test_crc16_vektor_dikenal(self):
        # Vektor uji standar CRC-16/CCITT-FALSE.
        self.assertEqual(crc16_ccitt("123456789"), 0x29B1)
        self.assertEqual(crc16_ccitt(b"123456789"), 0x29B1)
        self.assertEqual(crc16_ccitt(""), 0xFFFF)

    def test_validasi_payload_bagus_dan_kosong(self):
        p = _payload_statis()
        self.assertEqual(validasi_qris_payload(p), p)
        self.assertEqual(validasi_qris_payload("  " + p + "\n"), p)
        self.assertEqual(validasi_qris_payload(""), "")   # kosong = hapus
        self.assertEqual(validasi_qris_payload(None), "")

    def test_validasi_tolak_crc_salah_dan_bukan_qris(self):
        p = _payload_statis()
        rusak = p[:-1] + ("0" if p[-1] != "0" else "1")
        with self.assertRaises(ValueError):   # CRC tidak cocok
            validasi_qris_payload(rusak)
        with self.assertRaises(ValueError):   # bukan EMV sama sekali
            validasi_qris_payload("https://contoh.id/bayar")
        with self.assertRaises(ValueError):   # terpotong
            validasi_qris_payload(p[:60])
        # CRC benar tapi tanpa template merchant (tag 26-51): bukan QRIS.
        badan = _tlv("00", "01") + _tlv("53", "360") + "6304"
        with self.assertRaises(ValueError):
            validasi_qris_payload(badan + f"{crc16_ccitt(badan):04X}")
        # Tag 00 bukan "01".
        badan = _tlv("00", "02") + _tlv("26", _tlv("00", "ID.CO.QRIS.WWW")) \
            + "6304"
        with self.assertRaises(ValueError):
            validasi_qris_payload(badan + f"{crc16_ccitt(badan):04X}")

    def test_info_merchant_dari_payload(self):
        info = info_payload_qris(_payload_statis())
        self.assertEqual(info["nama_merchant"], "WARUNG BU SARI")
        self.assertEqual(info["kota"], "JAKARTA SELATAN")

    def test_konversi_dinamis_nominal_tertanam(self):
        dinamis = qris_dinamis(_payload_statis(), 27000)
        tags = dict(parse_payload_qris(dinamis))
        self.assertEqual(tags["01"], "12")        # point of initiation
        self.assertEqual(tags["54"], "27000")     # nominal tanpa desimal
        self.assertEqual(tags["59"], "WARUNG BU SARI")
        # Hasil konversi sendiri lolos validasi (CRC baru benar).
        self.assertEqual(validasi_qris_payload(dinamis), dinamis)
        # Tag 54 disisipkan sebelum tag 58 (urutan EMV lazim).
        urutan = [t for t, _ in parse_payload_qris(dinamis)]
        self.assertLess(urutan.index("54"), urutan.index("58"))

    def test_konversi_buang_tip_dan_ganti_nominal_lama(self):
        # Payload yang sudah dinamis + ada tag tip: konversi ulang
        # mengganti nominal (bukan dobel) dan membuang 55/56/57.
        awal = _payload_statis(_tlv("54", "1000") + _tlv("55", "01")
                               + _tlv("56", "500") + _tlv("57", "5"))
        dinamis = qris_dinamis(awal, 45000)
        daftar = parse_payload_qris(dinamis)
        tags = dict(daftar)
        self.assertEqual(tags["54"], "45000")
        self.assertEqual([t for t, _ in daftar].count("54"), 1)
        for tip in ("55", "56", "57"):
            self.assertNotIn(tip, tags)
        self.assertEqual(validasi_qris_payload(dinamis), dinamis)

    def test_konversi_nominal_tidak_valid(self):
        p = _payload_statis()
        for jelek in (0, -1000, 27.5, "27000", True, None):
            with self.assertRaises(ValueError):
                qris_dinamis(p, jelek)
        with self.assertRaises(ValueError):   # payload rusak ikut ditolak
            qris_dinamis("bukan payload", 1000)

    def test_payload_tersimpan_di_pengaturan(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        os.unlink(tmp.name)
        try:
            db = DB(tmp.name)
            self.assertEqual(db.pengaturan()["qris_payload"], "")
            p = _payload_statis()
            hasil = db.pengaturan_simpan({"qris_payload": p})
            self.assertEqual(hasil["qris_payload"], p)
            self.assertEqual(hasil["qris_merchant_nama"], "WARUNG BU SARI")
            self.assertEqual(hasil["qris_merchant_kota"],
                             "JAKARTA SELATAN")
            with self.assertRaises(ValueError):
                db.pengaturan_simpan({"qris_payload": p[:-4] + "0000"})
            # Payload tidak ikut ke data struk.
            kopi = db.produk_list("kopi")[0]
            r = db.checkout([{"produk_id": kopi["id"], "qty": 1}],
                            "qris", 0)
            self.assertNotIn("qris_payload", r["toko"])
            db.pengaturan_simpan({"qris_payload": ""})   # hapus
            self.assertEqual(db.pengaturan()["qris_payload"], "")
            self.assertEqual(db.pengaturan()["qris_merchant_nama"], "")
        finally:
            os.unlink(tmp.name)


class TestEncoderQR(unittest.TestCase):
    # Matriks acuan "HELLO" (versi 1, level M, mode byte). Diverifikasi
    # di luar test suite: dirender ke PNG lalu di-decode zxing-cpp kembali
    # ke "HELLO" persis; payload QRIS 162-302 karakter dan satu payload
    # per versi 1-20 juga lolos decode yang sama, dan matriks kapasitas
    # penuh versi 4-20 identik dengan segno (mode byte, level M).
    HELLO = [
            "111111101101001111111",
            "100000100110101000001",
            "101110100111101011101",
            "101110101001001011101",
            "101110101000101011101",
            "100000101011001000001",
            "111111101010101111111",
            "000000001111100000000",
            "100010111111011111001",
            "000111001011100101111",
            "101100101011001110010",
            "111001000100011010000",
            "001011100100111000110",
            "000000001110111001011",
            "111111101100110001010",
            "100000100001100100010",
            "101110101001001110101",
            "101110100001100001011",
            "101110100111001111000",
            "100000100100011000000",
            "111111101000111110101",
    ]

    def test_matriks_acuan_hello(self):
        m = buat_qr_matrix("HELLO")
        self.assertEqual(["".join("1" if c else "0" for c in baris)
                          for baris in m], self.HELLO)

    def test_ukuran_versi_dan_format_bit(self):
        # (panjang teks, ukuran matriks) = versi 1, 9, 13, 20 level M.
        for panjang, ukuran in ((5, 21), (162, 53), (302, 69), (666, 97)):
            m = buat_qr_matrix("A" * panjang)
            self.assertEqual(len(m), ukuran)
            self.assertTrue(all(len(baris) == ukuran for baris in m))
        m = buat_qr_matrix(qris_dinamis(_payload_statis(), 27000))
        ukuran = len(m)
        # Baca 15 bit format dari salinan pertama; harus salah satu dari
        # 8 nilai format level M yang sah, dan salinan kedua sama.
        bit = [m[i][8] for i in range(6)] + [m[7][8], m[8][8], m[8][7]] \
            + [m[8][14 - i] for i in range(9, 15)]
        teks_bit = "".join("1" if b else "0" for b in reversed(bit))
        sah = {"101010000010010", "101000100100101", "101111001111100",
               "101101101001011", "100010111111001", "100000011001110",
               "100111110010111", "100101010100000"}
        self.assertIn(teks_bit, sah)
        bit2 = [m[8][ukuran - 1 - i] for i in range(8)] \
            + [m[ukuran - 15 + i][8] for i in range(8, 15)]
        self.assertEqual(bit, bit2)
        self.assertTrue(m[ukuran - 8][8])   # modul gelap tetap
        # Pola finder pojok kiri atas utuh.
        self.assertTrue(all(m[0][x] for x in range(7)))
        self.assertTrue(m[3][3] and not m[1][1])

    def test_hash_matriks_kapasitas_penuh(self):
        # "A"*62 = kapasitas penuh versi 4-M; hash ini dari matriks yang
        # terverifikasi identik dengan segno + ter-decode zxing-cpp.
        import hashlib
        m = buat_qr_matrix("A" * 62)
        ringkas = hashlib.sha256(
            "".join("1" if c else "0" for baris in m for c in baris)
            .encode()).hexdigest()
        self.assertEqual(
            ringkas,
            "3f87b681aacf98f99a510cf11a551d8729f099a07d362dd990bff0920086330b")

    def test_svg_dan_terlalu_panjang(self):
        svg = qr_ke_svg(qris_dinamis(_payload_statis(), 27000),
                        "QRIS Rp27.000")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn('viewBox="0 0 61 61"', svg)  # versi 9 (53) + quiet 8
        self.assertIn('aria-label="QRIS Rp27.000"', svg)
        with self.assertRaises(ValueError):
            buat_qr_matrix("A" * 700)   # lewat kapasitas versi 20-M


class TestModeLAN(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        self.db = DB(self.tmp.name)

    def tearDown(self):
        for akhiran in ("", "-wal", "-shm"):
            try:
                os.unlink(self.tmp.name + akhiran)
            except OSError:
                pass

    def test_parser_lan_dan_pin(self):
        a = buat_parser().parse_args([])
        self.assertFalse(a.lan)
        a = buat_parser().parse_args(["--lan", "--pin", "123456"])
        self.assertTrue(a.lan)
        self.assertEqual(a.pin, "123456")

    def test_sesi_pin_benar_salah_dan_batas(self):
        s = SesiPIN("123456")
        self.assertEqual(s.login("10.0.0.2", "000000")[0], "salah")
        status, token = s.login("10.0.0.2", "123456")
        self.assertEqual(status, "ok")
        self.assertTrue(s.sah(token))
        s.keluar(token)
        self.assertFalse(s.sah(token))
        for _ in range(SesiPIN.MAKS_GAGAL):
            self.assertEqual(s.login("10.0.0.3", "000000")[0], "salah")
        # Percobaan berikutnya dibatasi, bahkan PIN benar sekalipun.
        self.assertEqual(s.login("10.0.0.3", "123456")[0], "batas")

    def test_http_pin_menghalangi_dan_mengizinkan(self):
        import http.client
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.parse import urlencode
        srv = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            buat_handler(self.db, pin="123456",
                         url_lan="http://192.168.1.10:8765"))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()

        def minta(method, path, body=None, headers=None):
            k = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            k.request(method, path, body=body, headers=headers or {})
            r = k.getresponse()
            data = r.read().decode()
            hasil = (r.status, dict(r.getheaders()), data)
            k.close()
            return hasil

        try:
            status, header, _ = minta("GET", "/")
            self.assertEqual(status, 303)
            self.assertEqual(header["Location"], "/login")
            status, _, _ = minta("GET", "/api/produk")
            self.assertEqual(status, 401)
            status, _, _ = minta(
                "POST", "/login", urlencode({"pin": "000000"}),
                {"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(status, 401)
            status, header, _ = minta(
                "POST", "/login", urlencode({"pin": "123456"}),
                {"Content-Type": "application/x-www-form-urlencoded"})
            self.assertEqual(status, 303)
            cookie = header["Set-Cookie"].split(";")[0]
            self.assertIn("HttpOnly", header["Set-Cookie"])
            status, _, data = minta("GET", "/api/produk",
                                    headers={"Cookie": cookie})
            self.assertEqual(status, 200)
            self.assertIn("Kopi Sachet", data)
            status, _, data = minta("GET", "/connect",
                                    headers={"Cookie": cookie})
            self.assertEqual(status, 200)
            self.assertIn("192.168.1.10:8765", data)
            status, _, _ = minta("POST", "/logout",
                                 headers={"Cookie": cookie})
            self.assertEqual(status, 303)
            status, _, _ = minta("GET", "/api/produk",
                                 headers={"Cookie": cookie})
            self.assertEqual(status, 401)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_checkout_bersamaan_tidak_oversell(self):
        import threading
        pid = self.db.produk_simpan({"nama": "Terakhir", "harga": 1000,
                                     "stok": 5, "stok_min": 1})
        # Dua objek DB = dua "kasir" tanpa lock bersama; yang menjaga
        # hanya transaksi SQLite atomiknya.
        kasir = [DB(self.tmp.name), DB(self.tmp.name)]
        mulai = threading.Barrier(2)
        hasil = []

        def beli(db):
            mulai.wait()
            try:
                db.checkout([{"produk_id": pid, "qty": 5}], "tunai", 5000)
                hasil.append("ok")
            except ValueError:
                hasil.append("ditolak")

        utas = [threading.Thread(target=beli, args=(db,)) for db in kasir]
        for u in utas:
            u.start()
        for u in utas:
            u.join()
        self.assertEqual(sorted(hasil), ["ditolak", "ok"])
        sisa = [p for p in self.db.produk_list("Terakhir")][0]["stok"]
        self.assertEqual(sisa, 0)
        self.assertEqual(len(self.db.riwayat()), 1)

    def test_baris_duplikat_tidak_oversell(self):
        pid = self.db.produk_simpan({"nama": "Duplikat", "harga": 1000,
                                     "stok": 5, "stok_min": 1})
        with self.assertRaises(ValueError):
            self.db.checkout([{"produk_id": pid, "qty": 3},
                              {"produk_id": pid, "qty": 3}], "tunai", 10000)
        sisa = [p for p in self.db.produk_list("Duplikat")][0]["stok"]
        self.assertEqual(sisa, 5)


if __name__ == "__main__":
    unittest.main()
