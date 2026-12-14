# Panduan Kasir Lite di Windows (HP + PC satu Wi-Fi)

Untuk pemilik warung/UMKM. Tidak perlu bisa coding.

## Sekali saja: pasang Python

1. Buka https://www.python.org/downloads/windows/ dan unduh Python 3.
2. Jalankan installernya.
3. Di layar pertama, **centang "Add python.exe to PATH"**, lalu Install.
   Tanpa centang ini, kasir tidak bisa jalan dari file pembuka.

## Sekali saja: ambil kasirnya

1. Buka https://github.com/goodghost1/kasir-lite
2. Klik tombol hijau **Code** lalu **Download ZIP**.
3. Klik kanan file ZIP-nya, pilih **Extract All**, simpan di folder yang
   gampang dicari, misalnya `Dokumen\kasir-lite`.
   Jangan jalankan dari dalam ZIP, harus diekstrak dulu.

## Tiap hari: mulai kasir

1. Buka folder kasir-lite, klik dua kali **Mulai-Kasir.bat**.
2. Kalau Windows Firewall bertanya, centang **Private networks** saja
   (jangan Public), lalu klik **Allow access**. Ini yang mengizinkan HP
   di Wi-Fi toko membuka kasir. Tanpa izin ini HP tidak akan bisa masuk.
3. Jendela hitam menampilkan alamat kasir (misalnya
   `http://192.168.1.10:8765`) dan PIN login. **Jangan tutup jendela
   itu selama kasir dipakai.** Menutupnya = kasir mati.
4. Di PC, buka alamat itu di browser. Untuk HP: klik tombol **HP/PC**
   di aplikasi, pindai QR-nya pakai kamera HP, masukkan PIN.
   HP harus tersambung ke Wi-Fi yang sama dengan PC.

Selesai. Transaksi dari HP dan PC memakai stok dan riwayat yang sama.

## Biar tidak putus di tengah jualan

- Atur PC tidak tidur saat dicolok listrik: Settings, System, Power,
  atur Sleep menjadi **Never** saat plugged in. PC tidur = kasir HP putus.
- Pakai Wi-Fi toko yang berpassword. Jangan Wi-Fi publik, dan jangan
  meneruskan port kasir ke internet.

## Kalau HP tidak bisa membuka kasir

Cek berurutan, biasanya salah satu dari ini:

1. HP dan PC beda Wi-Fi, atau HP nyambung ke Wi-Fi tamu (guest).
   Wi-Fi tamu sering memisahkan perangkat, jadi pindah ke Wi-Fi utama.
2. Izin Firewall tadi ditolak atau cuma Public yang dicentang.
   Buka Windows Security, Firewall, Allow an app, izinkan Python
   untuk Private networks.
3. Alamat IP PC berubah setelah router restart. Lihat alamat terbaru
   di jendela hitam atau pindai ulang QR dari tombol HP/PC.
4. Jendela hitam tertutup atau PC tidur. Jalankan lagi Mulai-Kasir.bat.

## Backup data

Semua data ada di satu file database di folder kasir-lite. Sesekali
salin file itu ke flashdisk atau Google Drive. Kalau PC rusak, data
jualan tetap aman dan bisa dipasang di PC lain.

## Catatan jujur

Mode ini hanya untuk satu toko dalam satu Wi-Fi. Dari luar toko tidak
bisa dibuka, dan itu memang disengaja demi keamanan data penjualan.
Multi-cabang butuh versi cloud, belum ada di kasir-lite.
