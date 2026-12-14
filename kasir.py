#!/usr/bin/env python3
"""kasir-lite — aplikasi kasir (POS) offline untuk warung & UMKM Indonesia.

Python stdlib saja: http.server + sqlite3. Tanpa dependency, tanpa cloud,
tanpa akun. Jalankan:  python3 kasir.py [--port 8765] [--db kasir.db]
Lalu buka http://127.0.0.1:8765
"""
import argparse
import json
import os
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
"""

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
            cur = c.execute(
                "INSERT INTO transaksi(waktu,metode,subtotal,diskon,pajak,total,"
                "dibayar,kembalian) VALUES(?,?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), metode,
                 t["subtotal"], t["diskon"], t["pajak"], t["total"],
                 int(dibayar), kembalian))
            tid = cur.lastrowid
            for b in baris:
                c.execute("INSERT INTO transaksi_item(transaksi_id,produk_id,nama,"
                          "harga,qty) VALUES(?,?,?,?,?)",
                          (tid, b["produk_id"], b["nama"], b["harga"], b["qty"]))
                c.execute("UPDATE produk SET stok=stok-? WHERE id=?",
                          (b["qty"], b["produk_id"]))
        return {"id": tid, "items": baris, "metode": metode,
                "dibayar": int(dibayar), "kembalian": kembalian, **t}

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
input,select{font-size:17px;padding:12px;border:2px solid #b9c9bc;border-radius:10px;width:100%}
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
#struk{max-width:340px;margin:auto;background:#fff;padding:18px;font-family:monospace}
@media print{header,main>*{display:none}#cetak{display:block!important}}
</style></head><body>
<header><b>kasir-lite</b><nav>
<button data-tab="kasir" class="aktif">Kasir</button>
<button data-tab="produk">Produk &amp; Stok</button>
<button data-tab="laporan">Laporan</button>
<button data-tab="riwayat">Riwayat</button></nav></header>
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
<table id="tabel-produk" style="margin-top:12px"></table></section>
<section id="tab-laporan" hidden><div class="panel" id="laporan"></div></section>
<section id="tab-riwayat" hidden><table id="tabel-riwayat"></table></section>
<div id="cetak" hidden></div>
</main><script>
const rp=n=>"Rp"+n.toLocaleString("id-ID");
let produk=[],keranjang={},metode="tunai";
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
$("checkout").onclick=async()=>{try{const t=hitung();
 const hasil=await api("/api/checkout",{method:"POST",headers:{"Content-Type":"application/json"},
 body:JSON.stringify({items:Object.entries(keranjang).map(([id,q])=>({produk_id:+id,qty:q})),
 metode,dibayar:+$("dibayar").value||t.total,
 diskon_persen:+$("diskon").value||0,pajak_persen:+$("pajak").value||0})});
 keranjang={};$("dibayar").value="";await muatProduk();renderKeranjang();
 $("pesan").innerHTML=`<div class="peringatan">Transaksi #${hasil.id} berhasil. `+
  (hasil.kembalian?`Kembalian <b>${rp(hasil.kembalian)}</b>. `:"")+
  `<button onclick="cetakStruk(${hasil.id})">Cetak struk</button></div>`;
 window._struk=hasil}catch(e){$("pesan").innerHTML=`<div class="peringatan">${e.message}</div>`}};
function cetakStruk(){const s=window._struk;if(!s)return;
 $("cetak").innerHTML=`<div id="struk"><center><b>kasir-lite</b><br>Struk #${s.id} · ${s.metode.toUpperCase()}</center><hr>`+
 s.items.map(i=>`${i.nama}<br>${i.qty} x ${rp(i.harga)}<span style="float:right">${rp(i.qty*i.harga)}</span><br>`).join("")+
 `<hr>Subtotal<span style="float:right">${rp(s.subtotal)}</span><br>`+
 (s.diskon?`Diskon<span style="float:right">−${rp(s.diskon)}</span><br>`:"")+
 (s.pajak?`Pajak<span style="float:right">${rp(s.pajak)}</span><br>`:"")+
 `<b>Total<span style="float:right">${rp(s.total)}</span></b><br>`+
 `Dibayar<span style="float:right">${rp(s.dibayar)}</span><br>`+
 `Kembalian<span style="float:right">${rp(s.kembalian)}</span><hr><center>Terima kasih!</center></div>`;
 window.print()}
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
 $("tabel-riwayat").innerHTML="<tr><th>#</th><th>Waktu</th><th>Item</th><th>Metode</th><th>Total</th></tr>"+
 r.map(t=>`<tr><td>${t.id}</td><td>${t.waktu.replace("T"," ")}</td>
 <td>${t.items.map(i=>`${i.nama} x${i.qty}`).join(", ")}</td>
 <td>${t.metode.toUpperCase()}</td><td><b>${rp(t.total)}</b></td></tr>`).join("")}
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{
 document.querySelectorAll("nav button").forEach(x=>x.classList.toggle("aktif",x===b));
 ["kasir","produk","laporan","riwayat"].forEach(t=>$("tab-"+t).hidden=t!==b.dataset.tab);
 if(b.dataset.tab==="laporan")muatLaporan();if(b.dataset.tab==="riwayat")muatRiwayat();
 if(b.dataset.tab==="produk")muatProduk()});
document.addEventListener("keydown",e=>{
 if(e.key==="/"&&document.activeElement.tagName!=="INPUT"){e.preventDefault();$("cari").focus()}
 if(e.key==="F2"){e.preventDefault();$("checkout").click()}});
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
            return json.loads(self.rfile.read(n) or b"{}")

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
                elif u.path == "/api/riwayat":
                    self._json(db.riwayat())
                elif u.path == "/api/laporan":
                    self._json(db.laporan_harian())
                else:
                    self._json({"error": "tidak ditemukan"}, 404)
            except Exception as e:
                self._json({"error": str(e)}, 400)

        def do_POST(self):
            try:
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
