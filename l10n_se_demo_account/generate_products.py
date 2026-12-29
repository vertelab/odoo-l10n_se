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

The sale/purchase flags are NOT decided here. They are derived in
``_account_demo_enrich_products()`` (l10n-se-demo-article-quality, design
D7), because they must reflect every invoice in the database -- this
script only sees the lines that exist the moment it runs, and it runs
once. What is set here is the floor: an expense is never saleable or
purchasable, whatever the invoices say. Do not "fix" that by moving the
flags here.
"""
import collections
import gzip
import json
import os
import re
import sys

# The script is piped into the Odoo shell, which does not put the module
# directory on sys.path and does not define __file__. Add the directory the
# script actually lives in -- found by walking up from the current file if
# __file__ exists, otherwise from the module's known install path.
if '__file__' in globals():
    HERE = os.path.dirname(os.path.abspath(__file__))
else:
    HERE = os.environ.get(
        'DEMO_MODULE_DIR', '/usr/share/odoo-l10n_se/l10n_se_demo_account')
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import article_classification as ac  # noqa: E402
from generate_articles import FIRST_NAMES  # noqa: E402

# `env` is injected by the Odoo shell; ruff cannot see it.
# ruff: noqa: F821

ARTICLES_PATH = os.path.join(HERE, 'data', 'articles.json.gz')


def load_articles():
    """The classification artefact: text -> class, key, rule, name."""
    if not os.path.exists(ARTICLES_PATH):
        print('saknar %s -- kör generate_articles.py först' % ARTICLES_PATH,
              flush=True)
        raise SystemExit(1)
    with gzip.open(ARTICLES_PATH, 'rt', encoding='utf-8') as f:
        return json.load(f)


ARTICLES = load_articles()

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
    raw = (ln.name or '').strip()
    if not raw:
        skipped['tom text'] += 1
        continue
    # The class and key come from the generated artefact, not from a
    # second guess here (design D1). A text the artefact does not know is
    # grouped on its normalised text, exactly as before.
    info = ARTICLES.get(raw)
    if info and info.get('key'):
        key = info['key']
        name = info.get('name') or normalise(raw)
        cls = info['class']
    else:
        # A text the artefact does not know is classified now, with the
        # module's own rules -- not turned into a product named after the
        # line. Without this, "Jimmy biltvätt" became a product.
        cls, key, _rule = ac.classify(raw, ln.account_id.code, FIRST_NAMES)
        name = ac.strip_period(raw)
        if not key:
            # The key is the stripped name, not the raw text (design D3):
            # "KIN" and "KIN december" are the same product, and a key that
            # kept the month made one product per month.
            key = 'TXT:' + normalise(name).casefold()
    if not name:
        skipped['tom text'] += 1
        continue
    groups[key].append((ln, name, cls, raw))

print("%d groups, %d skipped" % (len(groups), sum(skipped.values())), flush=True)
for k, v in skipped.items():
    print("  skipped %s: %d" % (k, v), flush=True)

# Bygg produktförslag. Nyckeln är klassningens nyckel (design D1), inte
# radtexten: "Google juni" och "Google maj" hamnar i samma grupp.
proposals = []
for key, entries in groups.items():
    # Only lines that are still unlinked need a product. A second run must
    # not propose products for lines that already have one.
    entries = [(ln, name, cls, raw) for ln, name, cls, raw in entries
               if not ln.product_id]
    if not entries:
        continue
    lns = [e[0] for e in entries]
    name = entries[0][1]
    cls = entries[0][2]
    prices = sorted(ln.price_unit for ln in lns if ln.price_unit)
    # An expense or a subscription has no price of its own: the amount
    # belongs to the line (a taxi ride, a month of Google), not to the
    # product. Without this the product took the median of every taxi ride
    # and every Google invoice -- a number that means nothing.
    median = prices[len(prices) // 2] if prices and cls == 'article' else 0.0

    if key.startswith('UTL-'):
        # An expense: one product per type, named what an expense report
        # shows -- "Biltvätt", not "Jimmy biltvätt". Never saleable or
        # purchasable (design D4).
        code = key
        name = ac.EXPENSE_TYPES.get(key.replace('UTL-', ''), 'Utlägg')
        ptype = 'service'
    elif key.startswith(('TJN-', 'FOR-')):
        code = key
        ptype = 'service' if key.startswith('TJN-') else 'consu'
    elif key.startswith('TXT:'):
        # Unclassified: the old behaviour, a generated code.
        code = None
        ptype = 'consu'
    else:
        code = key
        ptype = 'consu'

    if name in SERVICE_CODES:
        code, median = SERVICE_CODES[name]
        ptype = 'service'
    if not code:
        code = 'GEN-%03d' % (len(proposals) + 1)
    proposals.append({
        'name': name, 'code': code, 'type': ptype, 'class': cls,
        'price': round(median, 2), 'lines': lns,
    })

print("%d product proposals" % len(proposals), flush=True)

# Skapa produkter
Product = env['product.template']
created = 0
linked = 0
for p in proposals:
    # Match on the normalised name, not only on default_code (design D2):
    # GEN- codes are sequence numbers that differ between runs, so a code
    # lookup created a second product for the same text.
    norm = p['name'].strip().casefold()
    existing = Product.search([('default_code', '=', p['code'])], limit=1)
    if not existing:
        existing = Product.search(
            [('name', '=ilike', p['name'].strip())], limit=1)
    if existing:
        prod = existing
    else:
        # The flags follow the class, not Odoo's default (design D7).
        # An expense is only an expense: not saleable, not purchasable.
        is_expense = p['class'] == 'expense'
        # A consumable is bought, not sold: the office coffee is not a
        # product line on a customer invoice.
        is_consumable = p['class'] == 'consumable'
        vals = {
            'name': p['name'],
            'default_code': p['code'],
            'type': p['type'],
            'list_price': p['price'],
            'uom_id': env.ref('uom.product_uom_unit').id,
            'uom_po_id': env.ref('uom.product_uom_unit').id,
            # The demo company, not False: a shared product gets OdooBot as
            # responsible, and OdooBot belongs to another company -- the
            # create is rejected with "Incompatible companies on records".
            'company_id': COMPANY,
            # The responsible user defaults to OdooBot, which belongs to
            # another company; a product in the demo company cannot have
            # him. No responsible is a valid state.
            'responsible_id': False,
            'sale_ok': not (is_expense or is_consumable),
            'purchase_ok': not is_expense,
            'taxes_id': [(5, 0, 0)],      # inga skatter (demodata saknar)
            'supplier_taxes_id': [(5, 0, 0)],
        }
        # can_be_expensed comes from hr_expense. Without the module the
        # field does not exist and writing it would fail -- skip it rather
        # than crash (task 3.1b).
        if 'can_be_expensed' in Product._fields:
            vals['can_be_expensed'] = is_expense
        prod = Product.create(vals)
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
