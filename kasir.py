#!/usr/bin/env python3
"""kasir-lite — aplikasi kasir (POS) offline untuk warung & UMKM Indonesia.

Python stdlib saja: http.server + sqlite3. Tanpa dependency, tanpa cloud,
tanpa akun. Jalankan:  python3 kasir.py [--port 8765] [--db kasir.db]
Lalu buka http://127.0.0.1:8765
"""
import argparse
import csv
import io
import json
import os
import re
import sqlite3
import threading
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

# ---------------------------------------------------------------- logika inti

def hitung_total(items, diskon_persen=0, pajak_persen=0):
    """items: [{harga, qty}]. Return dict subtotal/diskon/pajak/total (rupiah int)."""
    subtotal = sum(int(i["harga"]) * int(i["qty"]) for i in items)
    diskon = round(subtotal * float(diskon_persen) / 100)
    dasar = subtotal - diskon
    pajak = round(dasar * float(pajak_persen) / 100)
    return {"subtotal": subtotal, "diskon": diskon, "pajak": pajak,
            "total": dasar + pajak}

def hitung_kembalian(total, dibayar):
    if dibayar < total:
        raise ValueError("Uang dibayar kurang dari total")
    return dibayar - total

def rupiah(n):
    return "Rp" + f"{int(n):,}".replace(",", ".")

# ------------------------------------------------------------ import CSV

_HEADER_CSV = {
    "nama": "nama", "name": "nama", "produk": "nama", "product": "nama",
    "nama_produk": "nama", "product_name": "nama",
    "harga": "harga", "price": "harga", "harga_jual": "harga",
    "selling_price": "harga",
    "stok": "stok", "stock": "stok", "qty": "stok", "jumlah": "stok",
    "quantity": "stok",
    "sku": "sku", "kode": "sku", "code": "sku", "kode_produk": "sku",
    "barcode": "barcode", "kode_barcode": "barcode", "ean": "barcode",
    "upc": "barcode",
    "kategori": "kategori", "category": "kategori",
    "stok_min": "stok_min", "stok_minimum": "stok_min",
    "min_stock": "stok_min", "minimum_stock": "stok_min",
}

def _parse_angka(teks):
    """'15000' / '15.000' / 'Rp15.000' / '15.000,00' -> 15000 (int)."""
    if isinstance(teks, (int, float)):
        nilai = float(teks)
    else:
        s = str(teks or "").strip().lower()
        s = re.sub(r"^rp\.?\s*", "", s).replace(" ", "").replace("_", "")
        if not s or not re.fullmatch(r"-?[\d.,]+", s):
            raise ValueError(f"angka tidak valid: {teks!r}")
        negatif = s.startswith("-")
        s = s.lstrip("-")
        if "." in s and "," in s:
            # Pemisah terakhir = desimal bila diikuti 1-2 digit, sisanya ribuan.
            desimal = "." if s.rfind(".") > s.rfind(",") else ","
            ribuan = "," if desimal == "." else "."
            s = s.replace(ribuan, "")
            if len(s.rsplit(desimal, 1)[1]) <= 2:
                s = s.replace(desimal, ".")
            else:
                s = s.replace(desimal, "")
        elif "." in s or "," in s:
            sep = "." if "." in s else ","
            bagian = s.split(sep)
            if len(bagian[-1]) == 3 and all(len(b) == 3 for b in bagian[1:]):
                s = s.replace(sep, "")          # 15.000 = lima belas ribu
            elif len(bagian) == 2 and len(bagian[1]) <= 2:
                s = s.replace(sep, ".")         # 15000,00 = desimal
            else:
                raise ValueError(f"angka tidak valid: {teks!r}")
        try:
            nilai = float(s)
        except ValueError:
            raise ValueError(f"angka tidak valid: {teks!r}")
        if negatif:
            nilai = -nilai
    if nilai != int(nilai):
        nilai = round(nilai)
    return int(nilai)

def parse_harga(teks):
    nilai = _parse_angka(teks)
    if nilai < 0:
        raise ValueError("harga tidak boleh negatif")
    return nilai

def parse_csv_produk(teks):
    """Parse CSV produk. Return (baris_valid, kesalahan).

    Header Indonesia/Inggris diterima (nama/name, harga/price, stok/stock,
    sku, barcode, kategori/category, stok_min/min_stock); delimiter koma
    atau titik koma terdeteksi dari baris header. Baris invalid tidak
    menghentikan import: ia masuk daftar kesalahan [{baris, alasan}].
    Kolom opsional yang tidak ada/kosong bernilai None (tidak menimpa data
    lama saat update duplikat).
    """
    teks = (teks or "").lstrip("\ufeff")
    baris_teks = [b for b in teks.splitlines() if b.strip()]
    if not baris_teks:
        raise ValueError("CSV kosong")
    header = baris_teks[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    pembaca = csv.DictReader(io.StringIO(teks), delimiter=delimiter)
    kolom = {}
    for asli in pembaca.fieldnames or []:
        kunci = re.sub(r"[\s-]+", "_", (asli or "").strip().lower())
        if kunci in _HEADER_CSV and _HEADER_CSV[kunci] not in kolom.values():
            kolom[asli] = _HEADER_CSV[kunci]
    if "nama" not in kolom.values() or "harga" not in kolom.values():
        raise ValueError("Header CSV wajib punya kolom nama/name dan harga/price")
    valid, kesalahan = [], []
    for nomor, mentah in enumerate(pembaca, start=2):
        d = {kolom[k]: (v.strip() if isinstance(v, str) else v)
             for k, v in mentah.items() if k in kolom}
        if not any(d.values()):
            continue  # baris kosong diabaikan, bukan kesalahan
        try:
            if not d.get("nama"):
                raise ValueError("nama kosong")
            if not d.get("harga"):
                raise ValueError("harga kosong")
            baris = {"nama": d["nama"], "harga": parse_harga(d["harga"]),
                     "sku": d.get("sku") or None,
                     "barcode": d.get("barcode") or None,
                     "kategori": d.get("kategori") or None,
                     "stok": None, "stok_min": None}
            for kunci in ("stok", "stok_min"):
                if d.get(kunci):
                    nilai = _parse_angka(d[kunci])
                    if nilai < 0:
                        raise ValueError(f"{kunci} tidak boleh negatif")
                    baris[kunci] = nilai
            valid.append(baris)
        except ValueError as e:
            kesalahan.append({"baris": nomor, "alasan": str(e)})
    return valid, kesalahan

# ---------------------------------------------------------------- database

SCHEMA = """
CREATE TABLE IF NOT EXISTS produk(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  nama TEXT NOT NULL, sku TEXT UNIQUE, barcode TEXT,
  harga INTEGER NOT NULL, stok INTEGER NOT NULL DEFAULT 0,
  stok_min INTEGER NOT NULL DEFAULT 5, kategori TEXT DEFAULT 'Umum');
CREATE TABLE IF NOT EXISTS transaksi(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  waktu TEXT NOT NULL, metode TEXT NOT NULL,
  subtotal INTEGER NOT NULL, diskon INTEGER NOT NULL DEFAULT 0,
  pajak INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL,
  dibayar INTEGER NOT NULL, kembalian INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS transaksi_item(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  transaksi_id INTEGER NOT NULL REFERENCES transaksi(id),
  produk_id INTEGER, nama TEXT NOT NULL,
  harga INTEGER NOT NULL, qty INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pengaturan(
  kunci TEXT PRIMARY KEY, nilai TEXT NOT NULL DEFAULT '');
"""

# Pengaturan toko bawaan; semua bisa diubah di tab Pengaturan.
PENGATURAN_BAWAAN = {
    "nama_toko": "Warung Saya",
    "alamat": "",
    "telepon": "",
    "catatan_struk": "Terima kasih!",
    # Gambar QRIS statis milik merchant sendiri, disimpan sebagai data URL
    # (data:image/png;base64,...). Kosong = belum dipasang.
    "qris_gambar": "",
}

_QRIS_RE = re.compile(
    r"^data:image/(png|jpe?g|webp);base64,[A-Za-z0-9+/=\s]+$")
_QRIS_MAKS = 3_000_000  # karakter data URL (~2,2 MB gambar)

def validasi_qris_gambar(s):
    """Gambar QRIS harus data URL gambar (png/jpg/webp), bukan URL luar."""
    s = (s or "").strip()
    if not s:
        return ""
    if len(s) > _QRIS_MAKS:
        raise ValueError("Gambar QRIS terlalu besar (maks sekitar 2 MB); "
                         "perkecil dulu gambarnya")
    if not _QRIS_RE.match(s):
        raise ValueError("Gambar QRIS harus file gambar PNG/JPG/WebP")
    return s

def teks_struk(t, toko):
    """Struk teks polos (lebar 32) dengan identitas toko di kepala/kaki."""
    garis = "-" * 32
    baris = [toko.get("nama_toko") or "Warung Saya"]
    if toko.get("alamat"):
        baris.append(toko["alamat"])
    if toko.get("telepon"):
        baris.append("Telp/WA: " + toko["telepon"])
    baris += [f"Struk #{t['id']} · {t['metode'].upper()}",
              (t.get("waktu") or "").replace("T", " "), garis]
    for i in t["items"]:
        baris.append(i["nama"])
        baris.append(f"  {i['qty']} x {rupiah(i['harga'])}"
                     f"  {rupiah(i['qty'] * i['harga'])}")
    baris.append(garis)
    baris.append(f"Subtotal  {rupiah(t['subtotal'])}")
    if t.get("diskon"):
        baris.append(f"Diskon    -{rupiah(t['diskon'])}")
    if t.get("pajak"):
        baris.append(f"Pajak     {rupiah(t['pajak'])}")
    baris += [f"Total     {rupiah(t['total'])}",
              f"Dibayar   {rupiah(t['dibayar'])}",
              f"Kembalian {rupiah(t['kembalian'])}", garis]
    if toko.get("catatan_struk"):
        baris.append(toko["catatan_struk"])
    return "\n".join(baris)

DEMO = [
    ("Kopi Sachet", "KOP-001", "8991001", 2000, 48, 10, "Minuman"),
    ("Teh Botol 450ml", "TEH-001", "8991002", 6000, 24, 6, "Minuman"),
    ("Air Mineral 600ml", "AIR-001", "8991003", 4000, 60, 12, "Minuman"),
    ("Mie Instan Goreng", "MIE-001", "8992001", 3500, 36, 10, "Makanan"),
    ("Beras 1kg", "BRS-001", "8992002", 15000, 8, 5, "Sembako"),
    ("Gula Pasir 1kg", "GUL-001", "8992003", 17500, 4, 5, "Sembako"),
    ("Telur Ayam (butir)", "TLR-001", "8992004", 2500, 90, 20, "Sembako"),
    ("Sabun Mandi", "SBN-001", "8993001", 5000, 15, 5, "Kebutuhan"),
    ("Sampo Sachet", "SMP-001", "8993002", 1000, 3, 10, "Kebutuhan"),
    ("Roti Tawar", "ROT-001", "8994001", 12000, 0, 4, "Makanan"),
]

class DB:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()
        with self._conn() as c:
            c.executescript(SCHEMA)
            if c.execute("SELECT COUNT(*) FROM produk").fetchone()[0] == 0:
                c.executemany(
                    "INSERT INTO produk(nama,sku,barcode,harga,stok,stok_min,kategori)"
                    " VALUES(?,?,?,?,?,?,?)", DEMO)

    def _conn(self):
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        return c

    def produk_list(self, q=""):
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM produk WHERE nama LIKE ? OR sku LIKE ? OR barcode=?"
                " ORDER BY kategori, nama",
                (f"%{q}%", f"%{q}%", q)).fetchall()
        return [dict(r) for r in rows]

    def produk_simpan(self, d):
        with self.lock, self._conn() as c:
            if d.get("id"):
                c.execute("UPDATE produk SET nama=?,sku=?,barcode=?,harga=?,stok=?,"
                          "stok_min=?,kategori=? WHERE id=?",
                          (d["nama"], d.get("sku") or None, d.get("barcode") or None,
                           int(d["harga"]), int(d["stok"]), int(d.get("stok_min", 5)),
                           d.get("kategori", "Umum"), int(d["id"])))
                return int(d["id"])
            cur = c.execute(
                "INSERT INTO produk(nama,sku,barcode,harga,stok,stok_min,kategori)"
                " VALUES(?,?,?,?,?,?,?)",
                (d["nama"], d.get("sku") or None, d.get("barcode") or None,
                 int(d["harga"]), int(d["stok"]), int(d.get("stok_min", 5)),
                 d.get("kategori", "Umum")))
            return cur.lastrowid

    def produk_hapus(self, pid):
        with self.lock, self._conn() as c:
            c.execute("DELETE FROM produk WHERE id=?", (int(pid),))

    def pengaturan(self):
        """Pengaturan toko (nama/alamat/telepon/catatan/QRIS) + bawaan."""
        hasil = dict(PENGATURAN_BAWAAN)
        with self._conn() as c:
            for r in c.execute("SELECT kunci,nilai FROM pengaturan"):
                if r["kunci"] in hasil:
                    hasil[r["kunci"]] = r["nilai"]
        return hasil

    def pengaturan_simpan(self, d):
        """Simpan pengaturan toko; field yang tidak dikirim tidak berubah."""
        sekarang = self.pengaturan()
        baru = {}
        if "nama_toko" in d:
            nama = str(d["nama_toko"] or "").strip()
            if not nama:
                raise ValueError("Nama toko tidak boleh kosong")
            baru["nama_toko"] = nama[:80]
        for kunci, maks in (("alamat", 160), ("telepon", 40),
                            ("catatan_struk", 160)):
            if kunci in d:
                baru[kunci] = str(d[kunci] or "").strip()[:maks]
        if "qris_gambar" in d:
            baru["qris_gambar"] = validasi_qris_gambar(d["qris_gambar"])
        with self.lock, self._conn() as c:
            c.executemany(
                "INSERT INTO pengaturan(kunci,nilai) VALUES(?,?)"
                " ON CONFLICT(kunci) DO UPDATE SET nilai=excluded.nilai",
                list(baru.items()))
        sekarang.update(baru)
        return sekarang

    def import_produk_csv(self, teks):
        """Import produk dari teks CSV; return laporan dict.

        Duplikat (SKU sama, atau barcode sama bila SKU tidak ketemu)
        di-update harga + stoknya, bukan dibuat dobel. Kolom opsional
        yang kosong tidak menimpa data lama. Baris invalid dilewati dan
        dilaporkan di 'kesalahan'.
        """
        baris_valid, kesalahan = parse_csv_produk(teks)
        baru = diperbarui = 0
        with self.lock, self._conn() as c:
            for b in baris_valid:
                lama = None
                if b["sku"]:
                    lama = c.execute("SELECT * FROM produk WHERE sku=?",
                                     (b["sku"],)).fetchone()
                if lama is None and b["barcode"]:
                    lama = c.execute("SELECT * FROM produk WHERE barcode=?",
                                     (b["barcode"],)).fetchone()
                c.execute("SAVEPOINT import_baris")
                try:
                    if lama is not None:
                        c.execute(
                            "UPDATE produk SET nama=?,harga=?,stok=?,sku=?,"
                            "barcode=?,stok_min=?,kategori=? WHERE id=?",
                            (b["nama"], b["harga"],
                             b["stok"] if b["stok"] is not None else lama["stok"],
                             b["sku"] or lama["sku"],
                             b["barcode"] or lama["barcode"],
                             b["stok_min"] if b["stok_min"] is not None
                             else lama["stok_min"],
                             b["kategori"] or lama["kategori"], lama["id"]))
                        diperbarui += 1
                    else:
                        c.execute(
                            "INSERT INTO produk(nama,sku,barcode,harga,stok,"
                            "stok_min,kategori) VALUES(?,?,?,?,?,?,?)",
                            (b["nama"], b["sku"], b["barcode"], b["harga"],
                             b["stok"] or 0,
                             b["stok_min"] if b["stok_min"] is not None else 5,
                             b["kategori"] or "Umum"))
                        baru += 1
                    c.execute("RELEASE import_baris")
                except sqlite3.IntegrityError as e:
                    c.execute("ROLLBACK TO import_baris")
                    c.execute("RELEASE import_baris")
                    kesalahan.append({"baris": None,
                                      "alasan": f"{b['nama']}: {e}"})
        return {"masuk": baru + diperbarui, "baru": baru,
                "diperbarui": diperbarui, "dilewati": len(kesalahan),
                "kesalahan": kesalahan}

    def checkout(self, items, metode, dibayar, diskon_persen=0, pajak_persen=0):
        """items: [{produk_id, qty}]. Validasi stok, potong stok, simpan transaksi."""
        if not items:
            raise ValueError("Keranjang kosong")
        if metode not in ("tunai", "qris", "kartu"):
            raise ValueError("Metode bayar tidak dikenal")
        with self.lock, self._conn() as c:
            baris = []
            for it in items:
                p = c.execute("SELECT * FROM produk WHERE id=?",
                              (int(it["produk_id"]),)).fetchone()
                if p is None:
                    raise ValueError("Produk tidak ditemukan")
                qty = int(it["qty"])
                if qty <= 0:
                    raise ValueError("Qty harus lebih dari 0")
                if qty > p["stok"]:
                    raise ValueError(f"Stok {p['nama']} tidak cukup (sisa {p['stok']})")
                baris.append({"produk_id": p["id"], "nama": p["nama"],
                              "harga": p["harga"], "qty": qty})
            t = hitung_total(baris, diskon_persen, pajak_persen)
            if metode == "tunai":
                kembalian = hitung_kembalian(t["total"], int(dibayar))
            else:
                dibayar, kembalian = t["total"], 0
            waktu = datetime.now().isoformat(timespec="seconds")
            cur = c.execute(
                "INSERT INTO transaksi(waktu,metode,subtotal,diskon,pajak,total,"
                "dibayar,kembalian) VALUES(?,?,?,?,?,?,?,?)",
                (waktu, metode,
                 t["subtotal"], t["diskon"], t["pajak"], t["total"],
                 int(dibayar), kembalian))
            tid = cur.lastrowid
            for b in baris:
                c.execute("INSERT INTO transaksi_item(transaksi_id,produk_id,nama,"
                          "harga,qty) VALUES(?,?,?,?,?)",
                          (tid, b["produk_id"], b["nama"], b["harga"], b["qty"]))
                c.execute("UPDATE produk SET stok=stok-? WHERE id=?",
                          (b["qty"], b["produk_id"]))
        toko = {k: v for k, v in self.pengaturan().items()
                if k != "qris_gambar"}
        return {"id": tid, "waktu": waktu, "items": baris, "metode": metode,
                "dibayar": int(dibayar), "kembalian": kembalian,
                "toko": toko, **t}

    @staticmethod
    def _validasi_rentang(dari, sampai):
        """Tanggal ISO YYYY-MM-DD; dari<=sampai. Return (dari, sampai)."""
        try:
            d = date.fromisoformat(str(dari))
            s = date.fromisoformat(str(sampai))
        except (TypeError, ValueError):
            raise ValueError("Tanggal harus format YYYY-MM-DD")
        if d > s:
            raise ValueError("Tanggal mulai tidak boleh setelah tanggal akhir")
        return d.isoformat(), s.isoformat()

    def riwayat(self, limit=200, dari=None, sampai=None, q=""):
        """Semua transaksi tersimpan selamanya sampai dihapus manual.

        Tanpa filter: transaksi terbaru (limit). Filter opsional rentang
        tanggal (dari..sampai, inklusif) dan pencarian q (nama produk,
        metode, atau nomor transaksi).
        """
        where, args = [], []
        if dari or sampai:
            dari, sampai = self._validasi_rentang(
                dari or sampai, sampai or dari)
            where.append("date(t.waktu) BETWEEN ? AND ?")
            args += [dari, sampai]
        if q:
            where.append("(t.metode LIKE ? OR CAST(t.id AS TEXT)=? OR EXISTS"
                         " (SELECT 1 FROM transaksi_item ti"
                         "  WHERE ti.transaksi_id=t.id AND ti.nama LIKE ?))")
            args += [f"%{q}%", str(q).lstrip("#"), f"%{q}%"]
        sql = "SELECT t.* FROM transaksi t"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY t.waktu DESC, t.id DESC LIMIT ?"
        with self._conn() as c:
            rows = c.execute(sql, (*args, int(limit))).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["items"] = [dict(x) for x in c.execute(
                    "SELECT nama,harga,qty FROM transaksi_item WHERE transaksi_id=?",
                    (r["id"],)).fetchall()]
                out.append(d)
        return out

    def laporan(self, dari=None, sampai=None):
        """Laporan rentang tanggal (inklusif). Bawaan: hari ini saja."""
        hari_ini = date.today().isoformat()
        dari, sampai = self._validasi_rentang(dari or hari_ini,
                                               sampai or dari or hari_ini)
        with self._conn() as c:
            agg = c.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(total),0) omzet FROM transaksi"
                " WHERE date(waktu) BETWEEN ? AND ?",
                (dari, sampai)).fetchone()
            item = c.execute(
                "SELECT COALESCE(SUM(ti.qty),0) q FROM transaksi_item ti"
                " JOIN transaksi t ON t.id=ti.transaksi_id"
                " WHERE date(t.waktu) BETWEEN ? AND ?",
                (dari, sampai)).fetchone()["q"]
            per_metode = {r["metode"]: r["s"] for r in c.execute(
                "SELECT metode, SUM(total) s FROM transaksi"
                " WHERE date(waktu) BETWEEN ? AND ? GROUP BY metode",
                (dari, sampai)).fetchall()}
            per_metode_detail = [dict(r) for r in c.execute(
                "SELECT metode, COUNT(*) transaksi, SUM(total) total"
                " FROM transaksi WHERE date(waktu) BETWEEN ? AND ?"
                " GROUP BY metode ORDER BY total DESC",
                (dari, sampai)).fetchall()]
            terlaris = [dict(r) for r in c.execute(
                "SELECT ti.nama, SUM(ti.qty) qty, SUM(ti.qty*ti.harga) nilai"
                " FROM transaksi_item ti JOIN transaksi t ON t.id=ti.transaksi_id"
                " WHERE date(t.waktu) BETWEEN ? AND ?"
                " GROUP BY ti.nama ORDER BY qty DESC, nilai DESC LIMIT 5",
                (dari, sampai)).fetchall()]
            per_hari = [dict(r) for r in c.execute(
                "SELECT date(waktu) tanggal, COUNT(*) transaksi,"
                " SUM(total) omzet FROM transaksi"
                " WHERE date(waktu) BETWEEN ? AND ?"
                " GROUP BY date(waktu) ORDER BY tanggal",
                (dari, sampai)).fetchall()]
            menipis = [dict(r) for r in c.execute(
                "SELECT nama,stok,stok_min FROM produk WHERE stok<=stok_min"
                " ORDER BY stok").fetchall()]
        n, omzet = agg["n"], agg["omzet"]
        return {"dari": dari, "sampai": sampai,
                "tanggal": dari if dari == sampai else f"{dari} s.d. {sampai}",
                "transaksi": n, "omzet": omzet, "item_terjual": item,
                "rata_rata": round(omzet / n) if n else 0,
                "per_metode": per_metode,
                "per_metode_detail": per_metode_detail,
                "terlaris": terlaris, "per_hari": per_hari,
                "stok_menipis": menipis}

    def laporan_harian(self, tanggal=None):
        tanggal = tanggal or date.today().isoformat()
        return self.laporan(tanggal, tanggal)

    def _hapus_transaksi_ids(self, c, ids, kembalikan_stok):
        for tid in ids:
            if kembalikan_stok:
                for it in c.execute(
                        "SELECT produk_id,qty FROM transaksi_item"
                        " WHERE transaksi_id=? AND produk_id IS NOT NULL",
                        (tid,)).fetchall():
                    c.execute("UPDATE produk SET stok=stok+? WHERE id=?",
                              (it["qty"], it["produk_id"]))
            c.execute("DELETE FROM transaksi_item WHERE transaksi_id=?", (tid,))
            c.execute("DELETE FROM transaksi WHERE id=?", (tid,))
        return len(ids)

    def transaksi_hapus(self, tid, kembalikan_stok=True):
        """Hapus satu transaksi (koreksi salah input): stok dikembalikan
        secara bawaan supaya stok kembali seperti sebelum transaksi."""
        with self.lock, self._conn() as c:
            ada = c.execute("SELECT id FROM transaksi WHERE id=?",
                            (int(tid),)).fetchone()
            if ada is None:
                raise ValueError("Transaksi tidak ditemukan")
            self._hapus_transaksi_ids(c, [int(tid)], kembalikan_stok)
        return {"dihapus": 1, "stok_dikembalikan": bool(kembalikan_stok)}

    def riwayat_hapus_rentang(self, dari, sampai, kembalikan_stok=False):
        """Hapus riwayat dalam rentang tanggal. Bawaan stok TIDAK
        dikembalikan (riwayat lama yang dibersihkan bukan penjualan batal);
        produk & pengaturan tidak tersentuh."""
        dari, sampai = self._validasi_rentang(dari, sampai)
        with self.lock, self._conn() as c:
            ids = [r["id"] for r in c.execute(
                "SELECT id FROM transaksi WHERE date(waktu) BETWEEN ? AND ?",
                (dari, sampai)).fetchall()]
            n = self._hapus_transaksi_ids(c, ids, kembalikan_stok)
        return {"dihapus": n, "dari": dari, "sampai": sampai,
                "stok_dikembalikan": bool(kembalikan_stok)}

    def riwayat_bersihkan_semua(self, kembalikan_stok=False):
        """Hapus SELURUH riwayat transaksi. Produk & pengaturan utuh."""
        with self.lock, self._conn() as c:
            ids = [r["id"] for r in
                   c.execute("SELECT id FROM transaksi").fetchall()]
            n = self._hapus_transaksi_ids(c, ids, kembalikan_stok)
        return {"dihapus": n, "semua": True,
                "stok_dikembalikan": bool(kembalikan_stok)}

    def transaksi_detail(self, tid):
        """Satu transaksi + itemnya, untuk cetak ulang struk."""
        with self._conn() as c:
            r = c.execute("SELECT * FROM transaksi WHERE id=?",
                          (int(tid),)).fetchone()
            if r is None:
                return None
            d = dict(r)
            d["items"] = [dict(x) for x in c.execute(
                "SELECT nama,harga,qty FROM transaksi_item WHERE transaksi_id=?",
                (r["id"],)).fetchall()]
        d["toko"] = {k: v for k, v in self.pengaturan().items()
                     if k != "qris_gambar"}
        return d

# ------------------------------------------------------------ export CSV

def _csv_teks(header, baris):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(header)
    w.writerows(baris)
    return buf.getvalue()

def export_produk_csv(produk):
    """Katalog produk -> CSV; format sama persis dengan import (round-trip)."""
    return _csv_teks(
        ["nama", "sku", "barcode", "harga", "stok", "stok_min", "kategori"],
        [[p["nama"], p.get("sku") or "", p.get("barcode") or "", p["harga"],
          p["stok"], p["stok_min"], p.get("kategori") or "Umum"]
         for p in produk])

def export_riwayat_csv(riwayat):
    """Riwayat transaksi -> CSV, satu baris per item transaksi."""
    baris = []
    for t in riwayat:
        for i in t["items"]:
            baris.append([t["id"], t["waktu"], t["metode"], i["nama"],
                          i["harga"], i["qty"], i["harga"] * i["qty"],
                          t["subtotal"], t["diskon"], t["pajak"], t["total"],
                          t["dibayar"], t["kembalian"]])
    return _csv_teks(
        ["transaksi_id", "waktu", "metode", "produk", "harga", "qty",
         "subtotal_item", "subtotal", "diskon", "pajak", "total",
         "dibayar", "kembalian"], baris)

def export_laporan_csv(lap, riwayat=None, toko=None):
    """Laporan -> CSV terstruktur, rapi dibuka di Excel/Google Sheets.

    Kolom tetap (bagian, nama, nilai, detail); semua angka ditulis sebagai
    angka polos (bukan teks "Rp...") supaya bisa dijumlah/diolah di Sheets.
    Bagian berurutan: judul toko + periode, ringkasan, per metode bayar,
    produk terlaris, omzet per hari, daftar transaksi, stok menipis.
    """
    toko = toko or {}
    baris = [["judul", "laporan", "Laporan Penjualan kasir-lite"],
             ["judul", "toko", toko.get("nama_toko") or "Warung Saya"]]
    if toko.get("alamat"):
        baris.append(["judul", "alamat", toko["alamat"]])
    if toko.get("telepon"):
        baris.append(["judul", "telepon", toko["telepon"]])
    baris += [["judul", "periode_dari", lap.get("dari", lap["tanggal"])],
              ["judul", "periode_sampai", lap.get("sampai", lap["tanggal"])],
              ["ringkasan", "tanggal", lap["tanggal"]],
              ["ringkasan", "dari", lap.get("dari", lap["tanggal"])],
              ["ringkasan", "sampai", lap.get("sampai", lap["tanggal"])],
              ["ringkasan", "transaksi", lap["transaksi"]],
              ["ringkasan", "omzet", lap["omzet"]],
              ["ringkasan", "item_terjual", lap.get("item_terjual", 0)],
              ["ringkasan", "rata_rata_per_transaksi",
               lap.get("rata_rata", 0)]]
    detail_metode = {d["metode"]: d
                     for d in lap.get("per_metode_detail", [])}
    for metode in ("tunai", "qris", "kartu"):
        d = detail_metode.get(metode, {})
        baris.append(["per_metode", metode,
                      lap["per_metode"].get(metode, 0),
                      f"{d.get('transaksi', 0)} transaksi"])
    for i, t in enumerate(lap["terlaris"], start=1):
        baris.append(["terlaris", f"{i}. {t['nama']}", t["nilai"],
                      f"{t['qty']} pcs"])
    for h in lap.get("per_hari", []):
        baris.append(["per_hari", h["tanggal"], h["omzet"],
                      f"{h['transaksi']} transaksi"])
    for t in riwayat or []:
        item = ", ".join(f"{i['nama']} x{i['qty']}" for i in t["items"])
        baris.append(["transaksi",
                      f"#{t['id']} {t['waktu'].replace('T', ' ')}"
                      f" {t['metode'].upper()}",
                      t["total"], item])
    for p in lap["stok_menipis"]:
        baris.append(["stok_menipis", p["nama"], p["stok"],
                      f"stok minimum {p['stok_min']}"])
    return _csv_teks(["bagian", "nama", "nilai", "detail"], baris)

def _esc_html(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))

def export_laporan_html(lap, riwayat=None, toko=None):
    """Laporan HTML mandiri siap cetak / simpan PDF dari browser."""
    toko = toko or {}
    nama = _esc_html(toko.get("nama_toko") or "Warung Saya")
    sub = " · ".join(_esc_html(x) for x in
                      (toko.get("alamat"), toko.get("telepon")) if x)
    metode_baris = "".join(
        f"<tr><td>{m.upper()}</td><td class='n'>{d['transaksi']}</td>"
        f"<td class='n'>{rupiah(d['total'])}</td></tr>"
        for m, d in ((x["metode"], x)
                     for x in lap.get("per_metode_detail", []))) or \
        "<tr><td colspan='3'>Belum ada transaksi pada periode ini.</td></tr>"
    terlaris_baris = "".join(
        f"<tr><td>{i}. {_esc_html(t['nama'])}</td><td class='n'>{t['qty']}</td>"
        f"<td class='n'>{rupiah(t['nilai'])}</td></tr>"
        for i, t in enumerate(lap["terlaris"], start=1)) or \
        "<tr><td colspan='3'>-</td></tr>"
    hari_baris = "".join(
        f"<tr><td>{h['tanggal']}</td><td class='n'>{h['transaksi']}</td>"
        f"<td class='n'>{rupiah(h['omzet'])}</td></tr>"
        for h in lap.get("per_hari", []))
    trx_baris = "".join(
        f"<tr><td>#{t['id']}</td><td>{t['waktu'].replace('T', ' ')}</td>"
        f"<td>{_esc_html(', '.join(f'{i['nama']} x{i['qty']}' for i in t['items']))}</td>"
        f"<td>{t['metode'].upper()}</td><td class='n'>{rupiah(t['total'])}</td></tr>"
        for t in riwayat or []) or \
        "<tr><td colspan='5'>Tidak ada transaksi pada periode ini.</td></tr>"
    menipis = ", ".join(f"{_esc_html(p['nama'])} ({p['stok']})"
                         for p in lap["stok_menipis"]) or "-"
    return f"""<!DOCTYPE html><html lang="id"><head><meta charset="utf-8">
<title>Laporan {nama} {lap.get('dari', '')} s.d. {lap.get('sampai', '')}</title>
<style>body{{font-family:system-ui,sans-serif;color:#17251b;max-width:820px;
margin:24px auto;padding:0 16px}}h1{{margin:0;color:#14632f}}
.sub{{color:#5a6b5e}}.kartu{{display:grid;grid-template-columns:repeat(4,1fr);
gap:10px;margin:16px 0}}.k{{background:#eef6ef;border:1px solid #cfe3d2;
border-radius:12px;padding:12px}}.k b{{font-size:20px;color:#14632f;display:block}}
table{{width:100%;border-collapse:collapse;margin:8px 0 20px}}
td,th{{padding:8px;border-bottom:1px solid #dbe5dc;text-align:left}}
.n{{text-align:right}}@media print{{body{{margin:0}}}}</style></head><body>
<h1>{nama}</h1>{f'<div class="sub">{sub}</div>' if sub else ''}
<h2>Laporan Penjualan</h2>
<p class="sub">Periode {lap.get('dari', lap['tanggal'])} s.d.
{lap.get('sampai', lap['tanggal'])}</p>
<div class="kartu">
<div class="k"><b>{rupiah(lap['omzet'])}</b>Omzet</div>
<div class="k"><b>{lap['transaksi']}</b>Transaksi</div>
<div class="k"><b>{rupiah(lap.get('rata_rata', 0))}</b>Rata-rata / transaksi</div>
<div class="k"><b>{lap.get('item_terjual', 0)}</b>Item terjual</div></div>
<h3>Per metode bayar</h3>
<table><tr><th>Metode</th><th class="n">Transaksi</th><th class="n">Total</th></tr>
{metode_baris}</table>
<h3>Produk terlaris</h3>
<table><tr><th>Produk</th><th class="n">Qty</th><th class="n">Nilai</th></tr>
{terlaris_baris}</table>
{f'<h3>Omzet per hari</h3><table><tr><th>Tanggal</th><th class="n">Transaksi</th><th class="n">Omzet</th></tr>{hari_baris}</table>' if hari_baris else ''}
<h3>Daftar transaksi</h3>
<table><tr><th>#</th><th>Waktu</th><th>Item</th><th>Metode</th>
<th class="n">Total</th></tr>{trx_baris}</table>
<p><b>Stok menipis:</b> {menipis}</p>
<p class="sub">Dibuat oleh kasir-lite · {datetime.now().strftime('%Y-%m-%d %H:%M')}</p>
</body></html>"""

# ---------------------------------------------------------------- web UI

HTML = r"""<!DOCTYPE html><html lang="id"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>kasir-lite</title><style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,sans-serif;background:#f4f6f4;color:#17251b}
header{background:#14632f;color:#fff;padding:12px 16px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header b{font-size:22px}nav button{background:transparent;border:2px solid #ffffff66;color:#fff;
padding:10px 18px;border-radius:10px;font-size:16px;cursor:pointer;min-height:48px}
nav button.aktif{background:#fff;color:#14632f;font-weight:700}
main{padding:14px;max-width:1200px;margin:auto}
.grid{display:grid;grid-template-columns:1fr 380px;gap:14px}
@media(max-width:820px){.grid{grid-template-columns:1fr}}
input,select,textarea{font-size:17px;padding:12px;border:2px solid #b9c9bc;border-radius:10px;width:100%}
textarea{font-family:monospace;font-size:14px;min-height:110px}
.produk{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin-top:10px}
.kartu{background:#fff;border:2px solid #dbe5dc;border-radius:14px;padding:12px;text-align:left;
cursor:pointer;min-height:96px;font-size:15px}
.kartu:active{transform:scale(.98)}.kartu .harga{font-weight:800;color:#14632f;font-size:17px}
.kartu.habis{opacity:.45}.stok{font-size:13px}.menipis{color:#b26a00;font-weight:700}
.habis-t{color:#b00020;font-weight:700}
.panel{background:#fff;border-radius:14px;padding:14px;border:2px solid #dbe5dc}
.baris{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 0;
border-bottom:1px dashed #dbe5dc}
.qty button{width:44px;height:44px;font-size:20px;border-radius:10px;border:2px solid #b9c9bc;background:#fff;cursor:pointer}
.total{font-size:28px;font-weight:900;text-align:right;margin:10px 0}
.bayar{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px}
.bayar button{min-height:56px;font-size:17px;border-radius:12px;border:2px solid #14632f;background:#fff;cursor:pointer}
.bayar button.pilih{background:#14632f;color:#fff;font-weight:800}
.utama{width:100%;min-height:64px;font-size:20px;font-weight:900;background:#14632f;color:#fff;
border:0;border-radius:14px;cursor:pointer;margin-top:10px}
.utama:disabled{background:#9db8a4}
table{width:100%;border-collapse:collapse;background:#fff}td,th{padding:10px;border-bottom:1px solid #e3ece4;text-align:left}
.kecil{font-size:13px;color:#5a6b5e}.peringatan{background:#fff4e0;border:2px solid #f0b429;
border-radius:12px;padding:10px;margin:10px 0}
#struk{margin:auto;background:#fff;padding:4mm 2mm;font-family:monospace;font-size:12px;line-height:1.45}
#struk.lebar-58{width:48mm}#struk.lebar-80{width:72mm}
#struk hr{border:0;border-top:1px dashed #000;margin:6px 0}
#struk .kanan{float:right}
.unduh{display:inline-block;margin:6px 8px 6px 0;padding:12px 18px;border:2px solid #14632f;
border-radius:12px;color:#14632f;font-weight:700;text-decoration:none;background:#fff;min-height:48px}
#qris-modal{position:fixed;inset:0;background:#000a;display:flex;
align-items:center;justify-content:center;z-index:50;padding:14px}
#qris-modal[hidden]{display:none}
#qris-kotak{background:#fff;border-radius:18px;padding:20px;max-width:420px;
width:100%;text-align:center;max-height:94vh;overflow:auto}
#qris-kotak img{width:min(320px,80vw);height:auto;border:2px solid #dbe5dc;
border-radius:12px}
#qris-jumlah{font-size:34px;font-weight:900;margin:8px 0}
.batal{width:100%;min-height:52px;font-size:17px;background:#fff;color:#b00020;
border:2px solid #b00020;border-radius:14px;cursor:pointer;margin-top:8px}
.kartu-ringkas{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px;margin:12px 0}
.ringkas{background:#eef6ef;border:2px solid #cfe3d2;border-radius:14px;padding:14px}
.ringkas .angka{font-size:26px;font-weight:900;color:#14632f}
.ringkas .label{font-size:13px;color:#5a6b5e}
.bilah{height:14px;background:#e3ece4;border-radius:8px;overflow:hidden;flex:1}
.bilah i{display:block;height:100%;background:#14632f}
.preset{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}
.preset button{min-height:48px;padding:10px 16px;border-radius:12px;border:2px solid #14632f;background:#fff;cursor:pointer;font-size:15px}
.preset button.pilih{background:#14632f;color:#fff;font-weight:800}
.rentang{display:grid;grid-template-columns:1fr 1fr auto;gap:8px;align-items:end}
@media(max-width:640px){.rentang{grid-template-columns:1fr 1fr}}
.bahaya{border:2px solid #f3c2c2;background:#fff7f7;border-radius:14px;padding:14px;margin-top:14px}
.hapus-btn{background:#fff;border:2px solid #b00020;color:#b00020;border-radius:10px;padding:8px 12px;cursor:pointer;min-height:44px}
.subtotal-hari{background:#eef6ef;font-weight:800}
@media print{body{background:#fff}header,main>*,#qris-modal{display:none!important}
#cetak{display:block!important}@page{margin:0}
body.cetak-laporan header,body.cetak-laporan .tanpa-cetak{display:none!important}
body.cetak-laporan main>*{display:none!important}
body.cetak-laporan #tab-laporan{display:block!important}
body.cetak-laporan #cetak{display:none!important}}
</style></head><body>
<header><div><b id="nama-toko-header">kasir-lite</b>
<div id="info-toko-header" style="font-size:13px;opacity:.85"></div></div><nav>
<button data-tab="kasir" class="aktif">Kasir</button>
<button data-tab="produk">Produk &amp; Stok</button>
<button data-tab="laporan">Laporan</button>
<button data-tab="riwayat">Riwayat</button>
<button data-tab="pengaturan">Pengaturan</button></nav></header>
<main>
<section id="tab-kasir"><div class="grid"><div>
<input id="cari" placeholder="Cari nama / SKU / barcode…  ( / )" autofocus>
<div class="produk" id="daftar"></div></div>
<div class="panel"><h2 style="margin:0">Keranjang</h2><div id="keranjang"></div>
<label class="kecil">Diskon %</label><input id="diskon" type="number" value="0" min="0" max="100">
<label class="kecil">Pajak %</label><input id="pajak" type="number" value="0" min="0" max="100">
<div id="ringkas"></div><div class="total" id="total">Rp0</div>
<div class="bayar"><button data-m="tunai" class="pilih">Tunai</button>
<button data-m="qris">QRIS</button><button data-m="kartu">Kartu</button></div>
<label class="kecil">Uang dibayar (tunai)</label>
<input id="dibayar" type="number" placeholder="0">
<div id="kembalian" style="font-size:18px;font-weight:800;text-align:right;margin-top:6px"></div>
<label class="kecil">Lebar kertas struk</label>
<select id="lebar-struk"><option value="58">Thermal 58mm</option>
<option value="80">Thermal 80mm</option></select>
<button class="utama" id="checkout">BAYAR (F2)</button>
<div id="pesan"></div></div></div></section>
<section id="tab-produk" hidden><div id="peringatan"></div>
<div class="panel"><h2>Tambah / ubah produk</h2>
<input id="p-id" type="hidden">
<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px">
<input id="p-nama" placeholder="Nama produk"><input id="p-sku" placeholder="SKU">
<input id="p-barcode" placeholder="Barcode"><input id="p-harga" type="number" placeholder="Harga">
<input id="p-stok" type="number" placeholder="Stok"><input id="p-min" type="number" placeholder="Stok min" value="5">
<input id="p-kat" placeholder="Kategori" value="Umum"></div>
<button class="utama" id="simpan-produk">Simpan produk</button></div>
<div class="panel" style="margin-top:12px"><h2>Import produk dari CSV</h2>
<p class="kecil">Header wajib: <b>nama,harga</b> (atau name,price). Opsional:
sku, barcode, stok/stock, kategori/category, stok_min. Pemisah koma atau
titik koma; harga boleh 15000, 15.000, atau Rp15.000. SKU/barcode yang
sudah ada di-update stok + harganya, bukan dobel. Contoh:
<code>nama;sku;harga;stok</code> lalu <code>Beras 1kg;BRS-001;Rp15.000;20</code></p>
<input id="csv-file" type="file" accept=".csv,text/csv">
<textarea id="csv-teks" placeholder="…atau tempel isi CSV di sini"></textarea>
<button class="utama" id="import-csv">Import CSV</button>
<div id="hasil-import"></div>
<a class="unduh" href="/api/export/produk.csv" download>⬇ Export produk CSV</a>
<p class="kecil">File export bisa diedit di Excel lalu di-import lagi di sini
(formatnya sama persis).</p></div>
<table id="tabel-produk" style="margin-top:12px"></table></section>
<section id="tab-laporan" hidden>
<div class="panel tanpa-cetak"><h2 style="margin:0">Periode laporan</h2>
<div class="preset" id="preset-laporan">
<button data-hari="0" class="pilih">Hari ini</button>
<button data-hari="kemarin">Kemarin</button>
<button data-hari="7">7 hari terakhir</button>
<button data-hari="30">30 hari terakhir</button></div>
<div class="rentang">
<label class="kecil">Dari<input id="lap-dari" type="date"></label>
<label class="kecil">Sampai<input id="lap-sampai" type="date"></label>
<button class="utama" style="margin:0;min-height:52px" id="lap-terapkan">Terapkan</button></div></div>
<div class="panel" id="laporan" style="margin-top:12px"></div>
<div class="tanpa-cetak">
<a class="unduh" id="export-laporan" href="/api/export/laporan.csv" download>⬇ Export laporan periode ini (CSV)</a>
<a class="unduh" id="export-riwayat-lap" href="/api/export/riwayat.csv" download>⬇ Export riwayat periode ini (CSV)</a>
<button class="unduh" id="cetak-laporan">🖨 Cetak laporan</button></div>
</section>
<section id="tab-riwayat" hidden>
<div class="panel"><h2 style="margin:0">Riwayat transaksi</h2>
<p class="kecil"><b>Semua transaksi tersimpan selamanya</b> di database lokal
kasir ini — bukan hanya hari ini — sampai kamu menghapusnya sendiri di bawah.
Laporan yang memilih periode; riwayat adalah arsip lengkapnya.</p>
<div class="preset" id="preset-riwayat">
<button data-hari="semua" class="pilih">Semua</button>
<button data-hari="0">Hari ini</button>
<button data-hari="7">7 hari</button>
<button data-hari="30">30 hari</button></div>
<div class="rentang">
<label class="kecil">Dari<input id="rw-dari" type="date"></label>
<label class="kecil">Sampai<input id="rw-sampai" type="date"></label>
<button class="utama" style="margin:0;min-height:52px" id="rw-terapkan">Terapkan</button></div>
<input id="rw-cari" placeholder="Cari produk / metode / nomor transaksi…" style="margin-top:8px">
<p class="kecil" id="rw-ringkas"></p>
<a class="unduh" id="export-riwayat" href="/api/export/riwayat.csv" download>⬇ Export riwayat tampil (CSV)</a></div>
<table id="tabel-riwayat" style="margin-top:12px"></table>
<div class="bahaya"><h3 style="margin:0;color:#b00020">Hapus riwayat</h3>
<p class="kecil">Menghapus riwayat <b>tidak</b> menghapus produk atau
pengaturan toko. Transaksi yang dihapus hilang dari laporan. Hapus satu
transaksi (tombol Hapus di barisnya) mengembalikan stok; hapus massal di
bawah secara bawaan <b>tidak</b> mengembalikan stok, kecuali kotaknya
dicentang. <b>Tidak bisa dibatalkan</b> — export CSV dulu kalau ragu.</p>
<div class="rentang">
<label class="kecil">Hapus dari<input id="hapus-dari" type="date"></label>
<label class="kecil">Sampai<input id="hapus-sampai" type="date"></label>
<button class="hapus-btn" id="hapus-rentang">Hapus rentang ini</button></div>
<label class="kecil" style="display:block;margin:10px 0">
<input type="checkbox" id="hapus-kembalikan-stok" style="width:auto">
 Kembalikan stok produk dari transaksi yang dihapus massal</label>
<button class="hapus-btn" id="hapus-semua">Hapus SEMUA riwayat</button>
<div id="pesan-hapus"></div></div></section>
<section id="tab-pengaturan" hidden>
<div class="panel"><h2>Pengaturan toko</h2>
<p class="kecil">Nama dan info ini muncul di kepala aplikasi dan di struk.</p>
<label class="kecil">Nama toko</label>
<input id="s-nama" placeholder="cth. Warung Bu Sari">
<label class="kecil">Alamat</label>
<input id="s-alamat" placeholder="cth. Jl. Melati No. 8, RT 03">
<label class="kecil">Telepon / WhatsApp</label>
<input id="s-telepon" placeholder="cth. 0812-3456-7890">
<label class="kecil">Catatan kaki struk</label>
<input id="s-catatan" placeholder="cth. Terima kasih, ditunggu lagi!">
<button class="utama" id="simpan-pengaturan">Simpan pengaturan</button>
<div id="pesan-pengaturan"></div></div>
<div class="panel" style="margin-top:12px"><h2>QRIS statis toko</h2>
<p class="kecil">Upload gambar QRIS statis milik tokomu sendiri (dari aplikasi
merchant bank/e-wallet: DANA, OVO, GoPay, BRI, BCA, dll). Saat pembeli bayar
pakai QRIS, gambar ini ditampilkan besar beserta nominalnya; pembeli scan dan
memasukkan nominal, lalu kasir menekan <b>Sudah dibayar</b> setelah memastikan
uang masuk di aplikasi merchant. Ini QRIS statis: gratis, tanpa gateway,
konfirmasi manual. QRIS dinamis (nominal otomatis + konfirmasi otomatis)
butuh payment gateway dan ada di roadmap.</p>
<input id="s-qris-file" type="file" accept="image/png,image/jpeg,image/webp">
<div style="text-align:center;margin:10px 0">
<img id="s-qris-preview" alt="QRIS toko" hidden
 style="width:min(280px,75vw);border:2px solid #dbe5dc;border-radius:12px">
<p class="kecil" id="s-qris-kosong">Belum ada gambar QRIS terpasang.</p></div>
<button class="batal" id="hapus-qris" hidden>Hapus gambar QRIS</button>
</div></section>
<div id="cetak" hidden></div>
</main>
<div id="qris-modal" hidden><div id="qris-kotak">
<h2 style="margin:0">Bayar pakai QRIS</h2>
<p class="kecil">Minta pembeli scan QR ini dan masukkan nominal persis:</p>
<div id="qris-jumlah">Rp0</div>
<img id="qris-gambar-besar" alt="QRIS toko" hidden>
<p class="peringatan" id="qris-belum" hidden>Gambar QRIS belum dipasang.
Pasang dulu di tab <b>Pengaturan</b>, atau pembeli scan QRIS cetak di meja
kasir seperti biasa lalu tekan Sudah dibayar.</p>
<p class="kecil">Cek uang masuk di aplikasi merchant, baru tekan:</p>
<button class="utama" id="qris-sudah">✓ Sudah dibayar</button>
<button class="batal" id="qris-batal">Batal</button>
</div></div><script>
const rp=n=>"Rp"+n.toLocaleString("id-ID");
let produk=[],keranjang={},metode="tunai",pengaturan={};
const $=id=>document.getElementById(id);
async function api(path,opt){const r=await fetch(path,opt);const d=await r.json();
 if(!r.ok)throw new Error(d.error||r.status);return d}
async function muatProduk(){produk=await api("/api/produk?q="+encodeURIComponent($("cari").value));
 $("daftar").innerHTML=produk.map(p=>`<button class="kartu ${p.stok<=0?"habis":""}"
  onclick="tambah(${p.id})"><div>${p.nama}</div><div class="harga">${rp(p.harga)}</div>
  <div class="stok ${p.stok<=0?"habis-t":p.stok<=p.stok_min?"menipis":""}">
  ${p.stok<=0?"HABIS":"Stok "+p.stok}${p.stok>0&&p.stok<=p.stok_min?" · menipis":""}</div></button>`).join("");
 renderTabelProduk()}
function tambah(id){const p=produk.find(x=>x.id===id);if(!p||p.stok<=0)return;
 keranjang[id]=Math.min((keranjang[id]||0)+1,p.stok);renderKeranjang()}
function ubahQty(id,d){keranjang[id]=(keranjang[id]||0)+d;
 const p=produk.find(x=>x.id===id);if(keranjang[id]<=0)delete keranjang[id];
 if(p)keranjang[id]=Math.min(keranjang[id]||0,p.stok);renderKeranjang()}
function hitung(){let sub=0;for(const[id,q]of Object.entries(keranjang)){
 const p=produk.find(x=>x.id==id);if(p)sub+=p.harga*q}
 const dis=Math.round(sub*(+$("diskon").value||0)/100);
 const paj=Math.round((sub-dis)*(+$("pajak").value||0)/100);
 return{sub,dis,paj,total:sub-dis+paj}}
function renderKeranjang(){const ids=Object.keys(keranjang);
 $("keranjang").innerHTML=ids.length?ids.map(id=>{const p=produk.find(x=>x.id==id);
  return`<div class="baris"><div>${p.nama}<div class="kecil">${rp(p.harga)}</div></div>
  <div class="qty"><button onclick="ubahQty(${id},-1)">−</button> <b>${keranjang[id]}</b>
  <button onclick="ubahQty(${id},1)">+</button></div><b>${rp(p.harga*keranjang[id])}</b></div>`}).join("")
  :'<p class="kecil">Keranjang kosong. Ketuk produk untuk menambah.</p>';
 const t=hitung();$("ringkas").innerHTML=
  `<div class="baris"><span>Subtotal</span><span>${rp(t.sub)}</span></div>`+
  (t.dis?`<div class="baris"><span>Diskon</span><span>−${rp(t.dis)}</span></div>`:"")+
  (t.paj?`<div class="baris"><span>Pajak</span><span>${rp(t.paj)}</span></div>`:"");
 $("total").textContent=rp(t.total);
 const bayar=+$("dibayar").value||0;
 $("kembalian").textContent=metode==="tunai"&&bayar>0?
  (bayar>=t.total?"Kembalian: "+rp(bayar-t.total):"Kurang: "+rp(t.total-bayar)):"";
 $("checkout").disabled=!ids.length}
$("cari").addEventListener("input",muatProduk);
["diskon","pajak","dibayar"].forEach(id=>$(id).addEventListener("input",renderKeranjang));
document.querySelectorAll(".bayar button").forEach(b=>b.onclick=()=>{
 metode=b.dataset.m;document.querySelectorAll(".bayar button").forEach(x=>
 x.classList.toggle("pilih",x===b));renderKeranjang()});
async function prosesCheckout(){try{const t=hitung();
 const hasil=await api("/api/checkout",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({items:Object.entries(keranjang).map(([id,q])=>({produk_id:+id,qty:q})),
 metode,dibayar:+$("dibayar").value||t.total,
 diskon_persen:+$("diskon").value||0,pajak_persen:+$("pajak").value||0})});
 keranjang={};$("dibayar").value="";await muatProduk();renderKeranjang();
 $("pesan").innerHTML=`<div class="peringatan">Transaksi #${hasil.id} berhasil. `+
  (hasil.kembalian?`Kembalian <b>${rp(hasil.kembalian)}</b>. `:"")+
  `<button onclick="cetakStruk(${hasil.id})">Cetak struk</button></div>`;
 window._struk=hasil}catch(e){$("pesan").innerHTML=`<div class="peringatan">${e.message}</div>`}}
$("checkout").onclick=()=>{if(metode!=="qris"){prosesCheckout();return}
 // QRIS statis: tampilkan QR toko besar + nominal, konfirmasi manual.
 $("qris-jumlah").textContent=rp(hitung().total);
 const ada=!!pengaturan.qris_gambar;
 $("qris-gambar-besar").hidden=!ada;$("qris-belum").hidden=ada;
 if(ada)$("qris-gambar-besar").src=pengaturan.qris_gambar;
 $("qris-modal").hidden=false};
$("qris-sudah").onclick=()=>{$("qris-modal").hidden=true;prosesCheckout()};
$("qris-batal").onclick=()=>{$("qris-modal").hidden=true};
const escAwal=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
$("lebar-struk").value=localStorage.getItem("lebar-struk")||"58";
$("lebar-struk").addEventListener("change",e=>
 localStorage.setItem("lebar-struk",e.target.value));
function renderStruk(s){const lebar=$("lebar-struk").value;
 const toko=s.toko||pengaturan||{};
 $("cetak").innerHTML=`<div id="struk" class="lebar-${lebar}">`+
 `<center><b>${escAwal(toko.nama_toko||"Warung Saya")}</b><br>`+
 (toko.alamat?escAwal(toko.alamat)+"<br>":"")+
 (toko.telepon?"Telp/WA: "+escAwal(toko.telepon)+"<br>":"")+
 `Struk #${s.id} · ${s.metode.toUpperCase()}<br>`+
 `${(s.waktu||"").replace("T"," ")}</center><hr>`+
 s.items.map(i=>`${escAwal(i.nama)}<br>${i.qty} x ${rp(i.harga)}`+
  `<span class="kanan">${rp(i.qty*i.harga)}</span><br>`).join("")+
 `<hr>Subtotal<span class="kanan">${rp(s.subtotal)}</span><br>`+
 (s.diskon?`Diskon<span class="kanan">-${rp(s.diskon)}</span><br>`:"")+
 (s.pajak?`Pajak<span class="kanan">${rp(s.pajak)}</span><br>`:"")+
 `<b>Total<span class="kanan">${rp(s.total)}</span></b><br>`+
 `Dibayar<span class="kanan">${rp(s.dibayar)}</span><br>`+
 `Kembalian<span class="kanan">${rp(s.kembalian)}</span>`+
 `<hr><center>${escAwal(toko.catatan_struk||"Terima kasih!")}</center></div>`;
 window.print()}
async function cetakStruk(id){try{
 const s=(window._struk&&window._struk.id===id)?window._struk
  :await api("/api/transaksi/"+id);
 renderStruk(s)}catch(e){alert(e.message)}}
function renderTabelProduk(){const semua=produk;
 $("tabel-produk").innerHTML="<tr><th>Produk</th><th>SKU</th><th>Harga</th><th>Stok</th><th></th></tr>"+
 semua.map(p=>`<tr><td>${p.nama}<div class="kecil">${p.kategori}</div></td><td>${p.sku||"-"}</td>
 <td>${rp(p.harga)}</td><td class="${p.stok<=0?"habis-t":p.stok<=p.stok_min?"menipis":""}">${p.stok}</td>
 <td><button onclick="editProduk(${p.id})">Ubah</button>
 <button onclick="hapusProduk(${p.id})">Hapus</button></td></tr>`).join("");
 const menipis=semua.filter(p=>p.stok<=p.stok_min);
 $("peringatan").innerHTML=menipis.length?`<div class="peringatan"><b>Stok menipis/habis:</b> `+
  menipis.map(p=>`${p.nama} (${p.stok})`).join(", ")+"</div>":""}
function editProduk(id){const p=produk.find(x=>x.id===id);if(!p)return;
 $("p-id").value=p.id;$("p-nama").value=p.nama;$("p-sku").value=p.sku||"";
 $("p-barcode").value=p.barcode||"";$("p-harga").value=p.harga;$("p-stok").value=p.stok;
 $("p-min").value=p.stok_min;$("p-kat").value=p.kategori;window.scrollTo(0,0)}
async function hapusProduk(id){if(!confirm("Hapus produk ini?"))return;
 await api("/api/produk/hapus",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({id})});muatProduk()}
$("simpan-produk").onclick=async()=>{try{await api("/api/produk",{method:"POST",
 headers:{"Content-Type":"application/json"},body:JSON.stringify({
 id:$("p-id").value||null,nama:$("p-nama").value,sku:$("p-sku").value,
 barcode:$("p-barcode").value,harga:+$("p-harga").value,stok:+$("p-stok").value,
 stok_min:+$("p-min").value||5,kategori:$("p-kat").value||"Umum"})});
 $("p-id").value="";$("p-nama").value="";muatProduk()}catch(e){alert(e.message)}};
const esc=s=>String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
$("csv-file").addEventListener("change",async e=>{const f=e.target.files[0];
 if(f)$("csv-teks").value=await f.text()});
$("import-csv").onclick=async()=>{try{const h=await api("/api/produk/import",
 {method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({csv:$("csv-teks").value})});
 $("hasil-import").innerHTML=`<div class="peringatan"><b>${h.masuk} produk masuk</b> `+
  `(${h.baru} baru, ${h.diperbarui} diperbarui), ${h.dilewati} baris dilewati.`+
  (h.kesalahan.length?"<br>"+h.kesalahan.map(k=>
   `Baris ${k.baris??"-"}: ${esc(k.alasan)}`).join("<br>"):"")+"</div>";
 muatProduk()}catch(e){$("hasil-import").innerHTML=
  `<div class="peringatan">${esc(e.message)}</div>`}};
const tglISO=d=>d.toLocaleDateString("sv-SE");
function rentangPreset(v){const kini=new Date();
 if(v==="semua")return{dari:"",sampai:""};
 if(v==="kemarin"){const k=new Date(kini);k.setDate(k.getDate()-1);
  return{dari:tglISO(k),sampai:tglISO(k)}}
 const n=+v||0;const awal=new Date(kini);awal.setDate(awal.getDate()-n);
 if(n>0)awal.setDate(awal.getDate()+1);
 return{dari:tglISO(awal),sampai:tglISO(kini)}}
function pasangPreset(idWadah,idDari,idSampai,muat){
 document.querySelectorAll("#"+idWadah+" button").forEach(b=>b.onclick=()=>{
  document.querySelectorAll("#"+idWadah+" button").forEach(x=>
   x.classList.toggle("pilih",x===b));
  const r=rentangPreset(b.dataset.hari);
  $(idDari).value=r.dari;$(idSampai).value=r.sampai;muat()})}
async function muatLaporan(){const dari=$("lap-dari").value,
 sampai=$("lap-sampai").value;
 const qs=dari||sampai?`?dari=${dari}&sampai=${sampai}`:"";
 const l=await api("/api/laporan"+qs);
 $("lap-dari").value=l.dari;$("lap-sampai").value=l.sampai;
 $("export-laporan").href="/api/export/laporan.csv?dari="+l.dari+"&sampai="+l.sampai;
 $("export-riwayat-lap").href="/api/export/riwayat.csv?dari="+l.dari+"&sampai="+l.sampai;
 let unduhHtml=$("export-laporan-html");
 if(!unduhHtml){unduhHtml=document.createElement("a");
  unduhHtml.id="export-laporan-html";unduhHtml.className="unduh";
  unduhHtml.textContent="⬇ Unduh laporan rapi (HTML, siap cetak/PDF)";
  $("export-laporan").after(unduhHtml)}
 unduhHtml.href="/api/export/laporan.html?dari="+l.dari+"&sampai="+l.sampai;
 const maks=Math.max(1,...l.per_metode_detail.map(d=>d.total));
 $("laporan").innerHTML=
 `<h2 style="margin:0">Laporan ${l.dari===l.sampai?l.dari:l.dari+" s.d. "+l.sampai}</h2>
 <div class="kartu-ringkas">
 <div class="ringkas"><div class="angka">${rp(l.omzet)}</div><div class="label">Omzet</div></div>
 <div class="ringkas"><div class="angka">${l.transaksi}</div><div class="label">Transaksi</div></div>
 <div class="ringkas"><div class="angka">${rp(l.rata_rata)}</div><div class="label">Rata-rata / transaksi</div></div>
 <div class="ringkas"><div class="angka">${l.item_terjual}</div><div class="label">Item terjual</div></div></div>
 <h3>Per metode bayar</h3>`+(l.per_metode_detail.length?
  l.per_metode_detail.map(d=>`<div class="baris"><span style="min-width:90px">
   <b>${d.metode.toUpperCase()}</b><div class="kecil">${d.transaksi} transaksi</div></span>
   <span class="bilah"><i style="width:${Math.round(d.total/maks*100)}%"></i></span>
   <b>${rp(d.total)}</b></div>`).join("")
  :'<p class="kecil">Belum ada penjualan pada periode ini.</p>')+
 `<h3>Produk terlaris</h3>`+(l.terlaris.length?
  "<table><tr><th>#</th><th>Produk</th><th>Qty</th><th>Nilai</th></tr>"+
  l.terlaris.map((t,i)=>`<tr><td>${i+1}</td><td>${esc(t.nama)}</td>
   <td>${t.qty} pcs</td><td><b>${rp(t.nilai)}</b></td></tr>`).join("")+"</table>"
  :'<p class="kecil">-</p>')+
 (l.per_hari.length>1?`<h3>Omzet per hari</h3>`+l.per_hari.map(h=>
  `<div class="baris"><span>${h.tanggal}</span>
   <span class="kecil">${h.transaksi} transaksi</span><b>${rp(h.omzet)}</b></div>`).join(""):"")+
 (l.stok_menipis.length?`<div class="peringatan"><b>Stok menipis:</b> `+
  l.stok_menipis.map(p=>`${esc(p.nama)} (${p.stok})`).join(", ")+"</div>":"")}
async function muatRiwayat(){const dari=$("rw-dari").value,
 sampai=$("rw-sampai").value,q=$("rw-cari").value.trim();
 const params=new URLSearchParams();
 if(dari)params.set("dari",dari);if(sampai)params.set("sampai",sampai);
 if(q)params.set("q",q);
 const qs=params.toString()?"?"+params:"";
 const r=await api("/api/riwayat"+qs);
 $("export-riwayat").href="/api/export/riwayat.csv"+qs;
 const total=r.reduce((s,t)=>s+t.total,0);
 $("rw-ringkas").textContent=r.length?
  `Menampilkan ${r.length} transaksi · total ${rp(total)}`:
  "Tidak ada transaksi pada filter ini.";
 let html="<tr><th>#</th><th>Waktu</th><th>Item</th><th>Metode</th><th>Total</th><th></th></tr>";
 let hariTerakhir="";
 for(const t of r){const hari=t.waktu.slice(0,10);
  if(hari!==hariTerakhir){hariTerakhir=hari;
   const sub=r.filter(x=>x.waktu.slice(0,10)===hari)
    .reduce((s,x)=>s+x.total,0);
   const n=r.filter(x=>x.waktu.slice(0,10)===hari).length;
   html+=`<tr class="subtotal-hari"><td colspan="4">${hari} · ${n} transaksi</td>
    <td>${rp(sub)}</td><td></td></tr>`}
  html+=`<tr><td>${t.id}</td><td>${t.waktu.replace("T"," ")}</td>
  <td>${t.items.map(i=>`${esc(i.nama)} x${i.qty}`).join(", ")}</td>
  <td>${t.metode.toUpperCase()}</td><td><b>${rp(t.total)}</b></td>
  <td><button onclick="cetakStruk(${t.id})">Cetak ulang</button>
  <button class="hapus-btn" onclick="hapusTransaksi(${t.id},${t.total})">Hapus</button></td></tr>`}
 $("tabel-riwayat").innerHTML=html}
async function hapusTransaksi(id,total){
 if(!confirm(`Hapus transaksi #${id} (${rp(total)})?\n`+
  "Stok produknya dikembalikan dan transaksi hilang dari laporan. "+
  "Tidak bisa dibatalkan."))return;
 try{await api("/api/transaksi/hapus",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify({id})});
  await muatProduk();muatRiwayat()}catch(e){alert(e.message)}}
async function hapusRiwayatMassal(semua){
 const dari=$("hapus-dari").value,sampai=$("hapus-sampai").value;
 if(!semua&&(!dari||!sampai)){alert("Pilih tanggal dari dan sampai dulu.");return}
 const lingkup=semua?"SEMUA riwayat transaksi":
  `riwayat ${dari} s.d. ${sampai}`;
 if(!confirm(`Hapus ${lingkup}?\nProduk & pengaturan toko tidak ikut terhapus. `+
  "Tidak bisa dibatalkan — export CSV dulu kalau ragu."))return;
 const ketik=prompt(`Konfirmasi terakhir: ketik HAPUS untuk menghapus ${lingkup}.`);
 if((ketik||"").trim().toUpperCase()!=="HAPUS"){
  $("pesan-hapus").innerHTML='<div class="peringatan">Dibatalkan: konfirmasi tidak cocok.</div>';return}
 try{const h=await api("/api/riwayat/hapus",{method:"POST",
  headers:{"Content-Type":"application/json"},body:JSON.stringify({
   semua,dari,sampai,konfirmasi:ketik,
   kembalikan_stok:$("hapus-kembalikan-stok").checked})});
  $("pesan-hapus").innerHTML=`<div class="peringatan">${h.dihapus} transaksi dihapus`+
   (h.stok_dikembalikan?", stok dikembalikan.":", stok tidak diubah.")+"</div>";
  await muatProduk();muatRiwayat()}catch(e){
  $("pesan-hapus").innerHTML=`<div class="peringatan">${esc(e.message)}</div>`}}
pasangPreset("preset-laporan","lap-dari","lap-sampai",muatLaporan);
pasangPreset("preset-riwayat","rw-dari","rw-sampai",muatRiwayat);
$("lap-terapkan").onclick=muatLaporan;
$("rw-terapkan").onclick=muatRiwayat;
$("rw-cari").addEventListener("input",()=>{clearTimeout(window._rwT);
 window._rwT=setTimeout(muatRiwayat,300)});
$("hapus-rentang").onclick=()=>hapusRiwayatMassal(false);
$("hapus-semua").onclick=()=>hapusRiwayatMassal(true);
$("cetak-laporan").onclick=()=>{document.body.classList.add("cetak-laporan");
 window.print();setTimeout(()=>document.body.classList.remove("cetak-laporan"),500)};
function tampilPengaturan(){const p=pengaturan;
 $("nama-toko-header").textContent=p.nama_toko||"kasir-lite";
 $("info-toko-header").textContent=[p.alamat,p.telepon].filter(Boolean).join(" · ");
 $("s-nama").value=p.nama_toko||"";$("s-alamat").value=p.alamat||"";
 $("s-telepon").value=p.telepon||"";$("s-catatan").value=p.catatan_struk||"";
 const ada=!!p.qris_gambar;
 $("s-qris-preview").hidden=!ada;$("s-qris-kosong").hidden=ada;
 $("hapus-qris").hidden=!ada;
 if(ada)$("s-qris-preview").src=p.qris_gambar}
async function muatPengaturan(){pengaturan=await api("/api/pengaturan");
 tampilPengaturan()}
async function simpanPengaturan(d){pengaturan=await api("/api/pengaturan",
 {method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify(d)});tampilPengaturan()}
$("simpan-pengaturan").onclick=async()=>{try{
 await simpanPengaturan({nama_toko:$("s-nama").value,alamat:$("s-alamat").value,
  telepon:$("s-telepon").value,catatan_struk:$("s-catatan").value});
 $("pesan-pengaturan").innerHTML='<div class="peringatan">Pengaturan tersimpan.</div>'}
 catch(e){$("pesan-pengaturan").innerHTML=
  `<div class="peringatan">${esc(e.message)}</div>`}};
$("s-qris-file").addEventListener("change",e=>{const f=e.target.files[0];
 if(!f)return;const r=new FileReader();
 r.onload=async()=>{try{await simpanPengaturan({qris_gambar:r.result});
  $("pesan-pengaturan").innerHTML=
   '<div class="peringatan">Gambar QRIS terpasang.</div>'}
  catch(err){$("pesan-pengaturan").innerHTML=
   `<div class="peringatan">${esc(err.message)}</div>`}};
 r.readAsDataURL(f)});
$("hapus-qris").onclick=async()=>{if(!confirm("Hapus gambar QRIS?"))return;
 await simpanPengaturan({qris_gambar:""})};
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{
 document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("aktif",x===b));
 ["kasir","produk","laporan","riwayat","pengaturan"].forEach(t=>$("tab-"+t).hidden=t!==b.dataset.tab);
 if(b.dataset.tab==="laporan")muatLaporan();if(b.dataset.tab==="riwayat")muatRiwayat();
 if(b.dataset.tab==="produk")muatProduk()});
document.addEventListener("keydown",e=>{
 if(e.key==="/"&&document.activeElement.tagName!=="INPUT"){e.preventDefault();$("cari").focus()}
 if(e.key==="F2"){e.preventDefault();$("checkout").click()}});
muatPengaturan().catch(()=>{});
muatProduk().then(renderKeranjang);
</script></body></html>"""

# ---------------------------------------------------------------- server

def buat_handler(db):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            n = int(self.headers.get("Content-Length", 0))
            if n > 5_000_000:
                raise ValueError("Isi permintaan terlalu besar (maks 5 MB)")
            return json.loads(self.rfile.read(n) or b"{}")

        def _body_csv(self):
            """CSV dari JSON {"csv": "..."} atau body mentah text/csv."""
            if "json" in self.headers.get("Content-Type", ""):
                return self._body().get("csv", "")
            n = int(self.headers.get("Content-Length", 0))
            if n > 5_000_000:
                raise ValueError("File CSV terlalu besar (maks 5 MB)")
            return self.rfile.read(n).decode("utf-8-sig")

        def _csv(self, teks, nama_file):
            body = ("\ufeff" + teks).encode("utf-8")  # BOM: Excel baca UTF-8
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition",
                             f'attachment; filename="{nama_file}"')
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            try:
                if u.path == "/":
                    body = HTML.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif u.path == "/api/produk":
                    q = parse_qs(u.query).get("q", [""])[0]
                    self._json(db.produk_list(q))
                elif u.path == "/api/pengaturan":
                    self._json(db.pengaturan())
                elif u.path == "/api/riwayat":
                    p = parse_qs(u.query)
                    self._json(db.riwayat(
                        limit=int(p.get("limit", ["500"])[0]),
                        dari=p.get("dari", [None])[0],
                        sampai=p.get("sampai", [None])[0],
                        q=p.get("q", [""])[0]))
                elif u.path == "/api/laporan":
                    p = parse_qs(u.query)
                    if p.get("dari") or p.get("sampai"):
                        self._json(db.laporan(p.get("dari", [None])[0],
                                               p.get("sampai", [None])[0]))
                    else:
                        self._json(db.laporan_harian(
                            p.get("tanggal", [None])[0]))
                elif u.path.startswith("/api/transaksi/"):
                    d = db.transaksi_detail(u.path.rsplit("/", 1)[1])
                    if d is None:
                        self._json({"error": "transaksi tidak ditemukan"}, 404)
                    else:
                        self._json(d)
                elif u.path == "/api/export/produk.csv":
                    self._csv(export_produk_csv(db.produk_list()),
                              "produk-kasir-lite.csv")
                elif u.path == "/api/export/riwayat.csv":
                    p = parse_qs(u.query)
                    self._csv(export_riwayat_csv(db.riwayat(
                        limit=100000, dari=p.get("dari", [None])[0],
                        sampai=p.get("sampai", [None])[0],
                        q=p.get("q", [""])[0])),
                        "riwayat-transaksi.csv")
                elif u.path in ("/api/export/laporan.csv",
                                "/api/export/laporan.html"):
                    p = parse_qs(u.query)
                    if p.get("dari") or p.get("sampai"):
                        lap = db.laporan(p.get("dari", [None])[0],
                                          p.get("sampai", [None])[0])
                    else:
                        lap = db.laporan_harian(p.get("tanggal", [None])[0])
                    rw = db.riwayat(limit=100000, dari=lap["dari"],
                                     sampai=lap["sampai"])
                    toko = db.pengaturan()
                    if u.path.endswith(".html"):
                        body = export_laporan_html(lap, rw, toko).encode()
                        self.send_response(200)
                        self.send_header("Content-Type",
                                         "text/html; charset=utf-8")
                        self.send_header(
                            "Content-Disposition",
                            f'attachment; filename="laporan-'
                            f'{lap["dari"]}-{lap["sampai"]}.html"')
                        self.send_header("Content-Length", str(len(body)))
                        self.end_headers()
                        self.wfile.write(body)
                    else:
                        self._csv(export_laporan_csv(lap, rw, toko),
                                  f"laporan-{lap['dari']}-{lap['sampai']}.csv")
                else:
                    self._json({"error": "tidak ditemukan"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 400)

        def do_POST(self):
            try:
                if self.path == "/api/produk/import":
                    self._json(db.import_produk_csv(self._body_csv()))
                    return
                d = self._body()
                if self.path == "/api/checkout":
                    self._json(db.checkout(d["items"], d["metode"],
                                            d.get("dibayar", 0),
                                            d.get("diskon_persen", 0),
                                            d.get("pajak_persen", 0)))
                elif self.path == "/api/produk":
                    if not d.get("nama") or int(d.get("harga", 0)) < 0:
                        raise ValueError("Nama dan harga produk wajib diisi")
                    self._json({"id": db.produk_simpan(d)})
                elif self.path == "/api/produk/hapus":
                    db.produk_hapus(d["id"])
                    self._json({"ok": True})
                elif self.path == "/api/pengaturan":
                    self._json(db.pengaturan_simpan(d))
                elif self.path == "/api/transaksi/hapus":
                    self._json(db.transaksi_hapus(
                        d["id"], d.get("kembalikan_stok", True)))
                elif self.path == "/api/riwayat/hapus":
                    # Hapus massal wajib konfirmasi ketik HAPUS (cek server,
                    # bukan cuma UI) supaya tidak terhapus tidak sengaja.
                    if str(d.get("konfirmasi", "")).strip().upper() != "HAPUS":
                        raise ValueError(
                            "Ketik HAPUS untuk mengonfirmasi hapus riwayat")
                    if d.get("semua"):
                        self._json(db.riwayat_bersihkan_semua(
                            d.get("kembalikan_stok", False)))
                    else:
                        self._json(db.riwayat_hapus_rentang(
                            d["dari"], d["sampai"],
                            d.get("kembalikan_stok", False)))
                else:
                    self._json({"error": "tidak ditemukan"}, 404)
            except (ValueError, KeyError) as e:
                self._json({"error": str(e)}, 400)
    return H

def main():
    ap = argparse.ArgumentParser(description="kasir-lite — POS offline UMKM")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=os.environ.get("KASIR_DB", "kasir.db"))
    a = ap.parse_args()
    db = DB(a.db)
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), buat_handler(db))
    print(f"kasir-lite jalan di http://127.0.0.1:{a.port}  (db: {a.db})")
    srv.serve_forever()

if __name__ == "__main__":
    main()
