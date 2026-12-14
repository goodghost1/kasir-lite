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

    def riwayat(self, limit=50):
        with self._conn() as c:
            rows = c.execute("SELECT * FROM transaksi ORDER BY id DESC LIMIT ?",
                             (int(limit),)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["items"] = [dict(x) for x in c.execute(
                    "SELECT nama,harga,qty FROM transaksi_item WHERE transaksi_id=?",
                    (r["id"],)).fetchall()]
                out.append(d)
        return out

    def laporan_harian(self, tanggal=None):
        tanggal = tanggal or date.today().isoformat()
        with self._conn() as c:
            agg = c.execute(
                "SELECT COUNT(*) n, COALESCE(SUM(total),0) omzet FROM transaksi"
                " WHERE date(waktu)=?", (tanggal,)).fetchone()
            per_metode = {r["metode"]: r["s"] for r in c.execute(
                "SELECT metode, SUM(total) s FROM transaksi WHERE date(waktu)=?"
                " GROUP BY metode", (tanggal,)).fetchall()}
            terlaris = [dict(r) for r in c.execute(
                "SELECT ti.nama, SUM(ti.qty) qty, SUM(ti.qty*ti.harga) nilai"
                " FROM transaksi_item ti JOIN transaksi t ON t.id=ti.transaksi_id"
                " WHERE date(t.waktu)=? GROUP BY ti.nama ORDER BY qty DESC LIMIT 5",
                (tanggal,)).fetchall()]
            menipis = [dict(r) for r in c.execute(
                "SELECT nama,stok,stok_min FROM produk WHERE stok<=stok_min"
                " ORDER BY stok").fetchall()]
        return {"tanggal": tanggal, "transaksi": agg["n"], "omzet": agg["omzet"],
                "per_metode": per_metode, "terlaris": terlaris, "stok_menipis": menipis}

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

def export_laporan_csv(lap):
    """Laporan harian -> CSV ringkas (bagian, nama, nilai)."""
    baris = [["ringkasan", "tanggal", lap["tanggal"]],
             ["ringkasan", "transaksi", lap["transaksi"]],
             ["ringkasan", "omzet", lap["omzet"]]]
    for metode in ("tunai", "qris", "kartu"):
        baris.append(["per_metode", metode, lap["per_metode"].get(metode, 0)])
    for t in lap["terlaris"]:
        baris.append(["terlaris", t["nama"], f"{t['qty']} pcs / {t['nilai']}"])
    for p in lap["stok_menipis"]:
        baris.append(["stok_menipis", p["nama"], p["stok"]])
    return _csv_teks(["bagian", "nama", "nilai"], baris)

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
@media print{body{background:#fff}header,main>*,#qris-modal{display:none!important}
#cetak{display:block!important}@page{margin:0}}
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
<section id="tab-laporan" hidden><div class="panel" id="laporan"></div>
<a class="unduh" href="/api/export/laporan.csv" download>⬇ Export laporan hari ini (CSV)</a>
<a class="unduh" href="/api/export/riwayat.csv" download>⬇ Export riwayat transaksi (CSV)</a>
</section>
<section id="tab-riwayat" hidden>
<a class="unduh" href="/api/export/riwayat.csv" download>⬇ Export riwayat transaksi (CSV)</a>
<table id="tabel-riwayat"></table></section>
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
async function muatLaporan(){const l=await api("/api/laporan");
 $("laporan").innerHTML=`<h2>Laporan ${l.tanggal}</h2>
 <div class="total" style="text-align:left">${rp(l.omzet)}</div>
 <p>${l.transaksi} transaksi · Tunai ${rp(l.per_metode.tunai||0)} ·
 QRIS ${rp(l.per_metode.qris||0)} · Kartu ${rp(l.per_metode.kartu||0)}</p>
 <h3>Produk terlaris</h3>`+(l.terlaris.length?l.terlaris.map(t=>
 `<div class="baris"><span>${t.nama}</span><span>${t.qty} pcs · ${rp(t.nilai)}</span></div>`).join("")
 :'<p class="kecil">Belum ada penjualan hari ini.</p>')+
 (l.stok_menipis.length?`<div class="peringatan"><b>Stok menipis:</b> `+
  l.stok_menipis.map(p=>`${p.nama} (${p.stok})`).join(", ")+"</div>":"")}
async function muatRiwayat(){const r=await api("/api/riwayat");
 $("tabel-riwayat").innerHTML="<tr><th>#</th><th>Waktu</th><th>Item</th><th>Metode</th><th>Total</th><th></th></tr>"+
 r.map(t=>`<tr><td>${t.id}</td><td>${t.waktu.replace("T"," ")}</td>
 <td>${t.items.map(i=>`${esc(i.nama)} x${i.qty}`).join(", ")}</td>
 <td>${t.metode.toUpperCase()}</td><td><b>${rp(t.total)}</b></td>
 <td><button onclick="cetakStruk(${t.id})">Cetak ulang</button></td></tr>`).join("")}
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
                    self._json(db.riwayat())
                elif u.path == "/api/laporan":
                    self._json(db.laporan_harian())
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
                    self._csv(export_riwayat_csv(db.riwayat(limit=100000)),
                              "riwayat-transaksi.csv")
                elif u.path == "/api/export/laporan.csv":
                    tanggal = parse_qs(u.query).get("tanggal", [None])[0]
                    lap = db.laporan_harian(tanggal)
                    self._csv(export_laporan_csv(lap),
                              f"laporan-{lap['tanggal']}.csv")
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
