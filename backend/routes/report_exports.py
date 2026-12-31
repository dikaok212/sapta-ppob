
import os
from io import BytesIO
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from flask import Blueprint, request, session, send_file, jsonify

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle
)
from reportlab.lib.units import mm


report_export_bp = Blueprint("report_export", __name__)

JAKARTA = ZoneInfo("Asia/Jakarta")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()


def db():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL belum dikonfigurasi.")

    return psycopg.connect(
        DATABASE_URL,
        row_factory=dict_row,
        connect_timeout=10,
        sslmode="require"
    )


def money(value):
    amount = Decimal(str(value or 0))
    return "Rp " + format(amount, ",.0f").replace(",", ".")


def report_data(year, month):
    start_date = date(year, month, 1)

    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)

    end_date = next_month - timedelta(days=1)

    with db() as conn:
        with conn.cursor() as cur:

            cur.execute("""
                SELECT period_start, amount
                FROM opening_balances
                WHERE period_start <= %s
                ORDER BY period_start DESC
                LIMIT 1
            """, (start_date,))

            opening = cur.fetchone()

            if opening:
                base_date = opening["period_start"]
                opening_amount = Decimal(str(opening["amount"]))
            else:
                base_date = date(1900, 1, 1)
                opening_amount = Decimal("0")

            cur.execute("""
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
            """, (base_date, start_date))

            previous = cur.fetchone()

            balance_before = (
                opening_amount
                + Decimal(str(previous["income"]))
                - Decimal(str(previous["expense"]))
            )

            cur.execute("""
                SELECT
                    t.id,
                    t.transaction_date,
                    t.transaction_type,
                    t.description,
                    t.amount,
                    t.reference_number,
                    c.name AS category_name
                FROM transactions t
                LEFT JOIN categories c ON c.id = t.category_id
                WHERE t.transaction_date >= %s
                  AND t.transaction_date < %s
                ORDER BY
                    t.transaction_date ASC,
                    t.created_at ASC,
                    t.id ASC
            """, (start_date, next_month))

            transactions = cur.fetchall()

    income_total = Decimal("0")
    expense_total = Decimal("0")
    running_balance = balance_before

    category_map = {}
    ledger = []

    for row in transactions:
        amount = Decimal(str(row["amount"]))
        transaction_type = row["transaction_type"]
        category_name = row["category_name"] or "Tanpa kategori"

        key = (transaction_type, category_name)

        if key not in category_map:
            category_map[key] = {
                "category_name": category_name,
                "transaction_type": transaction_type,
                "transaction_count": 0,
                "total_amount": Decimal("0")
            }

        category_map[key]["transaction_count"] += 1
        category_map[key]["total_amount"] += amount

        if transaction_type == "income":
            income_total += amount
            running_balance += amount
        else:
            expense_total += amount
            running_balance -= amount

        ledger.append({
            "date": row["transaction_date"],
            "description": row["description"],
            "category": category_name,
            "type": transaction_type,
            "amount": amount,
            "balance": running_balance
        })

    income_categories = []
    expense_categories = []

    for item in category_map.values():
        if item["transaction_type"] == "income":
            income_categories.append(item)
        else:
            expense_categories.append(item)

    income_categories.sort(key=lambda x: x["category_name"].lower())
    expense_categories.sort(key=lambda x: x["category_name"].lower())

    return {
        "year": year,
        "month": month,
        "start_date": start_date,
        "end_date": end_date,
        "opening_balance": balance_before,
        "total_income": income_total,
        "total_expense": expense_total,
        "closing_balance": balance_before + income_total - expense_total,
        "income_categories": income_categories,
        "expense_categories": expense_categories,
        "transactions": ledger
    }


def create_excel(data):
    wb = Workbook()
    ws = wb.active
    ws.title = "Laporan Bulanan"

    navy = "14263D"
    blue = "244A70"
    light_blue = "EAF1F7"
    green = "E6F3ED"
    red = "F9EAEA"
    white = "FFFFFF"

    thin_gray = Side(style="thin", color="D9E0E7")

    ws.merge_cells("A1:F1")
    ws["A1"] = "LAPORAN KEUANGAN BUMDes SAPTA UTAMA"
    ws["A1"].font = Font(size=16, bold=True, color=white)
    ws["A1"].fill = PatternFill("solid", fgColor=navy)
    ws["A1"].alignment = Alignment(horizontal="center")
    ws.row_dimensions[1].height = 30

    ws.merge_cells("A2:F2")
    ws["A2"] = (
        f"Unit PPOB · Periode "
        f"{data['start_date'].strftime('%B %Y')}"
    )
    ws["A2"].font = Font(size=11, italic=True, color=blue)
    ws["A2"].alignment = Alignment(horizontal="center")

    ws.append([])
    ws.append(["RINGKASAN KEUANGAN"])
    ws["A4"].font = Font(bold=True, color=white)
    ws["A4"].fill = PatternFill("solid", fgColor=blue)

    summary = [
        ("Saldo awal", data["opening_balance"]),
        ("Total pemasukan", data["total_income"]),
        ("Total pengeluaran", data["total_expense"]),
        ("Saldo akhir", data["closing_balance"])
    ]

    for label, value in summary:
        ws.append([label, float(value)])
        row = ws.max_row
        ws.cell(row, 1).font = Font(bold=True)
        ws.cell(row, 2).number_format = '"Rp" #,##0.00'
        ws.cell(row, 2).alignment = Alignment(horizontal="right")

    ws.append([])
    ws.append(["REKAP PEMASUKAN PER KATEGORI"])
    ws[f"A{ws.max_row}"].font = Font(bold=True, color=white)
    ws[f"A{ws.max_row}"].fill = PatternFill("solid", fgColor=blue)

    ws.append(["Kategori", "Jumlah transaksi", "Total nominal"])

    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True, color=white)
        cell.fill = PatternFill("solid", fgColor=navy)

    for item in data["income_categories"]:
        ws.append([
            item["category_name"],
            item["transaction_count"],
            float(item["total_amount"])
        ])
        ws.cell(ws.max_row, 3).number_format = '"Rp" #,##0.00'

    ws.append([
        "TOTAL PEMASUKAN",
        sum(x["transaction_count"] for x in data["income_categories"]),
        float(data["total_income"])
    ])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.cell(ws.max_row, 3).font = Font(bold=True)
    ws.cell(ws.max_row, 3).number_format = '"Rp" #,##0.00'

    ws.append([])
    ws.append(["REKAP PENGELUARAN PER KATEGORI"])
    ws[f"A{ws.max_row}"].font = Font(bold=True, color=white)
    ws[f"A{ws.max_row}"].fill = PatternFill("solid", fgColor=blue)

    ws.append(["Kategori", "Jumlah transaksi", "Total nominal"])

    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True, color=white)
        cell.fill = PatternFill("solid", fgColor=navy)

    for item in data["expense_categories"]:
        ws.append([
            item["category_name"],
            item["transaction_count"],
            float(item["total_amount"])
        ])
        ws.cell(ws.max_row, 3).number_format = '"Rp" #,##0.00'

    ws.append([
        "TOTAL PENGELUARAN",
        sum(x["transaction_count"] for x in data["expense_categories"]),
        float(data["total_expense"])
    ])
    ws.cell(ws.max_row, 1).font = Font(bold=True)
    ws.cell(ws.max_row, 3).font = Font(bold=True)
    ws.cell(ws.max_row, 3).number_format = '"Rp" #,##0.00'

    ws.append([])
    ws.append(["RINCIAN TRANSAKSI BUKU KAS"])
    ws[f"A{ws.max_row}"].font = Font(bold=True, color=white)
    ws[f"A{ws.max_row}"].fill = PatternFill("solid", fgColor=blue)

    ws.append([
        "Tanggal",
        "Keterangan",
        "Kategori",
        "Pemasukan",
        "Pengeluaran",
        "Saldo berjalan"
    ])

    for cell in ws[ws.max_row]:
        cell.font = Font(bold=True, color=white)
        cell.fill = PatternFill("solid", fgColor=navy)
        cell.alignment = Alignment(horizontal="center")

    for item in data["transactions"]:
        income = (
            float(item["amount"])
            if item["type"] == "income"
            else None
        )
        expense = (
            float(item["amount"])
            if item["type"] == "expense"
            else None
        )

        ws.append([
            item["date"],
            item["description"],
            item["category"],
            income,
            expense,
            float(item["balance"])
        ])

        row = ws.max_row

        for col in (4, 5, 6):
            ws.cell(row, col).number_format = '"Rp" #,##0.00'

        ws.cell(row, 4).fill = PatternFill("solid", fgColor=green)
        ws.cell(row, 5).fill = PatternFill("solid", fgColor=red)

    widths = {
        "A": 20,
        "B": 42,
        "C": 28,
        "D": 20,
        "E": 20,
        "F": 22
    }

    for col, width in widths.items():
        ws.column_dimensions[col].width = width

    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None:
                cell.border = Border(bottom=thin_gray)
                cell.alignment = Alignment(
                    vertical="center",
                    wrap_text=True
                )

    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A{ws.max_row - len(data['transactions'])}:F{ws.max_row}"

    output = BytesIO()
    wb.save(output)
    output.seek(0)

    return output


def create_pdf(data):
    output = BytesIO()

    doc = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        rightMargin=12 * mm,
        leftMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm
    )

    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#14263D"),
        spaceAfter=5
    )

    subtitle_style = ParagraphStyle(
        "ReportSubtitle",
        parent=styles["Normal"],
        fontSize=9,
        alignment=TA_CENTER,
        textColor=colors.HexColor("#536579"),
        spaceAfter=12
    )

    heading_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#244A70"),
        spaceBefore=8,
        spaceAfter=5
    )

    story = []

    story.append(Paragraph(
        "LAPORAN KEUANGAN BUMDes SAPTA UTAMA",
        title_style
    ))

    story.append(Paragraph(
        "Unit PPOB · Periode "
        + data["start_date"].strftime("%B %Y"),
        subtitle_style
    ))

    summary_data = [
        ["Saldo awal", "Pemasukan", "Pengeluaran", "Saldo akhir"],
        [
            money(data["opening_balance"]),
            money(data["total_income"]),
            money(data["total_expense"]),
            money(data["closing_balance"])
        ]
    ]

    summary_table = Table(
        summary_data,
        colWidths=[65 * mm] * 4
    )

    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14263D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#EAF1F7")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D9E0E7")),
        ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D9E0E7")),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7)
    ]))

    story.append(summary_table)
    story.append(Spacer(1, 8))

    def category_section(title, items, total, color):
        story.append(Paragraph(title, heading_style))

        rows = [["Kategori", "Jumlah transaksi", "Total nominal"]]

        for item in items:
            rows.append([
                item["category_name"],
                str(item["transaction_count"]),
                money(item["total_amount"])
            ])

        rows.append([
            "TOTAL",
            str(sum(x["transaction_count"] for x in items)),
            money(total)
        ])

        table = Table(
            rows,
            colWidths=[125 * mm, 45 * mm, 55 * mm],
            repeatRows=1
        )

        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(color)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
            ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#EAF1F7")),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
            ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D9E0E7")),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5)
        ]))

        story.append(table)
        story.append(Spacer(1, 5))

    category_section(
        "REKAP PEMASUKAN PER KATEGORI",
        data["income_categories"],
        data["total_income"],
        "#27634E"
    )

    category_section(
        "REKAP PENGELUARAN PER KATEGORI",
        data["expense_categories"],
        data["total_expense"],
        "#8A4141"
    )

    story.append(Paragraph(
        "RINCIAN TRANSAKSI BUKU KAS",
        heading_style
    ))

    transaction_rows = [[
        "Tanggal",
        "Keterangan",
        "Kategori",
        "Pemasukan",
        "Pengeluaran",
        "Saldo berjalan"
    ]]

    for item in data["transactions"]:
        transaction_rows.append([
            item["date"].strftime("%d-%m-%Y"),
            str(item["description"])[:100],
            str(item["category"])[:50],
            money(item["amount"]) if item["type"] == "income" else "—",
            money(item["amount"]) if item["type"] == "expense" else "—",
            money(item["balance"])
        ])

    if not data["transactions"]:
        transaction_rows.append([
            "—",
            "Tidak ada transaksi pada periode ini",
            "—",
            "—",
            "—",
            "—"
        ])

    transaction_table = Table(
        transaction_rows,
        colWidths=[
            24 * mm,
            75 * mm,
            42 * mm,
            35 * mm,
            35 * mm,
            38 * mm
        ],
        repeatRows=1
    )

    transaction_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#14263D")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 7),
        ("ALIGN", (3, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D9E0E7")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [
            colors.white,
            colors.HexColor("#F5F8FB")
        ]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4)
    ]))

    story.append(transaction_table)

    doc.build(story)
    output.seek(0)

    return output


@report_export_bp.get("/api/reports/monthly/export")
def export_monthly_report():
    if not session.get("authenticated"):
        return jsonify({
            "success": False,
            "message": "Silakan login terlebih dahulu."
        }), 401

    try:
        year = int(request.args.get("year", datetime.now(JAKARTA).year))
        month = int(request.args.get("month", datetime.now(JAKARTA).month))
        file_format = request.args.get("format", "xlsx").lower()

        if not 2000 <= year <= 2100:
            return jsonify({
                "success": False,
                "message": "Tahun tidak valid."
            }), 400

        if not 1 <= month <= 12:
            return jsonify({
                "success": False,
                "message": "Bulan tidak valid."
            }), 400

        if file_format not in ("xlsx", "pdf"):
            return jsonify({
                "success": False,
                "message": "Format ekspor tidak didukung."
            }), 400

        data = report_data(year, month)
        filename_base = f"Laporan_SAPTA_PPOB_{year}_{month:02d}"

        if file_format == "xlsx":
            output = create_excel(data)

            return send_file(
                output,
                as_attachment=True,
                download_name=filename_base + ".xlsx",
                mimetype=(
                    "application/vnd.openxmlformats-officedocument."
                    "spreadsheetml.sheet"
                )
            )

        output = create_pdf(data)

        return send_file(
            output,
            as_attachment=True,
            download_name=filename_base + ".pdf",
            mimetype="application/pdf"
        )

    except ValueError:
        return jsonify({
            "success": False,
            "message": "Parameter laporan tidak valid."
        }), 400

    except Exception:
        import logging
        logging.exception("Ekspor laporan gagal.")

        return jsonify({
            "success": False,
            "message": "Laporan gagal diekspor. Periksa log server."
        }), 500
