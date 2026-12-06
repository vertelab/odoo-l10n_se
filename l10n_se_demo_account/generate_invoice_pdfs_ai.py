#!/usr/bin/env python3
"""Create a PDF per vendor bill and pack each quarter into a tar.gz.

Run in the Odoo shell:

    odoo shell -d <db> --no-http -c /etc/odoo/odoo.conf < generate_invoice_pdfs_ai.py

Set FORCE_PDF=1 to rebuild PDFs that already exist.

Why not render with Odoo's own report?
    _render_qweb_pdf starts a wkhtmltopdf process per invoice. A quarter
    with 556 invoices ran for over three minutes and blocked the worker.
    These PDFs are built in-process with reportlab -- milliseconds each --
    and shaped so account_invoice_ai can read them: it extracts the text
    with PyMuPDF and parses vendor, invoice number, dates and amounts.

What is produced, per quarter:
    one ir.attachment per vendor bill, named VENDOR_<move>.pdf, with
    res_model/res_id pointing at the move -- that is what
    account_invoice_ai's import wizard picks up
    one tar.gz with the same PDFs, attached to the quarter's demo.dataset
    row, so it can be downloaded and unpacked by hand

Only vendor bills (in_invoice) get a PDF. account_invoice_ai creates
vendor bills; a customer invoice has no meaning in that flow.

The demo data carries the amount on the line's balance (debit/credit),
not in price_unit/price_subtotal -- those are zero. The PDF reads the
balance, otherwise every line prints 0,00.
"""
import io
import os
import tarfile

# `env` is injected by the Odoo shell; ruff cannot see it.
# ruff: noqa: F821

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle)

COMPANY = env.ref('l10n_se_demo_company.company').id
FORCE = os.environ.get('FORCE_PDF') == '1'

styles = getSampleStyleSheet()
styles.add(ParagraphStyle('H1', fontSize=16, spaceAfter=8,
                          fontName='Helvetica-Bold'))
styles.add(ParagraphStyle('Small', fontSize=8, textColor=colors.grey))


def money(amount, currency):
    return ('%.2f %s' % (amount, currency)).replace('.', ',')


def build_pdf(move, vendor, currency):
    """A vendor bill as an external supplier would have sent it."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4,
                            leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm)
    story = [
        Paragraph(vendor.name or 'Leverantör', styles['H1']),
        Paragraph('%s<br/>%s %s<br/>%s' % (
            vendor.street or '', vendor.zip or '', vendor.city or '',
            vendor.country_id.name or ''), styles['Small']),
        Spacer(1, 8 * mm),
        Paragraph('FAKTURA', styles['H1']),
        Paragraph('Fakturanummer: <b>%s</b><br/>'
                  'Fakturadatum: %s<br/>'
                  'Förfallodatum: %s<br/>'
                  'Er referens: %s' % (
                      move.name,
                      move.invoice_date or move.date,
                      move.invoice_date_due or '',
                      move.ref or ''), styles['Normal']),
        Spacer(1, 6 * mm),
        Paragraph('Faktura till: %s' % (move.company_id.name or ''),
                  styles['Normal']),
        Spacer(1, 8 * mm),
    ]

    # The demo data has price_unit = 0 and price_subtotal = 0 on every
    # invoice line; the amount sits on the balance (debit/credit) of the
    # line. Read the balance, not the price fields, or the PDF prints 0,00.
    rows = [['Artikel', 'Beskrivning', 'Antal', 'À-pris', 'Summa']]
    for line in move.invoice_line_ids:
        if line.display_type != 'product':
            continue
        amount = line.balance or (line.debit - line.credit)
        qty = line.quantity or 1.0
        unit = amount / qty if qty else amount
        rows.append([
            line.product_id.default_code or '',
            (line.name or '')[:60],
            '%.2f' % qty,
            money(unit, currency.name),
            money(amount, currency.name),
        ])
    table = Table(rows, colWidths=[28 * mm, 72 * mm, 18 * mm, 26 * mm, 30 * mm])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#e8f0fa')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 8),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#cccccc')),
        ('ALIGN', (2, 0), (-1, -1), 'RIGHT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(table)
    story.append(Spacer(1, 6 * mm))

    totals = [
        ['Netto', money(move.amount_untaxed, currency.name)],
        ['Moms', money(move.amount_tax, currency.name)],
        ['Att betala', money(move.amount_total, currency.name)],
    ]
    tt = Table(totals, colWidths=[40 * mm, 40 * mm], hAlign='RIGHT')
    tt.setStyle(TableStyle([
        ('FONTSIZE', (0, 0), (-1, -1), 9),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('LINEABOVE', (0, -1), (-1, -1), 0.8, colors.black),
    ]))
    story.append(tt)
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(
        'Betalning till %s, %s' % (
            vendor.name or '',
            vendor.bank_ids[:1].acc_number if vendor.bank_ids else ''),
        styles['Small']))

    doc.build(story)
    return buf.getvalue()


Attachment = env['ir.attachment']
Dataset = env['demo.dataset']
total_pdf = 0
total_tar = 0

for ds in Dataset.search([('source', '=', 'account'),
                          ('state', '!=', 'empty')], order='sequence'):
    year, quarter = int(ds.year), int(ds.quarter)
    from datetime import date
    start = date(year, (quarter - 1) * 3 + 1, 1)
    end = (date(year + 1, 1, 1) if quarter == 4
           else date(year, quarter * 3 + 1, 1))
    moves = env['account.move'].search([
        ('company_id', '=', COMPANY),
        ('move_type', '=', 'in_invoice'),
        ('date', '>=', start),
        ('date', '<', end),
    ], order='date, name')
    if not moves:
        print('%s: inga leverantörsfakturor' % ds.name, flush=True)
        continue

    tar_buf = io.BytesIO()
    made = 0
    with tarfile.open(fileobj=tar_buf, mode='w:gz') as tar:
        for move in moves:
            filename = 'VENDOR_%s.pdf' % move.name.replace('/', '-')
            existing = Attachment.search([
                ('name', '=', filename),
                ('res_model', '=', 'account.move'),
                ('res_id', '=', move.id),
            ], limit=1)
            if existing and not FORCE:
                pdf = existing.raw
            else:
                if existing:
                    existing.unlink()
                pdf = build_pdf(move, move.partner_id, move.currency_id)
                Attachment.create({
                    'name': filename,
                    'raw': pdf,
                    'mimetype': 'application/pdf',
                    'res_model': 'account.move',
                    'res_id': move.id,
                })
                made += 1
            info = tarfile.TarInfo(filename)
            info.size = len(pdf)
            tar.addfile(info, io.BytesIO(pdf))

    tar_name = 'leverantorsfakturor_%s.tar.gz' % ds.name.lower()
    old = Attachment.search([
        ('name', '=', tar_name),
        ('res_model', '=', 'demo.dataset'),
        ('res_id', '=', ds.id),
    ])
    if old:
        old.unlink()
    Attachment.create({
        'name': tar_name,
        'raw': tar_buf.getvalue(),
        'mimetype': 'application/gzip',
        'res_model': 'demo.dataset',
        'res_id': ds.id,
    })
    env.cr.commit()
    total_pdf += made
    total_tar += 1
    print('%s: %d leverantörsfakturor, %d nya PDF:er, tar %d kB' % (
        ds.name, len(moves), made, len(tar_buf.getvalue()) // 1024), flush=True)

print('totalt: %d PDF:er, %d tar-filer' % (total_pdf, total_tar), flush=True)
