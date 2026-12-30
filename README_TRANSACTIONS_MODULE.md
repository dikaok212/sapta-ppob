# SAPTA PPOB — Modul Transaksi Kas

Tahap ini menambahkan service transaksi biasa ke `backend/services/transactions.py`.

## Fungsi
- `list_transactions(...)`: daftar transaksi dengan filter tanggal, jenis, kategori, limit, dan offset.
- `create_transaction(data)`: membuat pemasukan/pengeluaran dan memvalidasi kesesuaian kategori.
- `delete_transaction(transaction_id)`: menghapus transaksi biasa saja; transaksi talangan awal dan pengembalian talangan dilindungi.
- `transaction_summary(start_date, end_date)`: ringkasan pemasukan, pengeluaran, selisih, dan jumlah transaksi.

## Cara memasang
Ekstrak ZIP di direktori utama repository. Folder `backend/services/` akan ditambahkan. Jangan mengganti `api/index.py` pada tahap ini; service ini belum dipasang ke route API.

## Catatan
Modul memakai schema V1 yang sudah dibuat di Neon: `transactions`, `categories`, dan `fund_advances`. Tidak membutuhkan perubahan SQL.
