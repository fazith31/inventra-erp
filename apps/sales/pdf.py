"""Commercial-grade PDF invoice generator using pure-Python ReportLab."""
import io
from xml.sax.saxutils import escape

from django.http import HttpResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def render_invoice_pdf_bytes(invoice) -> bytes:
    """Render an Invoice instance to PDF bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=16 * mm,
        leftMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "InvTitle",
        parent=styles["Heading1"],
        fontSize=20,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=4,
    )
    sub_style = ParagraphStyle(
        "InvSub", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#475569")
    )
    bold_style = ParagraphStyle("InvBold", parent=styles["Normal"], fontSize=9, leading=13)

    comp = invoice.company_snapshot or {}
    cust = invoice.customer_snapshot or {}
    currency = invoice.currency or "INR"

    elements = []

    header_data = [
        [
            Paragraph(f"<b>{escape(str(comp.get('name') or 'InventoryPro ERP'))}</b>", title_style),
            Paragraph(
                f"<b>TAX INVOICE</b><br/>"
                f"Invoice #: {escape(str(invoice.invoice_number))}<br/>"
                f"Date: {escape(str(invoice.invoice_date))}<br/>"
                f"Due Date: {escape(str(invoice.due_date or '—'))}<br/>"
                f"Status: {escape(invoice.get_payment_status_display().upper())}",
                sub_style,
            ),
        ]
    ]
    header_table = Table(header_data, colWidths=[110 * mm, 68 * mm])
    header_table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
                ("LINEBELOW", (0, 0), (-1, -1), 1, colors.HexColor("#2563eb")),
            ]
        )
    )
    elements.append(header_table)
    elements.append(Spacer(1, 8 * mm))

    party_data = [
        [
            Paragraph(
                f"<b>FROM</b><br/>"
                f"{escape(str(comp.get('legal_name') or comp.get('name') or ''))}<br/>"
                f"{escape(str(comp.get('address') or ''))}<br/>"
                f"Tax ID: {escape(str(comp.get('tax_registration') or '—'))}<br/>"
                f"{escape(str(comp.get('email') or ''))} {escape(str(comp.get('phone') or ''))}",
                bold_style,
            ),
            Paragraph(
                f"<b>BILL TO</b><br/>"
                f"{escape(str(cust.get('name') or ''))}<br/>"
                f"{escape(str(cust.get('company_name') or ''))}<br/>"
                f"{escape(str(cust.get('billing_address') or ''))}<br/>"
                f"Tax ID: {escape(str(cust.get('tax_id') or '—'))}<br/>"
                f"{escape(str(cust.get('email') or ''))} {escape(str(cust.get('phone') or ''))}",
                bold_style,
            ),
        ]
    ]
    party_table = Table(party_data, colWidths=[89 * mm, 89 * mm])
    party_table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    elements.append(party_table)
    elements.append(Spacer(1, 8 * mm))

    rows = [["SKU", "Item Description", "Qty", "Unit Price", "Disc.", "Tax %", "Total"]]
    for item in invoice.items.all():
        rows.append(
            [
                item.product_sku,
                item.product_name,
                f"{item.quantity:.2f}",
                f"{currency} {item.unit_price:.2f}",
                f"{item.discount_amount:.2f}",
                f"{item.tax_percentage:.2f}%",
                f"{currency} {item.line_total:.2f}",
            ]
        )

    item_table = Table(
        rows, colWidths=[24 * mm, 52 * mm, 16 * mm, 24 * mm, 18 * mm, 16 * mm, 28 * mm]
    )
    item_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("ALIGN", (2, 0), (-1, -1), "RIGHT"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(item_table)
    elements.append(Spacer(1, 6 * mm))

    totals_data = [
        ["Subtotal:", f"{currency} {invoice.subtotal:.2f}"],
        ["Discount:", f"- {currency} {invoice.discount_total:.2f}"],
        ["Tax:", f"{currency} {invoice.tax_total:.2f}"],
        ["Grand Total:", f"{currency} {invoice.grand_total:.2f}"],
        ["Amount Paid:", f"{currency} {invoice.amount_paid:.2f}"],
        ["Balance Due:", f"{currency} {invoice.balance_due:.2f}"],
    ]
    totals_table = Table(totals_data, colWidths=[40 * mm, 42 * mm], hAlign="RIGHT")
    totals_table.setStyle(
        TableStyle(
            [
                ("ALIGN", (0, 0), (-1, -1), "RIGHT"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"),
                ("FONTNAME", (0, 5), (-1, 5), "Helvetica-Bold"),
                ("LINEABOVE", (0, 3), (-1, 3), 0.8, colors.HexColor("#0f172a")),
                ("LINEBELOW", (0, 5), (-1, 5), 1, colors.HexColor("#2563eb")),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    elements.append(totals_table)

    if invoice.notes:
        elements.append(Spacer(1, 8 * mm))
        elements.append(Paragraph(f"<b>Notes:</b> {escape(str(invoice.notes))}", sub_style))

    elements.append(Spacer(1, 10 * mm))
    elements.append(
        Paragraph("Generated by InventoryPro ERP — Thank you for your business.", sub_style)
    )

    doc.build(elements)
    return buffer.getvalue()


def invoice_pdf_response(invoice) -> HttpResponse:
    pdf_bytes = render_invoice_pdf_bytes(invoice)
    response = HttpResponse(pdf_bytes, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{invoice.invoice_number}.pdf"'
    return response
