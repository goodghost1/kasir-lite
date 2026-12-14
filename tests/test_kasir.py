import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kasir import DB, hitung_total, hitung_kembalian, rupiah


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


if __name__ == "__main__":
    unittest.main()
