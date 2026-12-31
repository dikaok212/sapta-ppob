#!/usr/bin/env python3
# SAPTA PPOB - Patcher format ekspor Excel laporan bulanan BUMDes
# Jalankan dari folder utama repository:
#   python update_excel_report.py
#
# Script ini hanya mengganti fungsi export_monthly_report_excel()
# di api/index.py. Bagian backend lainnya tidak diubah.

from pathlib import Path
import re
import sys

TARGET = Path("api/index.py")

NEW_FUNCTION = r'''@app.get("/api/reports/monthly/export.xlsx")
@login_required
def export_monthly_report_excel():
    """Ekspor laporan bulanan dengan format baku laporan keuangan BUMDes."""
    try:
        year = int(request.args.get("year", datetime.now(JAKARTA).year))
        month = int(request.args.get("month", datetime.now(JAKARTA).month))

        if not 1 <= month <= 12:
            return failure("Bulan tidak valid.")
        if not 2000 <= year <= 2100:
            return failure("Tahun tidak valid.")

        month_names = [
            "JANUARI", "FEBRUARI", "MARET", "APRIL", "MEI", "JUNI",
            "JULI", "AGUSTUS", "SEPTEMBER", "OKTOBER", "NOVEMBER", "DESEMBER"
        ]
        month_name = month_names[month - 1]
        start_date = date(year, month, 1)
        next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        end_date = next_month - timedelta(days=1)

        opening = fetch_one("""
            SELECT period_start, amount
            FROM opening_balances
            WHERE period_start <= %s
            ORDER BY period_start DESC
            LIMIT 1
        """, (start_date,))

        if opening:
            base_date = opening["period_start"]
            opening_amount = Decimal(str(opening["amount"]))
        else:
            base_date = date(1900, 1, 1)
            opening_amount = Decimal("0")

        previous = fetch_one("""
            SELECT
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'income'), 0) AS income,
                COALESCE(SUM(amount) FILTER (WHERE transaction_type = 'expense'), 0) AS expense
            FROM transactions
            WHERE transaction_date >= %s AND transaction_date < %s
        """, (base_date, start_date))

        opening_balance = (
            opening_amount
            + Decimal(str(previous["income"]))
            - Decimal(str(previous["expense"]))
        )

        rows = fetch_all("""
            SELECT
                t.transaction_date,
                t.transaction_type,
                t.description,
                t.amount
            FROM transactions t
            WHERE t.transaction_date >= %s AND t.transaction_date < %s
            ORDER BY t.transaction_date ASC, t.created_at ASC, t.id ASC
        """, (start_date, next_month))

        income_total = Decimal("0")
        expense_total = Decimal("0")
        running_balance = opening_balance

        wb = Workbook()
        ws = wb.active
        ws.title = month_name.title()

        # Judul dan identitas laporan sesuai format acuan BUMDes.
        for row, title in [
            (1, "LAPORAN KEUANGAN BUMDESA SAPTA UTAMA"),
            (2, "DESA MOJOPITU KECAMATAN SLAHUNG"),
            (3, f"TAHUN {year}"),
            (4, f"BULAN {month_name}"),
        ]:
            ws.merge_cells(start_row=row, start_column=2, end_row=row, end_column=7)
            ws.cell(row=row, column=2, value=title)

        # Header utama dibuat vertikal seperti format Excel contoh.
        for col in range(2, 8):
            ws.merge_cells(start_row=5, start_column=col, end_row=7, end_column=col)

        headers = [
            "NO", "TANGGAL", "URAIAN", "PENERIMAAN (Rp)",
            "PENGELUARAN (Rp)", "SALDO ANGGARAN (Rp)"
        ]
        for col, value in enumerate(headers, start=2):
            ws.cell(row=5, column=col, value=value)

        for col, value in enumerate(["a", "b", "c", "d", "e", "f"], start=2):
            ws.cell(row=8, column=col, value=value)

        first_data_row = 10
        row_num = first_data_row

        # Baris saldo bulan sebelumnya.
        ws.cell(row=row_num, column=2, value=1)
        ws.cell(row=row_num, column=3, value=start_date)
        ws.cell(row=row_num, column=4, value="Saldo bulan sebelumnya")
        ws.cell(row=row_num, column=5, value=float(opening_balance))
        ws.cell(row=row_num, column=7, value=float(opening_balance))
        row_num += 1

        # Rincian transaksi berurutan berdasarkan tanggal dan waktu pencatatan.
        for number, item in enumerate(rows, start=2):
            amount = Decimal(str(item["amount"]))
            tx_type = item["transaction_type"]

            ws.cell(row=row_num, column=2, value=number)
            ws.cell(row=row_num, column=3, value=item["transaction_date"])
            ws.cell(row=row_num, column=4, value=item["description"] or "-")

            if tx_type == "income":
                ws.cell(row=row_num, column=5, value=float(amount))
                income_total += amount
                running_balance += amount
            else:
                ws.cell(row=row_num, column=6, value=float(amount))
                expense_total += amount
                running_balance -= amount

            ws.cell(row=row_num, column=7, value=float(running_balance))
            row_num += 1

        closing_balance = opening_balance + income_total - expense_total

        total_row = row_num
        ws.cell(row=total_row, column=4, value="JUMLAH")
        ws.cell(row=total_row, column=5, value=float(income_total))
        ws.cell(row=total_row, column=6, value=float(expense_total))
        ws.cell(row=total_row, column=7, value=float(closing_balance))

        # Gaya tabel.
        navy = "1F4E78"
        pale_blue = "D9EAF7"
        pale_gray = "E7E6E6"
        white = "FFFFFF"
        thin = Side(style="thin", color="808080")
        medium = Side(style="medium", color="404040")
        border = Border(left=thin, right=thin, top=thin, bottom=thin)
        currency_format = '"Rp" #,##0;[Red]-"Rp" #,##0'

        for row in range(1, 5):
            cell = ws.cell(row=row, column=2)
            cell.font = Font(name="Arial", bold=True, size=14 if row == 1 else 11)
            cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 25
        ws.row_dimensions[2].height = 21
        ws.row_dimensions[3].height = 20
        ws.row_dimensions[4].height = 20

        for row in range(5, 8):
            for col in range(2, 8):
                cell = ws.cell(row=row, column=col)
                cell.fill = PatternFill("solid", fgColor=navy)
                cell.font = Font(name="Arial", bold=True, color=white, size=10)
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border = border

        ws.row_dimensions[5].height = 24
        ws.row_dimensions[6].height = 22
        ws.row_dimensions[7].height = 22

        for col in range(2, 8):
            cell = ws.cell(row=8, column=col)
            cell.font = Font(name="Arial", italic=True, size=9)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = Border(bottom=thin)

        for row in range(first_data_row, total_row + 1):
            for col in range(2, 8):
                cell = ws.cell(row=row, column=col)
                cell.font = Font(name="Arial", size=10, bold=(row == total_row))
                cell.border = border
                cell.alignment = Alignment(
                    horizontal="left" if col == 4 else
                               "center" if col in (2, 3) else "right",
                    vertical="center",
                    wrap_text=(col == 4)
                )

            ws.cell(row=row, column=3).number_format = "dd mmmm yyyy"
            for col in (5, 6, 7):
                ws.cell(row=row, column=col).number_format = currency_format

            if row == first_data_row:
                for col in range(2, 8):
                    ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor=pale_blue)

            if row == total_row:
                for col in range(2, 8):
                    ws.cell(row=row, column=col).fill = PatternFill("solid", fgColor=pale_gray)
                    ws.cell(row=row, column=col).border = Border(
                        left=thin, right=thin, top=medium, bottom=medium
                    )

        # Ruang tanda tangan tanpa nama, agar dapat diisi manual.
        sign_row = total_row + 3
        ws.merge_cells(start_row=sign_row, start_column=5, end_row=sign_row, end_column=7)
        ws.cell(
            row=sign_row, column=5,
            value=f"Mojopitu, {end_date.day} {month_name.title()} {year}"
        )
        ws.cell(row=sign_row, column=5).alignment = Alignment(horizontal="center")

        role_row = sign_row + 1
        ws.merge_cells(start_row=role_row, start_column=3, end_row=role_row, end_column=4)
        ws.merge_cells(start_row=role_row, start_column=5, end_row=role_row, end_column=7)
        ws.cell(row=role_row, column=3, value="Direktur BUMDes")
        ws.cell(row=role_row, column=5, value="Bendahara BUMDes")
        ws.cell(row=role_row, column=3).alignment = Alignment(horizontal="center")
        ws.cell(row=role_row, column=5).alignment = Alignment(horizontal="center")

        name_row = role_row + 5
        ws.merge_cells(start_row=name_row, start_column=3, end_row=name_row, end_column=4)
        ws.merge_cells(start_row=name_row, start_column=5, end_row=name_row, end_column=7)
        ws.cell(row=name_row, column=3, value="(............................)")
        ws.cell(row=name_row, column=5, value="(............................)")
        ws.cell(row=name_row, column=3).alignment = Alignment(horizontal="center")
        ws.cell(row=name_row, column=5).alignment = Alignment(horizontal="center")

        # Lebar kolom dan pengaturan cetak A4 landscape.
        widths = {"A": 2, "B": 7, "C": 19, "D": 48, "E": 20, "F": 20, "G": 22}
        for column, width in widths.items():
            ws.column_dimensions[column].width = width

        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "B10"
        ws.print_area = f"B1:G{name_row}"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins.left = 0.25
        ws.page_margins.right = 0.25
        ws.page_margins.top = 0.45
        ws.page_margins.bottom = 0.45
        ws.page_margins.header = 0.2
        ws.page_margins.footer = 0.2
        ws.oddFooter.center.text = "BUMDesa Sapta Utama - Laporan Keuangan Bulanan"
        ws.oddFooter.right.text = "Halaman &P dari &N"

        output = BytesIO()
        wb.save(output)
        output.seek(0)

        filename = f"laporan_bumdes_sapta_utama_{year}_{month:02d}.xlsx"
        return send_file(
            output,
            as_attachment=True,
            download_name=filename,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    except ValueError:
        return failure("Parameter laporan tidak valid.")
    except Exception:
        app.logger.exception("Ekspor laporan Excel gagal.")
        return failure("Laporan Excel tidak dapat dibuat.", 500)
'''

def main():
    if not TARGET.exists():
        print("ERROR: Jalankan script dari folder utama repository SAPTA PPOB.")
        print("File yang dicari: api/index.py")
        sys.exit(1)

    source = TARGET.read_text(encoding="utf-8")
    start_marker = '@app.get("/api/reports/monthly/export.xlsx")'
    end_marker = "# ============================================================\n# ERROR HANDLER"

    start = source.find(start_marker)
    end = source.find(end_marker, start)

    if start < 0 or end < 0:
        print("ERROR: Blok ekspor tidak ditemukan. File tidak diubah.")
        sys.exit(1)

    backup = TARGET.with_suffix(".py.backup")
    backup.write_text(source, encoding="utf-8")

    updated = source[:start] + NEW_FUNCTION + "\n\n\n" + source[end:]
    TARGET.write_text(updated, encoding="utf-8")

    print("BERHASIL: api/index.py diperbarui.")
    print(f"Backup lama: {backup}")
    print("Silakan jalankan tes/deploy setelah memeriksa perubahan.")

if __name__ == "__main__":
    main()
