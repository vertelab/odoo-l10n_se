#!/usr/bin/env python3
"""Create products from the invoice line texts and backfill product_id.

Run in the Odoo shell:

    odoo shell -d <db> --no-http -c /etc/odoo/odoo.conf < generate_products.py

The demo company's invoices are all free-text lines -- no product is
linked anywhere. This script groups the lines by their text, creates one
product per group (using the [CODE] prefix as default_code when the text
has one), and links the lines to it.

What it deliberately skips:
  * lines with no text at all (mostly vendor invoices on the customs and
    freight account -- they cannot be matched on text)
  * personnel costs (pension premiums, travel) -- the line text is a
    person's name, not a product
  * invoice references on account 3960

Prices are the median of the observed price_unit. The demo data has
randomised amounts, so the median is a starting value, not a truth.
"""
import collections
import re

# `env` is injected by the Odoo shell; ruff cannot see it.
# ruff: noqa: F821

# The demo company's id. The script used to hardcode 14, which was the id
# on the database it was written against; on a rebuilt database the demo
# company has another id and the script silently found 0 lines. Resolve it
# by xmlid instead, and fall back to 14 only if the xmlid is missing.
COMPANY = (env.ref('l10n_se_demo_company.company').id
           if env.ref('l10n_se_demo_company.company', raise_if_not_found=False)
           else 14)

# Radtexter som ALDRIG ska bli produkter.
# 7331 = personalförsäkringar (personnamn), 7332 = resor,
# 7210/7220 = löner, 3960 = fakturareferenser (inte varor)
SKIP_ACCOUNTS = {'7210', '7220', '7331', '7332', '7390', '3960'}
SKIP_WORDS = {'pension', 'premium', 'lön', 'salary', 'semester',
              'traktamente', 'faktura inv', 'invoice inv'}

# Fraktrader blir tjänsteprodukter
SERVICE_CODES = {
    'Frakt Sverige': ('TJN-FRAKTS', 160.00),
    'Frakt Norge': ('TJN-FRAKTN', 1756.80),
    'Helpall': ('TJN-HELPALL', 130.00),
}


# dms_oca_fixes creates a folder per product and uses the name as the
# folder name; '/' and friends are rejected by check_name(). Product names
# are display text, not identity, so the unsafe characters are replaced.
NAME_UNSAFE = re.compile(r'[/\\:*?"<>|]')


def normalise(text):
    """Radtext -> produktnamn. Tar bort [KOD]-prefix och kollapsar space."""
    if not text:
        return ''
    # [RSK5886400] Sanicubic ... -> Sanicubic ...
    t = re.sub(r'^\s*\[[^\]]+\]\s*', '', text)
    # Ta bort [NRF ...]-infix
    t = re.sub(r'\s*\[NRF[^\]]*\]', '', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return NAME_UNSAFE.sub('-', t)


def extract_code(text):
    """Plocka ut [KOD] ur radtexten."""
    if not text:
        return None
    m = re.search(r'\[([A-Za-z0-9]+)\]', text)
    return m.group(1) if m else None


print("reading invoice lines...", flush=True)
# Only invoice lines. The first version counted every product line in the
# company -- including the 50 000 payroll and journal lines -- which made
# the coverage figure (89.7%) meaningless: invoices were already fully
# linked, the denominator was wrong.
INVOICE_LINES = [
    ('company_id', '=', COMPANY),
    ('display_type', '=', 'product'),
    ('move_id.move_type', 'in',
     ('out_invoice', 'in_invoice', 'out_refund', 'in_refund')),
]
lines = env['account.move.line'].search(INVOICE_LINES)
print("%d lines" % len(lines), flush=True)

groups = collections.defaultdict(list)
skipped = collections.Counter()
for ln in lines:
    name = normalise(ln.name or '')
    if not name:
        skipped['tom text'] += 1
        continue
    acc = ln.account_id.code or ''
    low = name.lower()
    if acc in SKIP_ACCOUNTS or any(w in low for w in SKIP_WORDS):
        skipped['personalkostnad'] += 1
        continue
    groups[name].append(ln)

print("%d groups, %d skipped" % (len(groups), sum(skipped.values())), flush=True)
for k, v in skipped.items():
    print("  skipped %s: %d" % (k, v), flush=True)

# Bygg produktförslag
proposals = []
for name, lns in groups.items():
    # Only lines that are still unlinked need a product. A second run must
    # not propose products for lines that already have one.
    lns = [ln for ln in lns if not ln.product_id]
    if not lns:
        continue
    prices = sorted(ln.price_unit for ln in lns if ln.price_unit)
    if not prices:
        continue
    median = prices[len(prices) // 2]
    codes = [extract_code(ln.name) for ln in lns]
    code = next((c for c in codes if c), None)
    if name in SERVICE_CODES:
        code, median = SERVICE_CODES[name]
        ptype = 'service'
    else:
        ptype = 'consu'
    if not code:
        code = 'GEN-%03d' % (len(proposals) + 1)
    proposals.append({
        'name': name, 'code': code, 'type': ptype,
        'price': round(median, 2), 'lines': lns,
    })

print("%d product proposals" % len(proposals), flush=True)

# Skapa produkter
Product = env['product.template']
created = 0
linked = 0
for p in proposals:
    existing = Product.search([('default_code', '=', p['code'])], limit=1)
    if existing:
        prod = existing
    else:
        prod = Product.create({
            'name': p['name'],
            'default_code': p['code'],
            'type': p['type'],
            'list_price': p['price'],
            'uom_id': env.ref('uom.product_uom_unit').id,
            'uom_po_id': env.ref('uom.product_uom_unit').id,
            'company_id': False,          # delad mellan bolag
            'taxes_id': [(5, 0, 0)],      # inga skatter (demodata saknar)
            'supplier_taxes_id': [(5, 0, 0)],
        })
        created += 1
    # Backfylla product_id på raderna. Batch per 500 so the flush does not
    # hold one huge write set; the demo DB has 70 000 lines and a single
    # flush at commit collided with the running Odoo service
    # (SerializationFailure: could not serialize access).
    #
    # The lines are re-read by id: the prefetched records hold a stale
    # product_id after a rollback, and filtering on that skipped lines that
    # a previous run had already linked.
    todo = [ln.id for ln in p['lines']]
    variant = prod.product_variant_id.id
    for i in range(0, len(todo), 500):
        chunk = todo[i:i + 500]
        env.cr.execute(
            "UPDATE account_move_line SET product_id = %s "
            "WHERE id = ANY(%s) AND product_id IS NULL",
            (variant, chunk))
        linked += env.cr.rowcount
        env.cr.commit()

env.cr.commit()
print("created %d products, linked %d lines" % (created, linked), flush=True)

# Verifiering
total = env['account.move.line'].search_count(INVOICE_LINES)
with_prod = env['account.move.line'].search_count(
    INVOICE_LINES + [('product_id', '!=', False)])
print("lines with product: %d / %d (%.1f%%)" % (
    with_prod, total, 100.0 * with_prod / total if total else 0), flush=True)
