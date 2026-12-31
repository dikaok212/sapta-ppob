
"""Excel report export for SAPTA PPOB."""

from io import BytesIO
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from flask import Blueprint, request, session, send_file, jsonify
from openpyxl import Workbook
from openpyxl.styles import (
    Font,
    PatternFill,
    Border,
    Side,
    Alignment,
)
from openpyxl.utils import get_column_letter

from backend.database import get_db


excel_report_bp = Blueprint("excel_report", __name__)
JAKARTA = ZoneInfo("Asia/Jakarta")


def error_response(message, status=400):
    return jsonify({
        "success": False,
        "message": message
    }), status


def rupiah_format(cell):
    cell.number_format = '"Rp" #,##0.00;[Red]-"Rp" #,##0.00'


def style_header(ws, row_number=1):
    fill = PatternFill("solid", fgColor="17365D")

    for cell in ws[row_number]:
        cell.fill = fill
        cell.font = Font(
            name="Aptos",
            bold=True,
            color="FFFFFF"
        )
        cell.alignment = Alignment(
            horizontal="center",
            vertical="center",
            wrap_text=True
        )


def apply_table_style(ws):
    thin = Side(style="thin", color="D9E2F3")

    for row in ws.iter_rows():
        for cell in row:
            cell.border = Border(
                bottom=thin
            )
            cell.alignment = Alignment(
                vertical="center"
            )


def set_widths(ws, widths):
    for column, width in widths.items():
        ws.column_dimensions[column].width = width


@excel_report_bp.get("/api/reports/monthly/excel")
def export_monthly_excel():
    if not session.get("authenticated"):
        return error_response(
            "Silakan login terlebih dahulu.",
            401
        )

    try:
        current_date = datetime.now(JAKARTA).date()

        year = int(
            request.args.get("year", current_date.year)
        )
        month = int(
            request.args.get("month", current_date.month)
        )

        if not 2000 <= year <= 2100:
            return error_response("Tahun tidak valid.")

        if not 1 <= month <= 12:
            return error_response("Bulan tidak valid.")

        start_date = date(year, month, 1)

        if month == 12:
            next_month = date(year + 1, 1, 1)
        else:
            next_month = date(year, month + 1, 1)

        end_date = next_month - timedelta(days=1)

        with get_db() as conn:
            opening = conn.execute(
                """
                SELECT period_start, amount
                FROM opening_balances
                WHERE period_start <= %s
                ORDER BY period_start DESC
                LIMIT 1
                """,
                (start_date,)
            ).fetchone()

            if opening:
                base_date = opening["period_start"]
                opening_amount = Decimal(
                    str(opening["amount"])
                )
            else:
                base_date = date(1900, 1, 1)
                opening_amount = Decimal("0")

            previous = conn.execute(
                """
                SELECT
                    COALESCE(
                        SUM(amount) FILTER (
                            WHERE transaction_type = 'income'
                        ), 0
                    ) AS income,

                    COALESCE(
                        SUM(amount) FILTER (
                            WHERE transaction_type = 'expense'
                        ), 0
                    ) AS expense

                FROM transactions
                WHERE transaction_date >= %s
                  AND transaction_date < %s
                """,
                (base_date, start_date)
            ).fetchone()

            previous_income = Decimal(
                str(previous["income"])
            )
            previous_expense = Decimal(
                str(previous["expense"])
            )

            opening_balance = (
                opening_amount
                + previous_income
                - previous_expense
            )

            transactions = conn.execute(
                """
                SELECT
                    t.transaction_date,
                    t.transaction_type,
                    t.description,
                    t.amount,
                    t.reference_number,
                    t.notes,
                    c.name AS category_name

                FROM transactions t

                LEFT JOIN categories c
                    ON c.id = t.category_id

                WHERE t.transaction_date >= %s
                  AND t.transaction_date < %s

                ORDER BY
                    t.transaction_date ASC,
                    t.created_at ASC,
                    t.id ASC
                """,
                (start_date, next_month)
            ).fetchall()

        income_total = Decimal("0")
        expense_total = Decimal("0")
        running_balance = opening_balance

        category_map = {}
        ledger_rows = []

        for item in transactions:
            amount = Decimal(str(item["amount"]))
            transaction_type = item["transaction_type"]

            category_name = (
                item["category_name"] or "Tanpa kategori"
            )

            key = (
                transaction_type,
                category_name
            )

            if key not in category_map:
                category_map[key] = {
                    "type": transaction_type,
                    "name": category_name,
                    "count": 0,
                    "total": Decimal("0")
                }

            category_map[key]["count"] += 1
            category_map[key]["total"] += amount

            income_amount = None
            expense_amount = None

            if transaction_type == "income":
                income_total += amount
                running_balance += amount
                income_amount = float(amount)
            else:
                expense_total += amount
                running_balance -= amount
                expense_amount = float(amount)

            ledger_rows.append({
                "date": item["transaction_date"],
                "description": item["description"],
                "category": category_name,
                "income": income_amount,
                "expense": expense_amount,
                "balance": float(running_balance),
                "reference": item["reference_number"] or "",
                "notes": item["notes"] or ""
            })

        closing_balance = (
            opening_balance
            + income_total
            - expense_total
        )

        # ----------------------------------------------------
        # WORKBOOK
        # ----------------------------------------------------

        wb = Workbook()

        ws_summary = wb.active
        ws_summary.title = "Ringkasan"

        ws_category = wb.create_sheet("Rekap Kategori")
        ws_ledger = wb.create_sheet("Rincian Buku Kas")

        period_label = (
            start_date.strftime("%B %Y")
        )

        # ----------------------------------------------------
        # SHEET 1: RINGKASAN
        # ----------------------------------------------------

        ws_summary.merge_cells("A1:D1")
        ws_summary["A1"] = "LAPORAN KEUANGAN SAPTA PPOB"
        ws_summary["A1"].font = Font(
            size=16,
            bold=True,
            color="FFFFFF"
        )
        ws_summary["A1"].fill = PatternFill(
            "solid",
            fgColor="17365D"
        )
        ws_summary["A1"].alignment = Alignment(
            horizontal="center"
        )

        ws_summary.merge_cells("A2:D2")
        ws_summary["A2"] = (
            "BUMDes Sapta Utama Mojopitu"
        )
        ws_summary["A2"].font = Font(
            bold=True,
            size=12
        )
        ws_summary["A2"].alignment = Alignment(
            horizontal="center"
        )

        ws_summary.merge_cells("A3:D3")
        ws_summary["A3"] = (
            f"Periode: {period_label}"
        )
        ws_summary["A3"].alignment = Alignment(
            horizontal="center"
        )

        summary_data = [
            ["Keterangan", "Nominal (Rp)"],
            ["Saldo awal", float(opening_balance)],
            ["Total pemasukan", float(income_total)],
            ["Total pengeluaran", float(expense_total)],
            ["Saldo akhir", float(closing_balance)]
        ]

        start_row = 5

        for row_index, row_data in enumerate(
            summary_data,
            start=start_row
        ):
            for col_index, value in enumerate(
                row_data,
                start=1
            ):
                ws_summary.cell(
                    row=row_index,
                    column=col_index,
                    value=value
                )

        style_header(ws_summary, start_row)

        for row in range(start_row + 1, start_row + 5):
            rupiah_format(ws_summary.cell(row, 2))

        ws_summary["A11"] = "Keterangan:"
        ws_summary["A11"].font = Font(bold=True)

        ws_summary["A12"] = (
            "Saldo awal adalah saldo kas sebelum periode laporan."
        )
        ws_summary["A13"] = (
            "Saldo akhir = saldo awal + pemasukan - pengeluaran."
        )

        set_widths(ws_summary, {
            "A": 42,
            "B": 22,
            "C": 18,
            "D": 18
        })

        ws_summary.freeze_panes = "A6"

        # ----------------------------------------------------
        # SHEET 2: REKAP KATEGORI
        # ----------------------------------------------------

        ws_category.merge_cells("A1:E1")
        ws_category["A1"] = (
            f"REKAP KATEGORI - {period_label}"
        )
        ws_category["A1"].font = Font(
            size=14,
            bold=True,
            color="FFFFFF"
        )
        ws_category["A1"].fill = PatternFill(
            "solid",
            fgColor="17365D"
        )
        ws_category["A1"].alignment = Alignment(
            horizontal="center"
        )

        category_headers = [
            "Jenis transaksi",
            "Kategori",
            "Jumlah transaksi",
            "Total nominal (Rp)"
        ]

        for col, value in enumerate(
            category_headers,
            start=1
        ):
            ws_category.cell(
                row=3,
                column=col,
                value=value
            )

        style_header(ws_category, 3)

        sorted_categories = sorted(
            category_map.values(),
            key=lambda x: (
                x["type"],
                x["name"].lower()
            )
        )

        row_number = 4

        for item in sorted_categories:
            type_label = (
                "Pemasukan"
                if item["type"] == "income"
                else "Pengeluaran"
            )

            ws_category.cell(
                row=row_number,
                column=1,
                value=type_label
            )
            ws_category.cell(
                row=row_number,
                column=2,
                value=item["name"]
            )
            ws_category.cell(
                row=row_number,
                column=3,
                value=item["count"]
            )
            ws_category.cell(
                row=row_number,
                column=4,
                value=float(item["total"])
            )

            rupiah_format(
                ws_category.cell(row_number, 4)
            )

            row_number += 1

        if row_number == 4:
            ws_category.cell(
                row=4,
                column=1,
                value="Tidak ada transaksi"
            )

        set_widths(ws_category, {
            "A": 20,
            "B": 36,
            "C": 20,
            "D": 24
        })

        ws_category.freeze_panes = "A4"
        ws_category.auto_filter.ref = (
            f"A3:D{max(3, row_number - 1)}"
        )

        # ----------------------------------------------------
        # SHEET 3: RINCIAN BUKU KAS
        # ----------------------------------------------------

        ws_ledger.merge_cells("A1:H1")
        ws_ledger["A1"] = (
            f"RINCIAN BUKU KAS - {period_label}"
        )
        ws_ledger["A1"].font = Font(
            size=14,
            bold=True,
            color="FFFFFF"
        )
        ws_ledger["A1"].fill = PatternFill(
            "solid",
            fgColor="17365D"
        )
        ws_ledger["A1"].alignment = Alignment(
            horizontal="center"
        )

        ledger_headers = [
            "Tanggal",
            "Keterangan",
            "Kategori",
            "Pemasukan (Rp)",
            "Pengeluaran (Rp)",
            "Saldo berjalan (Rp)",
            "Nomor referensi",
            "Catatan"
        ]

        for col, value in enumerate(
            ledger_headers,
            start=1
        ):
            ws_ledger.cell(
                row=3,
                column=col,
                value=value
            )

        style_header(ws_ledger, 3)

        ws_ledger.cell(
            row=4,
            column=2,
            value="SALDO AWAL"
        )
        ws_ledger.cell(
            row=4,
            column=6,
            value=float(opening_balance)
        )
        rupiah_format(ws_ledger.cell(4, 6))

        row_number = 5

        for item in ledger_rows:
            ws_ledger.cell(
                row=row_number,
                column=1,
                value=item["date"]
            )
            ws_ledger.cell(
                row=row_number,
                column=2,
                value=item["description"]
            )
            ws_ledger.cell(
                row=row_number,
                column=3,
                value=item["category"]
            )
            ws_ledger.cell(
                row=row_number,
                column=4,
                value=item["income"]
            )
            ws_ledger.cell(
                row=row_number,
                column=5,
                value=item["expense"]
            )
            ws_ledger.cell(
                row=row_number,
                column=6,
                value=item["balance"]
            )
            ws_ledger.cell(
                row=row_number,
                column=7,
                value=item["reference"]
            )
            ws_ledger.cell(
                row=row_number,
                column=8,
                value=item["notes"]
            )

            ws_ledger.cell(
                row=row_number,
                column=1
            ).number_format = "dd mmm yyyy"

            for col in (4, 5, 6):
                rupiah_format(
                    ws_ledger.cell(row_number, col)
                )

            row_number += 1

        total_row = row_number + 1

        ws_ledger.cell(
            row=total_row,
            column=2,
            value="TOTAL"
        )
        ws_ledger.cell(
            row=total_row,
            column=4,
            value=float(income_total)
        )
        ws_ledger.cell(
            row=total_row,
            column=5,
            value=float(expense_total)
        )
        ws_ledger.cell(
            row=total_row,
            column=6,
            value=float(closing_balance)
        )

        for col in range(2, 7):
            ws_ledger.cell(
                row=total_row,
                column=col
            ).font = Font(bold=True)

        for col in (4, 5, 6):
            rupiah_format(
                ws_ledger.cell(total_row, col)
            )

        set_widths(ws_ledger, {
            "A": 16,
            "B": 42,
            "C": 28,
            "D": 20,
            "E": 20,
            "F": 22,
            "G": 24,
            "H": 36
        })

        ws_ledger.freeze_panes = "A4"
        ws_ledger.auto_filter.ref = (
            f"A3:H{max(3, row_number - 1)}"
        )

        # ----------------------------------------------------
        # FINAL FORMATTING
        # ----------------------------------------------------

        for ws in wb.worksheets:
            apply_table_style(ws)
            ws.sheet_view.showGridLines = False

        output = BytesIO()
        wb.save(output)
        output.seek(0)

        filename = (
            f"SAPTA_PPOB_Laporan_{year}_{month:02d}.xlsx"
        )

        return send_file(
            output,
            as_attachment=True,
            download_name=filename,
            mimetype=(
                "application/vnd.openxmlformats-officedocument."
                "spreadsheetml.sheet"
            )
        )

    except ValueError:
        return error_response(
            "Parameter laporan tidak valid."
        )

    except Exception:
        return error_response(
            "Gagal membuat laporan Excel.",
            500
        )
