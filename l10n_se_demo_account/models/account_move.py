"""Account demo: load journal entries quarter by quarter.

The data is split into one JSON file per quarter (2024Q1..2027Q4). Each
file holds the moves for that quarter only. Loading is driven by
demo.dataset, which owns the sequence rule — this module only knows how
to turn a quarter's JSON into account.move records.
"""
import gzip
import json
import logging
import os
import re
import sys
from collections import Counter

from odoo import api, models

# The classifier lives beside the module, not inside the package: it is a
# plain script module, and generate_articles imports it by that name. Add
# the directory to sys.path once and import it the same way.
_MODULE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _MODULE_DIR not in sys.path:
    sys.path.insert(0, _MODULE_DIR)

from article_classification import (  # noqa: E402
    SUBSCRIPTION_SUPPLIERS, classify as _classify,
    strip_period as _strip_period)
from generate_articles import FIRST_NAMES  # noqa: E402

# The service codes, in the same shape generate_products.py uses. They are
# not imported from that script: it runs its whole body at import time
# (it is written for `odoo shell < script`), so importing it would load
# every quarter. The table is three entries and a comment; keeping it here
# is cheaper than making the script importable.
SERVICE_CODES = {
    'Frakt Sverige': ('TJN-FRAKTS', 160.00),
    'Frakt Norge': ('TJN-FRAKTN', 1756.80),
    'Helpall': ('TJN-HELPALL', 130.00),
}

_logger = logging.getLogger(__name__)

LOADER_VERSION = 'v11-products-and-quantities'

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data', 'datasets')
PRODUCTS_PATH = os.path.join(os.path.dirname(__file__), '..', 'data',
                             'products.json.gz')
# The line classification: one entry per distinct invoice line text, with
# the class and the key its product is grouped on (l10n-se-demo-article-
# quality, design D1). An expense line is linked to UTL-HOTELL, not to a
# product named after the person who paid for the hotel.
ARTICLES_PATH = os.path.join(os.path.dirname(__file__), '..', 'data',
                             'articles.json.gz')
# The prefix the classification gives an expense product (UTL-HOTELL,
# UTL-PARK, ...). It is the only class that is never saleable or
# purchasable, whatever the invoices say.
EXPENSE_PREFIX = 'UTL-'

# Article numbers sit in the invoice line text: "P00105: [MPR4NM] Motor...".
ARTNR = re.compile(r'\[([A-Z0-9]+)\]')
# Stock entries name the article after the document, in two shapes:
#   "WH/OUT/03582 - Name"                  (delivery)
#   "Quantity Pyramid volume - Name"       (a counted transfer)
WH_PREFIX = re.compile(
    r'^(?:WH/\w+/\d+|Quantity Pyramid volume)\s*-\s*', re.IGNORECASE)
# 1450 is "Stocks of finished goods" -- the balance the stock report must
# match. 1459 is "Change in stocks of finished goods", where the vendor
# bills book articles, and 1455 is the intermediate the stock journal moves
# through. The design originally said the stock value lived on 1459, which
# made the comparison off by the whole quarter's movement.
STOCK_BALANCE_ACCOUNT = '1450'
STOCK_MOVEMENT_ACCOUNT = '1459'
STOCK_ACCOUNTS = ('1450', '1455', '1459')
# A line whose amount deviates more than this from quantity x median price
# is flagged instead of being given a guessed quantity (design D9).
QUANTITY_TOLERANCE = 0.25
# dms_oca_fixes creates a folder per product and uses the label as the
# folder name; '/' and friends are rejected by check_name(). Labels are
# display text, not identity.
NAME_UNSAFE = re.compile(r'[/\\:*?"<>|]')


class AccountMove(models.Model):
    _inherit = 'account.move'

    # ------------------------------------------------------------------
    # Resolution helpers
    # ------------------------------------------------------------------

    @api.model
    def _account_demo_company(self):
        """The demo company — the one whose chart we load into."""
        return self.env.ref('l10n_se_demo_company.company')

    @api.model
    def _account_demo_account_by_code(self, code):
        """Find an l10n_se account by BAS code for the demo company.

        The chart template stores codes in code_store keyed by chart
        version. se_K2 uses key "3" (se uses "1", generic_coa uses "1"
        as well). Searching on the ORM `code` field returns nothing for
        se_K2 accounts, so the lookup goes through code_store across all
        keys present.
        """
        if not code:
            return False
        company = self._account_demo_company()
        code = self.CODE_OVERRIDE.get(code, code)
        self.env.cr.execute("""
            SELECT aa.id
              FROM account_account aa
              JOIN account_account_res_company_rel rel
                ON rel.account_account_id = aa.id
             WHERE rel.res_company_id = %s
               AND EXISTS (
                   SELECT 1 FROM jsonb_each_text(aa.code_store) AS kv(k, v)
                    WHERE kv.v = %s)
             LIMIT 1
        """, (company.id, code))
        row = self.env.cr.fetchone()
        if row:
            return row[0]
        # Not in the chart: fall back to the nearest parent BAS account.
        # SFA has industry-specific accounts (3011, 4011, 5614...) that the
        # standard K2 chart does not carry. Walking up the code keeps the
        # move balanced and the account class correct.
        for fallback in self._account_demo_fallback_codes(code):
            self.env.cr.execute("""
                SELECT aa.id
                  FROM account_account aa
                  JOIN account_account_res_company_rel rel
                    ON rel.account_account_id = aa.id
                 WHERE rel.res_company_id = %s
                   AND EXISTS (
                       SELECT 1 FROM jsonb_each_text(aa.code_store) AS kv(k, v)
                        WHERE kv.v = %s)
                 LIMIT 1
            """, (company.id, fallback))
            row = self.env.cr.fetchone()
            if row:
                return row[0]
        return False

    # Codes that have no counterpart in se_K2 at all. 8710/8750 are
    # resultatdisposition (year-end), which belongs to the closing flow,
    # not to running bookkeeping — map them to the tax allocation reserve
    # accounts so the move stays balanced and in the right class.
    CODE_OVERRIDE = {  # noqa: RUF012 - Odoo class attribute
        '8710': '8811',
        '8750': '8819',
    }

    @staticmethod
    def _account_demo_fallback_codes(code):
        """Candidate parent codes, most specific first.

        3011 -> 3010 -> 3000 -> 3001
        5614 -> 5610 -> 5600 -> 5611
        """
        if len(code) != 4 or not code.isdigit():
            return []
        candidates = [
            code[:3] + '0',      # 3011 -> 3010
            code[:2] + '00',     # 3010 -> 3000
            code[:1] + '000',    # 3000 -> 3000 (same)
        ]
        # Common chart members inside the same group
        group = code[:2]
        candidates += [f'{group}01', f'{group}02', f'{group}11']
        seen, out = set(), []
        for c in candidates:
            if c != code and c not in seen:
                seen.add(c)
                out.append(c)
        return out

    @api.model
    def _account_demo_tax_by_name(self, name):
        """Find a company tax by its name fragment."""
        if not name:
            return False
        tax = self.env['account.tax'].search([
            ('name', 'ilike', name),
            ('company_id', '=', self._account_demo_company().id),
        ], limit=1)
        return tax.id if tax else False

    @api.model
    def _account_demo_partner_by_ref(self, ref):
        """Resolve a DEMO-<id> reference to a demo partner."""
        if not ref:
            return False
        partner = self.env['res.partner'].search([('ref', '=', ref)], limit=1)
        return partner.id if partner else False

    # ------------------------------------------------------------------
    # Products and quantities
    # ------------------------------------------------------------------

    @api.model
    def _account_demo_product_registry(self):
        """The article registry, read from products.json.gz.

        Cached on the registry so a quarter load reads the file once, not
        once per line.
        """
        cache = getattr(self.env.registry, '_account_demo_products', None)
        if cache is None:
            cache = self.env.registry._account_demo_products = {}
        if 'data' not in cache:
            if not os.path.exists(PRODUCTS_PATH):
                _logger.warning(
                    'account_demo: no product registry (%s); article lines '
                    'will be left unlinked', PRODUCTS_PATH)
                cache['data'] = {}
            else:
                with gzip.open(PRODUCTS_PATH, 'rt', encoding='utf-8') as f:
                    cache['data'] = json.load(f)
        return cache['data']

    @api.model
    def _account_demo_link_service_lines(self):
        """Link the invoice lines the loader left unlinked.

        Two groups: a service line with no article number (freight,
        pallets, subscriptions) and a line whose article number is not in
        the registry. Both get a product now, so the invoice can be read
        as a sale of something. The line is written with
        check_move_validity=False -- a posted move is re-validated on every
        write, and the demo's invoices do not balance line by line.
        """
        company = self._account_demo_company()
        lines = self.env['account.move.line'].with_company(company).search([
            ('company_id', '=', company.id),
            ('display_type', '=', 'product'),
            ('product_id', '=', False),
            ('move_id.move_type', 'in',
             ('in_invoice', 'in_refund', 'out_invoice', 'out_refund')),
        ])
        if not lines:
            return 0
        products = self._account_demo_product_by_code()
        # A line whose article number is not in the registry may still name
        # an article that IS in the registry under the supplier's code:
        # [NRF 6201785] is sold, RSK5885406 is bought. The supplier info
        # carries the link, so the line is linked through it.
        supplier = {}
        for si in self.env['product.supplierinfo'].with_company(company).search([
                ('product_code', '!=', False)]):
            if si.product_code and si.product_tmpl_id:
                supplier[si.product_code] = si.product_tmpl_id.product_variant_id.id
        linked = 0
        for line in lines:
            text = (line.name or '').strip()
            code = self._account_demo_service_code(text)
            if not code:
                info = self._account_demo_classified(text, line.account_id.code)
                code = info.get('key') if info else None
            product_id = products.get(code) if code else None
            if not product_id and code:
                product_id = supplier.get(code)
            if not product_id:
                continue
            line.with_context(check_move_validity=False).write(
                {'product_id': product_id})
            linked += 1
        _logger.info('account_demo: linked %s unlinked invoice lines', linked)
        return linked

    @staticmethod
    def _account_demo_service_code(text):
        """The service code for a freight/pallet/subscription line.

        Mirrors SERVICE_CODES and the subscription rule in
        generate_products.py: same table, same names, so a line that is
        linked by the loader gets the product the generator would have
        created.
        """
        if not text:
            return None
        if text in SERVICE_CODES:
            return SERVICE_CODES[text][0]
        low = text.casefold()
        for name, code in SUBSCRIPTION_SUPPLIERS.items():
            if name in low:
                return 'TJN-' + code.strip()
        return None

    @api.model
    def _account_demo_classified(self, text, account_code=None):
        """The class and key for one line text, from the artefact or now."""
        data = self._account_demo_articles()
        hit = data.get(text)
        if hit:
            return hit
        cache = getattr(self.env.registry, '_account_demo_classified', None)
        if cache is None:
            cache = self.env.registry._account_demo_classified = {
                'data': {}, 'names': None}
        if text in cache['data']:
            return cache['data'][text]
        if cache['names'] is None:
            cache['names'] = FIRST_NAMES
        classify, strip_period = _classify, _strip_period
        cls, key, rule = classify(text, account_code, cache['names'])
        cache['data'][text] = {
            'class': cls, 'key': key, 'rule': rule,
            'name': strip_period(text),
        }
        return cache['data'][text]

    @api.model
    def _account_demo_articles(self):
        """The line classification, read from articles.json.gz.

        Cached on the registry, like the article registry: a quarter load
        looks up one text per line and the file must be read once.
        """
        cache = getattr(self.env.registry, '_account_demo_articles', None)
        if cache is None:
            cache = self.env.registry._account_demo_articles = {}
        if 'data' not in cache:
            if not os.path.exists(ARTICLES_PATH):
                _logger.warning(
                    'account_demo: no line classification (%s); expense '
                    'lines will be left unlinked', ARTICLES_PATH)
                cache['data'] = {}
            else:
                with gzip.open(ARTICLES_PATH, 'rt', encoding='utf-8') as f:
                    cache['data'] = json.load(f)
        return cache['data']

    @api.model
    def _account_demo_enrich_products(self):
        """Put the registry's metadata on the products that already exist.

        The products are created by generate_products.py from the line
        texts (c45646bd). This does not create products -- it fills in what
        that script leaves out: is_storable from the stock account,
        standard_price/list_price from the purchase and sale medians, and
        the supplier. A product whose default_code is not in the registry
        is left alone.

        The sale/purchase flags are set here too (design D7): they are
        derived from the invoices in the database, and only the enrichment
        runs often enough -- once per quarter load -- to see them all.
        """
        registry = self._account_demo_product_registry()
        if not registry:
            return 0
        Product = self.env['product.template'].with_context(active_test=False)
        products = Product.search([('default_code', 'in', list(registry))])
        if not products:
            return 0

        category = {}
        for name in ('lager', 'kostnad'):
            cat = self.env['product.category'].search(
                [('name', '=', f'Demo {name}')], limit=1)
            if not cat:
                cat = self.env['product.category'].create(
                    {'name': f'Demo {name}'})
            category[name] = cat.id

        enriched = 0
        for product in products:
            item = registry[product.default_code]
            vals = {
                'is_storable': item['is_storable'],
                'categ_id': category[item['category']],
            }
            if item['standard_price']:
                vals['standard_price'] = item['standard_price']
            if item['list_price']:
                vals['list_price'] = item['list_price']
            product.write(vals)
            enriched += 1

        # Supplier info: the article's main supplier, at its median cost.
        Supplierinfo = self.env['product.supplierinfo']
        for product in products:
            item = registry[product.default_code]
            if not item.get('supplier_ref') or not item['standard_price']:
                continue
            if Supplierinfo.search_count([
                    ('product_tmpl_id', '=', product.id)]):
                continue
            partner = self.env['res.partner'].search(
                [('ref', '=', item['supplier_ref'])], limit=1)
            if not partner:
                continue
            Supplierinfo.create({
                'partner_id': partner.id,
                'product_tmpl_id': product.id,
                'price': item['standard_price'],
                'min_qty': 1.0,
            })
        _logger.info('account_demo: enriched %s products', enriched)
        return enriched

    @api.model
    def _account_demo_set_product_flags(self):
        """sale_ok / purchase_ok / can_be_expensed from the invoices.

        Design D7: the flags must be true for the whole database, not for
        the quarter being loaded, so they are recomputed from the invoices
        every time a quarter is loaded -- not set once at creation.

            sale_ok         appears on an out_invoice/out_refund
            purchase_ok     appears on an in_invoice/in_refund
            can_be_expensed the product is an expense (UTL-*)

        An expense is the exception to the first two rules: it does appear
        on vendor bills (that is where the receipt is booked), but it must
        not be purchasable. The class wins over the invoice for that class.
        """
        company = self._account_demo_company()
        Line = self.env['account.move.line'].with_company(company)
        base = [
            ('company_id', '=', company.id),
            ('display_type', '=', 'product'),
            ('product_id', '!=', False),
        ]
        sold = set(Line.search(base + [('move_id.move_type', 'in',
                                        ('out_invoice', 'out_refund'))]
                               ).mapped('product_id.product_tmpl_id.id'))
        bought = set(Line.search(base + [('move_id.move_type', 'in',
                                          ('in_invoice', 'in_refund'))]
                                 ).mapped('product_id.product_tmpl_id.id'))

        Product = self.env['product.template'].with_context(active_test=False)
        # Only the demo's own products: the database has products from
        # other modules (the assistant's DMS folders, the payroll demo),
        # and a flag on those is not this loader's business.
        products = Product.search([('default_code', '!=', False)])
        has_expense_field = 'can_be_expensed' in Product._fields
        changed = 0
        for product in products:
            is_expense = (product.default_code or '').startswith(
                EXPENSE_PREFIX)
            sale_ok = (not is_expense) and product.id in sold
            purchase_ok = (not is_expense) and product.id in bought
            vals = {'sale_ok': sale_ok, 'purchase_ok': purchase_ok}
            if has_expense_field:
                vals['can_be_expensed'] = is_expense
            diff = {k: v for k, v in vals.items()
                    if product[k] != v}
            if diff:
                # skip_dms_record_mixin: the product bridge renames the
                # DMS folder when the record changes, and a product name
                # with '/' (an article name) is rejected as a folder name.
                product.with_context(
                    skip_dms_record_mixin=True).write(diff)
                changed += 1
        # A product with no default_code is not the demo's: the 11 that are
        # sale_ok without a code are Odoo's own demo products (Ägg, Kikärtor,
        # Potatis) and none of them appears on a customer invoice. Their
        # flags follow the same rule -- otherwise the count of sale_ok
        # products does not match the invoices.
        others = Product.search([('default_code', '=', False)])
        for product in others:
            sale_ok = product.id in sold
            purchase_ok = product.id in bought
            vals = {'sale_ok': sale_ok, 'purchase_ok': purchase_ok}
            if has_expense_field:
                vals['can_be_expensed'] = False
            diff = {k: v for k, v in vals.items() if product[k] != v}
            if diff:
                product.with_context(skip_dms_record_mixin=True).write(diff)
                changed += 1
        _logger.info(
            'account_demo: product flags -- %s sold, %s bought, %s products '
            'changed', len(sold), len(bought), changed)
        return changed

    @api.model
    def _account_demo_product_by_code(self):
        """default_code -> product.product id."""
        cache = getattr(self.env.registry, '_account_demo_product_ids', None)
        if cache is None:
            cache = self.env.registry._account_demo_product_ids = {}
        if 'data' not in cache:
            products = self.env['product.product'].with_context(
                active_test=False).search([('default_code', '!=', False)])
            cache['data'] = {p.default_code: p.id for p in products}
        return cache['data']

    @api.model
    def _account_demo_median_prices(self):
        """Median price per article and side, from the registry.

        Falls back to the other side's price when one side has none: an
        article that is only sold has no purchase price, and a quantity
        derived from 0 is 1 with a price of 0 -- which is how 3 706 vendor
        bill lines ended up with price_unit 0 and a balance they could not
        reproduce.
        """
        registry = self._account_demo_product_registry()
        out = {}
        for code, item in registry.items():
            buy = item['standard_price']
            sell = item['list_price']
            out[code] = {'buy': buy or sell, 'sell': sell or buy}
        return out

    @staticmethod
    def _account_demo_derive_quantity(amount, median, repeated):
        """Quantity and unit price for one line (design D9).

        Returns (quantity, price_unit, flagged). The price is always exact:
        quantity * price_unit == amount. The quantity is a derivation and is
        flagged when it deviates more than QUANTITY_TOLERANCE from the median.
        """
        amount = round(amount, 2)
        if not amount:
            # A zero-amount line has no price to derive; 1 x 0 keeps the
            # balance (0) intact.
            return 1.0, 0.0, False
        if repeated > 1:
            # Several lines for the same article on one invoice: the count
            # is the quantity, and the line amount is the unit price.
            return repeated, amount, False
        if not median or median <= 0:
            return 1.0, amount, False
        quantity = max(1, round(amount / median))
        expected = quantity * median
        if amount and abs(amount - expected) / abs(amount) > QUANTITY_TOLERANCE:
            return 1.0, amount, True
        return float(quantity), round(amount / quantity, 2), False

    @api.model
    def _account_demo_incoming_picking_type(self, company):
        """The company's incoming operation type, created if missing.

        The demo company is created by l10n_se_demo_company and has no
        warehouse: stock is installed, but a warehouse per company is not
        automatic for a company created by code. purchase.order requires
        picking_type_id, so the receipt type has to exist. One warehouse,
        one location -- the same "one warehouse is enough" decision as D6.
        """
        Picking = self.env['stock.picking.type'].with_company(company)
        picking = Picking.search([
            ('code', '=', 'incoming'),
            ('warehouse_id.company_id', '=', company.id),
        ], limit=1)
        if picking:
            return picking
        warehouse = self.env['stock.warehouse'].with_company(company).search([
            ('company_id', '=', company.id),
        ], limit=1)
        if not warehouse:
            warehouse = self.env['stock.warehouse'].with_company(company).create({
                'name': company.name,
                'code': company.name[:4].upper() or 'DEMO',
                'company_id': company.id,
            })
        return Picking.search([
            ('code', '=', 'incoming'),
            ('warehouse_id', '=', warehouse.id),
        ], limit=1)

    # ------------------------------------------------------------------
    # Purchase orders
    # ------------------------------------------------------------------

    @api.model
    def _account_demo_purchase_payload(self, dataset):
        """The vendor bills in a quarter that carry articles, with the
        lines a purchase order needs. Reads the dataset file, not the DB,
        so the order describes the source data and not the load order."""
        path = os.path.join(DATA_DIR, f"{dataset.name.lower()}.json.gz")
        if not os.path.exists(path):
            return []
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            moves = json.load(f)
        out = []
        for move in moves:
            if move['move_type'] != 'in_invoice':
                continue
            articles = [
                l for l in move['line_ids']
                if l.get('display_type') == 'product' and l.get('default_code')
            ]
            if not articles:
                continue
            out.append(move)
        return out

    @api.model
    def _account_demo_ensure_purchase_orders(self, dataset):
        """One confirmed purchase order per vendor bill with articles.

        Design D4/D5: one order per bill gives an unambiguous
        bill <-> order <-> line link. The order is dated at the bill's
        invoice_date minus the supplier's payment term, which is the only
        timestamp in the data that says anything about when the purchase
        was made. No receipt is created -- the STJ entries are the stock
        movement, and a receipt would double the value.
        """
        bills = self._account_demo_purchase_payload(dataset)
        if not bills:
            return 0
        company = self._account_demo_company()
        Order = self.env['purchase.order'].with_company(company)
        product_ids = self._account_demo_product_by_code()
        created = 0
        skipped = 0
        for bill in bills:
            partner = self.env['res.partner'].browse(
                self._account_demo_partner_by_ref(bill.get('partner_ref')))
            if not partner:
                skipped += 1
                continue
            order_lines = []
            for line in bill['line_ids']:
                if line.get('display_type') != 'product':
                    continue
                code = line.get('default_code')
                if not code:
                    continue
                product_id = product_ids.get(code)
                if not product_id:
                    skipped += 1
                    continue
                amount = abs((line.get('debit') or 0) - (line.get('credit') or 0))
                if amount <= 0:
                    continue
                # The bill has already set the quantity; use the same numbers
                # so the order sums to the bill (design D9). The quantity
                # is read from the bill line in the database, not from the
                # dataset: derive_quantity runs while the bill is created
                # and the dataset row still carries the raw amount.
                bill_line = self.env['account.move.line'].search([
                    ('move_id.name', '=', bill.get('name')),
                    ('product_id', '=', product_id),
                    ('display_type', '=', 'product'),
                    ('balance', 'in', (amount, -amount)),
                ], limit=1)
                qty = bill_line.quantity if bill_line else (line.get('quantity') or 1.0)
                price = (bill_line.price_unit if bill_line
                         else (line.get('price_unit') or amount))
                if not price:
                    price = amount
                order_lines.append((0, 0, {
                    'product_id': product_id,
                    # The order line text is the article, not the bill's
                    # document prefix: "P00112: [KITTURBINEMAXLITE]
                    # Impeller kit Maxlite+" is the bill's reference, not
                    # the product's name.
                    'name': self._account_demo_order_line_name(
                        line.get('name') or code),
                    'product_qty': qty,
                    'price_unit': price,
                    'date_planned': bill.get('invoice_date') or bill['date'],
                }))
            if not order_lines:
                continue
            date_order = self._account_demo_order_date(bill, partner)
            # picking_type_id is required on purchase.order and has no
            # default when the order is created outside the UI. Take the
            # company's incoming type.
            picking = self._account_demo_incoming_picking_type(company)
            if not picking:
                _logger.warning(
                    'account_demo: no incoming picking type for %s; '
                    'no purchase orders created', company.name)
                return created
            order = Order.create({
                'partner_id': partner.id,
                'company_id': company.id,
                'picking_type_id': picking.id,
                'date_order': date_order,
                'order_line': order_lines,
            })
            order.button_confirm()
            # button_confirm stamps date_approve with "now", which makes
            # every order look confirmed today. The order was confirmed the
            # day it was placed -- the bill's date is the only date in the
            # data that says when.
            order.with_context(check_move_validity=False).write({
                'date_approve': bill.get('invoice_date') or bill['date'],
                'date_planned': bill.get('invoice_date') or bill['date'],
            })
            # Point the bill at the order. The bill is already loaded, so it
            # is found by name; a missing bill just leaves invoice_origin
            # empty rather than failing the quarter.
            bill_name = bill.get('name')
            if bill_name:
                # check_move_validity=False: the bill is already posted, and
                # a posted move is re-validated on every write. The loader
                # creates its moves with the same context; without it the
                # write can fail on "The entry is not balanced" for a bill
                # whose lines are still being flushed.
                self.env['account.move'].with_context(
                    check_move_validity=False).search([
                        ('name', '=', bill_name),
                        ('company_id', '=', company.id),
                    ], limit=1).write({'invoice_origin': order.name})
            created += 1
        _logger.info('account_demo: %s purchase orders created, %s lines '
                     'skipped', created, skipped)
        return created

    @staticmethod
    def _account_demo_order_line_name(text):
        """The order line text: the bill's document prefix is not a name.

        A vendor bill line reads "P00112: [KITTURBINEMAXLITE] Impeller kit
        Maxlite+" -- P00112 is the supplier's document number, and it has
        no place on a purchase order line. The prefix goes; the article
        number stays, because it is what the article is called.
        """
        if not text:
            return ''
        return re.sub(r'^P\d{5}:\s*', '', text).strip()

    @api.model
    def _account_demo_order_date(self, bill, partner):
        """invoice_date minus the supplier's payment term.

        Falls back to the invoice date when the term is unknown, and to the
        bill's own quarter when the derived date lands in a quarter that is
        not loaded -- an order before the data series would be worse than an
        order a few days off (design D4).
        """
        from datetime import datetime, timedelta
        raw = bill.get('invoice_date') or bill['date']
        try:
            invoice_date = datetime.strptime(raw, '%Y-%m-%d').date()
        except (TypeError, ValueError):
            return raw
        days = 0
        term = getattr(partner, 'property_supplier_payment_term_id', None)
        if term:
            line = term.line_ids[:1]
            if line and line.delay_type == 'days_after':
                days = line.nb_days or 0
        order_date = invoice_date - timedelta(days=days)
        # Stay inside the loaded series.
        earliest = self.env['account.move'].search([
            ('company_id', '=', self._account_demo_company().id),
        ], order='date asc', limit=1)
        if earliest and earliest.date and order_date < earliest.date:
            return invoice_date
        return order_date

    # ------------------------------------------------------------------
    # Stock moves
    # ------------------------------------------------------------------

    @api.model
    def _account_demo_opening_stock(self):
        """Give the products that sell more than they are bought an opening.

        The series starts 2023-11-01, but the company had stock on the shelf
        that day -- account 1450 has an opening balance (3 957 782 kr in
        MISC/2023/10/0001) that no quant reflects. Without it the products
        that sell more than the series buys go negative: RSK5885497 buys
        624 and delivers 1 432, so its quant ends at -808.

        The opening is the deficit: the quantity that makes the closing
        balance zero. It is dated 2023-10-31, the day before the series,
        and it is an inventory adjustment from the virtual inventory
        location, so the valuation and the 1450/1459 entries land on the
        opening date.
        """
        company = self._account_demo_company()
        SQ = self.env['stock.quant'].with_company(company)
        stock = self.env['stock.location'].with_company(company).search([
            ('usage', '=', 'internal'),
            ('company_id', '=', company.id),
        ], order='id', limit=1)
        if not stock:
            return 0
        # The deficit per product: what left the stock minus what came in,
        # when that is positive. A product that is only bought has no
        # opening.
        self.env.cr.execute("""
            SELECT sm.product_id,
                   SUM(CASE WHEN dl.usage = 'internal' THEN sm.product_uom_qty
                            WHEN sl.usage = 'internal' THEN -sm.product_uom_qty
                            ELSE 0 END) AS net
              FROM stock_move sm
              JOIN stock_location sl ON sl.id = sm.location_id
              JOIN stock_location dl ON dl.id = sm.location_dest_id
             WHERE sm.state = 'done' AND sm.company_id = %s
             GROUP BY sm.product_id
            HAVING SUM(CASE WHEN dl.usage = 'internal' THEN sm.product_uom_qty
                            WHEN sl.usage = 'internal' THEN -sm.product_uom_qty
                            ELSE 0 END) < 0
        """, (company.id,))
        deficits = [(pid, -net) for pid, net in self.env.cr.fetchall()]
        if not deficits:
            return 0
        created = 0
        to_apply = self.env['stock.quant']
        for pid, qty in deficits:
            quant = SQ.search([('product_id', '=', pid),
                               ('location_id', '=', stock.id)], limit=1)
            if quant and quant.quantity > 0:
                continue
            if quant:
                quant.with_context(inventory_mode=True).write(
                    {'inventory_quantity': qty})
            else:
                # stock.quant.create refuses from Python ("Quant's
                # creation is restricted"). The row is created with SQL and
                # the inventory quantity is set through the ORM, which is
                # the supported path.
                self.env.cr.execute("""
                    INSERT INTO stock_quant (product_id, location_id,
                        company_id, quantity, reserved_quantity, in_date,
                        create_date, write_date)
                    VALUES (%s, %s, %s, 0, 0, %s, now(), now())
                """, (pid, stock.id, company.id, '2023-10-31'))
                quant = SQ.search([('product_id', '=', pid),
                                   ('location_id', '=', stock.id)], limit=1)
                quant.with_context(inventory_mode=True).write(
                    {'inventory_quantity': qty})
            to_apply |= quant
            created += 1
        # One quant at a time: a batch call creates one journal entry whose
        # name collides with an existing one (account_move_unique_name).
        applied = 0
        for quant in to_apply:
            try:
                quant.with_context(inventory_mode=True).action_apply_inventory()
                applied += 1
            except Exception:  # noqa: BLE001 - one quant must not stop the load
                self.env.cr.rollback()
                _logger.info('account_demo: could not apply the opening for '
                             'quant %s', quant.id, exc_info=True)
        # The adjustment is dated today by Odoo; the opening belongs on
        # 2023-10-31, the day before the series. The move, its valuation
        # layer and the journal entry are moved to that date.
        opening = '2023-10-31'
        moves = self.env['stock.move'].with_company(company).search([
            ('reference', '=', 'Product Quantity Updated'),
            ('date', '>=', '2026-01-01'),
        ])
        if moves:
            moves.write({'date': opening})
            layers = self.env['stock.valuation.layer'].with_company(
                company).search([('stock_move_id', 'in', moves.ids)])
            if layers:
                # create_date is a technical field; the accounting date is
                # on the journal entry.
                env_moves = layers.mapped('account_move_id')
                if env_moves:
                    # A posted move's date is readonly through the ORM, and
                    # button_draft trips a module that looks up an xmlid the
                    # demo database does not have. The date goes with SQL.
                    self.env.cr.execute(
                        "UPDATE account_move SET date = %s WHERE id = ANY(%s)",
                        (opening, env_moves.ids))
                    self.env.cr.execute(
                        "UPDATE account_move_line SET date = %s "
                        "WHERE move_id = ANY(%s)",
                        (opening, env_moves.ids))
        _logger.info('account_demo: opening stock for %s products (%s applied)',
                     created, applied)
        return created

    @api.model
    def _account_demo_validate_pickings(self, dataset):
        """Validate the receipts and deliveries of this quarter.

        The orders drive the stock: a receipt increases the quantity and
        books 1450 debit / 1459 credit, a delivery does the opposite. The
        STJ entries used to do that bookkeeping; they are removed from the
        data (the orders now produce the entries), so this is what makes
        the stock move and the ledger follow.

        Only pickings dated inside the quarter are validated, so a quarter
        can be loaded and unloaded on its own.
        """
        year = dataset.year
        quarter = int(dataset.quarter)
        start = f'{year}-{(quarter - 1) * 3 + 1:02d}-01'
        end = (f'{year + 1}-01-01' if quarter == 4
               else f'{year}-{quarter * 3 + 1:02d}-01')
        company = self._account_demo_company()
        Picking = self.env['stock.picking'].with_company(company)
        # The picking's scheduled_date is NOT the order's date: Odoo sets it
        # to "now" when the confirmation creates the picking, so 975
        # deliveries fell outside their quarter and were never validated.
        # The order is the source of the date.
        orders = self.env['sale.order'].with_company(company).search([
            ('company_id', '=', company.id),
            ('date_order', '>=', start),
            ('date_order', '<', end),
        ])
        purchases = self.env['purchase.order'].with_company(company).search([
            ('company_id', '=', company.id),
            ('date_order', '>=', start),
            ('date_order', '<', end),
        ])
        origins = orders.mapped('name') + purchases.mapped('name')
        pickings = Picking.search([
            ('company_id', '=', company.id),
            ('state', 'in', ('assigned', 'confirmed', 'waiting')),
            ('origin', 'in', origins),
        ])
        done = 0
        for picking in pickings:
            for move in picking.move_ids:
                if move.state in ('draft', 'cancel'):
                    continue
                # A delivery leaves the stock: the quantity is what the
                # sale order line says was sold. Without this the delivery
                # validated 0 and the quant went negative by the whole
                # series' stock.
                qty = move.product_uom_qty
                if picking.picking_type_code == 'outgoing':
                    # The move carries the sale order line it was created
                    # for -- use it. The name lookup picked the first line
                    # for the article, and an order can have two.
                    sale_line = move.sale_line_id or self.env[
                        'sale.order.line'].search([
                            ('order_id.name', '=', picking.origin),
                            ('product_id', '=', move.product_id.id),
                        ], limit=1)
                    if sale_line and sale_line.product_uom_qty:
                        qty = sale_line.product_uom_qty
                move.quantity = qty
            try:
                picking.with_context(
                    skip_backorder=True,
                    skip_sms=True,
                    no_force=True).button_validate()
                done += 1
            except Exception:
                _logger.info('account_demo: could not validate %s',
                             picking.name, exc_info=True)
        _logger.info('account_demo: %s pickings validated', done)
        return done

    # ------------------------------------------------------------------
    # Loading one quarter
    # ------------------------------------------------------------------

    @api.model
    def _account_demo_load_quarter(self, dataset):
        """Load the moves for one demo.dataset row. Returns the count."""
        path = os.path.join(DATA_DIR, f"{dataset.name.lower()}.json.gz")
        if not os.path.exists(path):
            _logger.warning('account_demo: no data file for %s (%s)',
                            dataset.name, path)
            return 0
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            moves = json.load(f)
        _logger.warning('account_demo: LOADER %s loading %s (%s moves)',
                        LOADER_VERSION, dataset.name, len(moves))

        # The products must carry their metadata before a line is linked.
        self._account_demo_enrich_products()
        product_ids = self._account_demo_product_by_code()
        medians = self._account_demo_median_prices()
        articles = self._account_demo_articles()

        count = 0
        skipped = 0
        for move_data in moves:
            vals = self._account_demo_prepare_move(
                move_data, product_ids, medians, articles)
            if not vals.get('journal_id'):
                _logger.warning(
                    'account_demo: skipping %s, journal not resolved',
                    move_data.get('name'))
                continue
            # Reject unbalanced moves instead of writing them. The loader
            # runs with check_move_validity=False for speed, which would
            # otherwise let a broken source row through.
            net = sum((v[2].get('debit') or 0) - (v[2].get('credit') or 0)
                      for v in vals['line_ids'])
            if abs(net) > 0.01:
                _logger.warning(
                    'account_demo: skipping unbalanced move %s (net %.2f, '
                    '%s lines)', vals.get('name'), net, len(vals['line_ids']))
                skipped += 1
                continue
            if (vals['move_type'] in ('out_invoice', 'in_invoice',
                                      'out_refund', 'in_refund')
                    and not vals.get('partner_id')):
                # Odoo requires a partner on invoices and refunds. Nine SFA
                # credit notes carry none on any line; they cannot be posted.
                _logger.info(
                    'account_demo: skipping %s without partner',
                    vals.get('name'))
                skipped += 1
                continue
            if not vals['line_ids']:
                # A move where every line has a zero amount cannot be
                # posted. SFA has 34 such leftovers; they carry nothing.
                _logger.info(
                    'account_demo: skipping empty move %s', vals.get('name'))
                skipped += 1
                continue
            # skip_dms_record_mixin: the DMS bridge creates a folder per
            # record, named after display_name. SFA's document numbers are
            # "BILL/2023/11/0001" -- 305 of the 1 355 moves in 2023Q4 --
            # and dms_oca_fixes rejects '/' in a folder name. The folder
            # is a document-management convenience, not part of the demo
            # accounting data, so the bridge is skipped for the load.
            move = self.with_context(
                check_move_validity=False,
                skip_dms_record_mixin=True).create(vals)
            for ml in move.line_ids:
                if ml.display_type == 'product':
                    tax_ids = move.line_ids.filtered(
                        lambda l: l.display_type == 'tax' and l.tax_line_id
                    ).mapped('tax_line_id').ids
                    if tax_ids:
                        ml.write({'tax_ids': [(6, 0, tax_ids)]})
            # The demo data must be posted: a draft entry is invisible to
            # every report — balance sheet, P&L, VAT, aged lists.
            move.action_post()
            count += 1
        _logger.info('account_demo: %s loaded, %s moves, %s skipped',
                     dataset.name, count, skipped)

        # Purchase orders come after the bills: the order needs the bill's
        # derived quantity and price, and the bill needs the order's name in
        # invoice_origin. Creating them first made the order sum to nothing
        # and left invoice_origin empty.
        self._account_demo_ensure_purchase_orders(dataset)
        self._account_demo_ensure_sale_orders(dataset)
        self._account_demo_validate_pickings(dataset)
        # The flags last: they are derived from the invoices, so they can
        # only be right once the quarter is in the database (design D7).
        # Running them in the enrichment -- before the load -- left every
        # product unsaleable until the next quarter was loaded.
        self._account_demo_set_product_flags()
        # The opening stock: the products that sell more than the series
        # buys get the deficit as an opening, dated before the series.
        self._account_demo_opening_stock()
        # The lines the loader could not link: a service with no article
        # number, or an article number outside the registry.
        self._account_demo_link_service_lines()
        # Then the leftovers: a product nothing points at is not data.
        self._account_demo_purge_orphan_products()
        return count

    @api.model
    def _account_demo_first_line_partner(self, move_data):
        """The partner of the first line that has one.

        SFA leaves the partner empty on some credit notes; the receivable
        or payable line still carries it, and Odoo requires a partner on
        invoices and refunds.
        """
        for line in move_data.get('line_ids', []):
            if line.get('partner_ref'):
                return self._account_demo_partner_by_ref(line['partner_ref'])
        return False

    @api.model
    def _account_demo_prepare_move(self, move_data, product_ids=None,
                                   medians=None, articles=None):
        journal = self.env['account.journal'].search([
            ('code', '=', move_data.get('journal_code')),
            ('company_id', '=', self._account_demo_company().id),
        ], limit=1)
        vals = {
            'name': move_data.get('name'),
            'date': move_data.get('date'),
            'move_type': move_data.get('move_type'),
            'journal_id': journal.id if journal else False,
            'company_id': self._account_demo_company().id,
            'partner_id': (self._account_demo_partner_by_ref(
                move_data.get('partner_ref'))
                or self._account_demo_first_line_partner(move_data)),
            'currency_id': self.env.ref('base.SEK').id,
            'invoice_date': move_data.get('invoice_date'),
            'invoice_date_due': move_data.get('invoice_date_due'),
            'payment_reference': move_data.get('payment_reference'),
            'line_ids': [],
        }
        # How many product lines this invoice has for each article. Several
        # lines for one article mean the quantity is the count (design D9).
        # The key is the classification's key, not the raw default_code: an
        # expense line has no article number, and its quantity is 1.
        repeated = Counter(
            (articles or {}).get((line.get('name') or '').strip(), {}).get('key')
            or line.get('default_code')
            for line in move_data.get('line_ids', [])
            if line.get('display_type') == 'product'
            and (line.get('default_code')
                 or (articles or {}).get((line.get('name') or '').strip(),
                                         {}).get('key'))
        )
        for line in move_data.get('line_ids', []):
            # Zero-amount lines carry nothing and break the balance when
            # Odoo merges or drops them. SFA has a few (empty payment_term
            # rows, line_note placeholders).
            if (abs(line.get('debit') or 0) < 0.005
                    and abs(line.get('credit') or 0) < 0.005):
                continue
            line_vals = {
                'sequence': line.get('sequence'),
                'date': move_data.get('date'),
                'date_maturity': line.get('date_maturity'),
                'account_id': self._account_demo_account_by_code(
                    line.get('account_code')),
                'partner_id': self._account_demo_partner_by_ref(
                    line.get('partner_ref')),
                'debit': line.get('debit') or 0,
                'credit': line.get('credit') or 0,
                'currency_id': self.env.ref('base.SEK').id,
                'tax_line_id': self._account_demo_tax_by_name(
                    line.get('tax_name')),
                # Only the display types Odoo knows are passed through.
                # SFA has 'rounding' and 'line_note' which the loader does
                # not reproduce — they become normal product lines so the
                # amount is not silently dropped.
                'display_type': (line.get('display_type')
                                 if line.get('display_type') in
                                 ('product', 'tax', 'payment_term',
                                  'line_section', 'line_note', 'cogs',
                                  'rounding')
                                 else 'product'),
                'journal_id': vals['journal_id'],
                # dms_oca_fixes creates a folder per product and uses the
                # label as the folder name; a slash in it ("2023/11/01",
                # "O-ring R3/R4") fails the create. An empty label fails it
                # too ("The directory name is invalid"), and SFA has 563
                # such product lines in 2023Q4 alone (account 5611, a
                # person's car costs, carries no text).
                'name': (NAME_UNSAFE.sub('-', line.get('name') or '').strip()
                         or (line.get('default_code') or '') or 'Rad'),
            }
            # On an invoice, _compute_balance resets balance to 0 and
            # recomputes it from price_unit * quantity. Without this the
            # product lines are written with 0,00 and the move unbalances.
            if (vals['move_type'] != 'entry'
                    and line_vals['display_type'] == 'product'):
                # price_unit is the line amount before tax. On a sale
                # document a credit line has a positive price_unit; Odoo
                # derives the sign from the move type. Passing the raw
                # balance would flip sale lines to debit.
                amount = (line.get('debit') or 0) - (line.get('credit') or 0)
                # Only out_invoice flips sign. A credit note (out_refund) and
                # everything on the purchase side keep the balance sign.
                if vals['move_type'] == 'out_invoice':
                    amount = -amount
                # A vendor credit note (in_refund) has debit lines on the
                # payable account; Odoo expects a negative price_unit there.
                if vals['move_type'] == 'in_refund':
                    amount = -amount

                # Link the article (design D2) and derive quantity/price
                # (design D9). An article number that is not in the registry
                # leaves the line unlinked and is logged.
                code = line.get('default_code')
                # The classification decides what a line without an article
                # number is (l10n-se-demo-article-quality, design D1). An
                # expense is linked to its expense product -- UTL-HOTELL,
                # not a product named after the person who paid for the
                # hotel. A line the classification does not know keeps the
                # old behaviour: unlinked, with its own text.
                info = self._account_demo_classified(
                    (line.get('name') or '').strip(), line.get('account_code'))
                if not code and info and info.get('key'):
                    code = info['key']
                # A service line with no article number: freight, pallets,
                # a subscription. The classifier leaves them unmatched, and
                # they were the largest group of unlinked lines (4 880 of
                # 5 689). The service codes are the same table
                # generate_products.py uses, so the product is created the
                # same way in both paths.
                if not code:
                    code = self._account_demo_service_code(
                        (line.get('name') or '').strip())
                if code and product_ids:
                    product_id = product_ids.get(code)
                    if product_id:
                        line_vals['product_id'] = product_id
                    else:
                        _logger.info(
                            'account_demo: article %s on %s is not in the '
                            'registry; line left unlinked', code,
                            move_data.get('name'))
                side = ('buy' if vals['move_type'] in
                        ('in_invoice', 'in_refund') else 'sell')
                median = (medians or {}).get(code, {}).get(side) if code else None
                if not median and code:
                    # No price for this side: use the other side's. The
                    # quantity is a derivation either way; the price is
                    # always the line amount divided by it (design D9).
                    median = (medians or {}).get(code, {}).get(
                        'sell' if side == 'buy' else 'buy')
                # SFA carries the quantity and the unit price. They are the
                # truth; the median derivation is only the fallback for the
                # quarters generated before the generator read them.
                src_qty = line.get('quantity')
                src_price = line.get('price_unit')
                if src_qty and src_price and abs(src_qty * src_price - amount) < 0.02:
                    qty, price, flagged = src_qty, src_price, False
                else:
                    qty, price, flagged = self._account_demo_derive_quantity(
                        amount, median, repeated.get(code, 0))
                line_vals['price_unit'] = price
                line_vals['quantity'] = qty
                if flagged:
                    _logger.info(
                        'account_demo: quantity flagged on %s (%s): '
                        'amount %.2f vs median %.2f',
                        move_data.get('name'), code, amount, median)
            if not line_vals.get('date_maturity'):
                line_vals['date_maturity'] = (
                    move_data.get('invoice_date_due') or move_data.get('date'))
            acct_id = line_vals.get('account_id')
            if acct_id:
                account = self.env['account.account'].browse(acct_id)
                is_receivable = account.account_type in (
                    'asset_receivable', 'liability_payable')
                # Odoo's _check_payable_receivable: on a sale document every
                # asset_receivable line and nothing else must be
                # payment_term; on a purchase document every
                # liability_payable line and nothing else. SFA puts
                # payment_term on secondary accounts (2441, 2460) and
                # sometimes omits it on the primary one, so the flag is
                # recomputed from account_type and move type.
                if is_receivable and vals['move_type'] != 'entry':
                    line_vals['display_type'] = 'payment_term'
                    if not line_vals.get('date_maturity'):
                        line_vals['date_maturity'] = (
                            move_data.get('invoice_date_due')
                            or move_data.get('date'))
                elif is_receivable:
                    # Plain entries: a normal move line, no due date.
                    line_vals['display_type'] = 'product'
                    line_vals['date_maturity'] = False
                elif line_vals.get('display_type') == 'payment_term':
                    # payment_term on a non-receivable account is invalid
                    line_vals['display_type'] = 'product'
            vals['line_ids'].append((0, 0, line_vals))
        return vals

    @api.model
    def _account_demo_unload_quarter(self, dataset):
        """Remove every move dated inside the quarter. Returns the count.

        The purchase orders and the stock moves go first: they are dated
        from the bill (an order at invoice_date minus the payment term) and
        from the STJ entry, so they can fall outside the quarter their bill
        is in -- an order left behind would point at a bill that no longer
        exists. The products stay: they are the registry, not a
        transaction (spec: Lossning tar bort rörelserna).
        """
        return self._account_demo_unload_quarter_impl(dataset)

    @api.model
    def _account_demo_unload_quarter_impl(self, dataset):
        """The unload itself. Public name kept as a thin wrapper so a test
        can call it without the demo.dataset state machine."""
        year = dataset.year
        quarter = int(dataset.quarter)
        start = f'{year}-{(quarter - 1) * 3 + 1:02d}-01'
        if quarter == 4:
            end = f'{year + 1}-01-01'
        else:
            end = f'{year}-{quarter * 3 + 1:02d}-01'
        company = self._account_demo_company()
        moves = self.search([
            ('date', '>=', start),
            ('date', '<', end),
            ('company_id', '=', company.id),
        ])
        count = len(moves)

        # The bills of this quarter, by name, before they are deleted: the
        # orders are found through the origin string.
        bill_names = moves.filtered(
            lambda m: m.move_type in ('in_invoice', 'in_refund')).mapped('name')
        move_ids = moves.ids

        # 1. Stock moves: the STJ entries of this quarter. A move that was
        # done has a stock valuation layer behind it, and stock.move
        # refuses to unlink while one exists -- so the layers go first.
        # The origin string is not enough: a move created by Odoo's own
        # stock machinery (a picking) has no origin at all, so the date is
        # the fallback -- but on `date`, not on `create_date`. The moves
        # the loader creates carry the STJ entry's date; the ones Odoo
        # creates while loading are stamped with today, which would make a
        # date filter match every quarter's moves.
        stj_names = moves.filtered(
            lambda m: m.journal_id.code == 'STJ').mapped('name')
        stock_moves = self.env['stock.move'].with_company(company).search([
            ('company_id', '=', company.id),
            '|',
            ('origin', 'in', stj_names),
            ('date', '>=', start),
            ('date', '<', end),
        ])
        stock_count = len(stock_moves)
        if stock_count:
            layers = self.env['stock.valuation.layer'].with_company(
                company).search([('stock_move_id', 'in', stock_moves.ids)])
            if layers:
                layers.with_context(force_delete=True).unlink()
            # The pickings these moves belong to go with them: a picking
            # left behind is a receipt for goods that are no longer there.
            # The picking is unlinked first -- stock.move.unlink refuses
            # while its picking is still there -- and a move with no
            # picking (a done adjustment) cannot be unlinked at all
            # ("you can only correct the done quantities"), so those rows
            # go with SQL.
            # A picking whose moves are done cannot be unlinked through
            # the ORM (it tries to cancel the moves first). The rows go
            # with SQL, like the moves below.
            picking_ids = stock_moves.mapped('picking_id').ids
            if picking_ids:
                self.env.cr.execute(
                    'DELETE FROM stock_move_line WHERE picking_id = ANY(%s)',
                    (picking_ids,))
                self.env.cr.execute(
                    'DELETE FROM stock_move WHERE picking_id = ANY(%s)',
                    (picking_ids,))
                self.env.cr.execute(
                    'DELETE FROM stock_picking WHERE id = ANY(%s)',
                    (picking_ids,))
            # The rows go with SQL, not with unlink(): a move whose picking
            # is done refuses to be unlinked ("you can only correct the
            # done quantities"), and the picking it belonged to no longer
            # exists to be corrected. The move lines go first.
            self.env.cr.execute(
                'DELETE FROM stock_move_line WHERE move_id = ANY(%s)',
                (stock_moves.ids,))
            self.env.cr.execute(
                'DELETE FROM stock_move WHERE id = ANY(%s)',
                (stock_moves.ids,))

        # 1b. Sale orders of this quarter, the same way: a confirmed order
        # must be cancelled before it can be deleted.
        SaleOrder = self.env['sale.order'].with_company(company)
        sale_orders = SaleOrder.search([
            '|',
            ('origin', 'in', bill_names),
            '&', ('date_order', '>=', start), ('date_order', '<', end),
        ])
        # A sent quotation or a confirmed order cannot be deleted; the
        # state is written directly, because _action_cancel can fail on a
        # module that is not installed (hr_expense_advance_clearing looks
        # up an xmlid the demo database does not have).
        sale_orders.filtered(
            lambda o: o.state not in ('cancel', 'draft')).write(
                {'state': 'cancel'})
        if sale_orders:
            sale_orders.with_context(force_delete=True).unlink()

        # 2. Purchase orders: those dated inside the quarter, plus those
        # whose bill is one of this quarter's -- an order dated from a bill
        # of the previous quarter would otherwise survive as an orphan.
        # purchase.order has no invoice_origin (that field is on the bill,
        # pointing back at the order), so the order is found through its
        # origin string, which the loader sets to the bill's name.
        # The date filter is on the date part: date_order is a Datetime,
        # and a string bound would be compared as midnight.
        # The loader does not set company_id on the orders (it relies on
        # with_company), so the company filter is left out: the orders are
        # found by their bill or their date, and both are unique enough.
        Order = self.env['purchase.order'].with_company(company)
        orders = Order.search([
            '|',
            ('origin', 'in', bill_names),
            '&', ('date_order', '>=', start), ('date_order', '<', end),
        ])
        order_count = len(orders)
        # Every state must be cancelled, not only the confirmed ones:
        # purchase.order.unlink refuses a 'sent' RFQ as well as a 'purchase'
        # ("you must cancel it first"). Cancel first, then write 'cancel'
        # directly for the ones button_cancel does not reach.
        # A confirmed order whose receipt is already done cannot be
        # cancelled through the ORM ("cancel the receipts first"), and the
        # receipts are removed below -- so the state is written directly.
        if order_count:
            orders.filtered(lambda o: o.state != 'cancel').write(
                {'state': 'cancel'})
            orders.with_context(force_delete=True).unlink()

        # 3. The payments. A payment is a move plus an account.payment row;
        # deleting the move alone leaves the payment behind, and it then
        # fails on its own outstanding account ("cannot be confirmed
        # without having a journal entry"). Payments go before their moves.
        Payment = self.env['account.payment'].with_company(company)
        payments = Payment.search([
            ('company_id', '=', company.id),
            ('date', '>=', start),
            ('date', '<', end),
        ])
        pay_count = len(payments)
        if pay_count:
            # account.payment.unlink() deletes the move first and then
            # recomputes _check_move_id on the payment it is still holding,
            # which raises "cannot be confirmed without having a journal
            # entry" -- on every payment. The row goes first, the moves go
            # with step 4 below.
            self.env.cr.execute(
                'DELETE FROM account_payment WHERE id = ANY(%s)',
                (payments.ids,))

        # 4. The moves. Invoice lines are recomputed on write, so a posted
        # invoice whose lines are being removed is reported as unbalanced
        # mid-delete unless move validation is off -- the same context the
        # loader uses when it creates them.
        if count:
            moves.with_context(force_delete=True,
                               check_move_validity=False).unlink()

        # 5. The DMS folders the records created. dms_record names a folder
        # after the record and refuses a second folder with the same name
        # -- so a quarter that is loaded again without its folders gone
        # fails on the first bill. The folders are found through the record
        # they were created for, not by name: a name pattern would take
        # other quarters' folders too.
        #
        # The record name is NOT sanitised for the folder: dms_record
        # already replaces the characters it rejects when it builds the
        # folder name, and doing it here too changed the move's own number
        # (BILL/2023/11/0001 became BILL-2023-11-0001, and the next load
        # collided on account_move_unique_name).
        # The record is gone by the time the folders are removed, and
        # dms.directory's own unlink refuses a folder whose record no
        # longer exists -- so the rows go with SQL, the same way the
        # payments do. The storage's root directory is NOT a record folder:
        # it carries res_model='account.move' too, and deleting it leaves
        # the storage without a root ("Storage Journal entry documents has
        # no root directory"). The root is matched on its own flag.
        self.env.cr.execute(
            "DELETE FROM dms_directory WHERE res_model = %s "
            "AND res_id = ANY(%s) AND is_root_directory = false",
            (self._name, move_ids))
        dir_count = self.env.cr.rowcount
        _logger.info(
            'account_demo: unloaded %s, %s moves, %s purchase orders, '
            '%s stock moves, %s payments, %s folders', dataset.name, count,
            order_count, stock_count, pay_count, dir_count)
        return count

    @api.model
    def _account_demo_ensure_sale_orders(self, dataset):
        """One confirmed sale order per customer invoice with articles.

        Design D10 said no sale order is created -- "the invoice is the
        order" in Swedish small-business bookkeeping. That held for the
        accounting, but it leaves the sales side without an order to
        deliver against, and the customer's purchase history is only
        visible as invoices. The order is dated at the invoice date minus
        the customer's payment term, like the purchase side (D4), and no
        delivery is created: the STJ entries are the stock movement (D6).

        The invoice is posted before the order exists, so invoice_origin
        is written with check_move_validity=False -- the same context the
        loader creates its moves with.
        """
        path = os.path.join(DATA_DIR, f"{dataset.name.lower()}.json.gz")
        if not os.path.exists(path):
            return 0
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            moves = json.load(f)
        bills = []
        for move in moves:
            if move['move_type'] != 'out_invoice':
                continue
            articles = [
                line for line in move['line_ids']
                if line.get('display_type') == 'product'
                and (line.get('default_code') or self._account_demo_classified(
                    (line.get('name') or '').strip(),
                    line.get('account_code')).get('key'))
            ]
            if articles:
                bills.append(move)
        if not bills:
            return 0
        company = self._account_demo_company()
        Order = self.env['sale.order'].with_company(company)
        product_ids = self._account_demo_product_by_code()
        created = 0
        for bill in bills:
            partner = self.env['res.partner'].browse(
                self._account_demo_partner_by_ref(bill.get('partner_ref')))
            if not partner:
                continue
            order_lines = []
            for line in bill['line_ids']:
                if line.get('display_type') != 'product':
                    continue
                code = line.get('default_code') or self._account_demo_classified(
                    (line.get('name') or '').strip(),
                    line.get('account_code')).get('key')
                product_id = product_ids.get(code) if code else None
                if not product_id:
                    continue
                amount = abs((line.get('debit') or 0) - (line.get('credit') or 0))
                if amount <= 0:
                    continue
                # The bill line is matched on the article AND the amount:
                # one bill can carry the same article twice with different
                # amounts, and matching on the article alone gave the order
                # line the wrong quantity and price.
                bill_line = self.env['account.move.line'].search([
                    ('move_id.name', '=', bill.get('name')),
                    ('product_id', '=', product_id),
                    ('display_type', '=', 'product'),
                    ('balance', 'in', (amount, -amount)),
                ], limit=1)
                qty = bill_line.quantity if bill_line else 1.0
                price = bill_line.price_unit if bill_line else amount
                order_lines.append((0, 0, {
                    'product_id': product_id,
                    'name': self._account_demo_order_line_name(
                        line.get('name') or code),
                    'product_uom_qty': qty,
                    'price_unit': price or amount,
                }))
            if not order_lines:
                continue
            order = Order.create({
                'partner_id': partner.id,
                'company_id': company.id,
                'date_order': self._account_demo_order_date(bill, partner),
                'order_line': order_lines,
            })
            order.action_confirm()
            # Same as the purchase side: the order date is the invoice
            # date, not the day the demo happened to be loaded.
            order.with_context(check_move_validity=False).write({
                'date_order': bill.get('invoice_date') or bill['date'],
                'commitment_date': bill.get('invoice_date') or bill['date'],
            })
            bill_name = bill.get('name')
            if bill_name:
                self.env['account.move'].with_context(
                    check_move_validity=False).search([
                        ('name', '=', bill_name),
                        ('company_id', '=', company.id),
                    ], limit=1).write({'invoice_origin': order.name})
            created += 1
        _logger.info('account_demo: %s sale orders created', created)
        return created

    @api.model
    def _account_demo_purge_orphan_products(self):
        """Delete the products no invoice line and no stock move points at.

        generate_products.py proposes a product per unlinked line text, and
        a run after the quarters are loaded creates products for texts that
        the loader then links elsewhere -- 866 of them in account18_test,
        most with a person's name. A product nothing points at is not data,
        it is a leftover (design D8: remove, do not deactivate).

        The registry is kept: an article number in products.json.gz is an
        article whether or not this database happens to use it yet. So is
        every product a sale order line or an expense report points at --
        deleting the product under such a row leaves a dangling reference
        that fails on the next load.
        """
        registry = set(self._account_demo_product_registry())
        self.env.cr.execute("""
            SELECT pt.id
              FROM product_template pt
             WHERE NOT EXISTS (
                   SELECT 1 FROM account_move_line l
                     JOIN product_product pp ON pp.id = l.product_id
                    WHERE pp.product_tmpl_id = pt.id)
               AND NOT EXISTS (
                   SELECT 1 FROM stock_move sm
                     JOIN product_product pp ON pp.id = sm.product_id
                    WHERE pp.product_tmpl_id = pt.id)
        """)
        ids = [r[0] for r in self.env.cr.fetchall()]
        if not ids:
            return 0
        Product = self.env['product.template'].with_context(
            active_test=False).browse(ids)
        # The registry, and every product a sale order line or an expense
        # report points at: those rows were created by Odoo's own demo data
        # and the loader's own sale orders, and deleting the product under
        # them leaves a dangling reference that fails on the next load.
        self.env.cr.execute("""
            SELECT DISTINCT pp.product_tmpl_id
              FROM product_product pp
             WHERE pp.id IN (
                   SELECT product_id FROM sale_order_line
                    WHERE product_id IS NOT NULL
                   UNION ALL
                   SELECT product_id FROM hr_expense
                    WHERE product_id IS NOT NULL)
        """)
        in_use = {r[0] for r in self.env.cr.fetchall()}
        # A product a stock move, a quant or a picking still points at is
        # in use too: the orders now drive the stock, and deleting the
        # product under a move leaves a dangling reference.
        self.env.cr.execute("""
            SELECT DISTINCT pp.product_tmpl_id
              FROM product_product pp
             WHERE pp.id IN (
                   SELECT product_id FROM stock_move WHERE product_id IS NOT NULL
                   UNION ALL
                   SELECT product_id FROM stock_quant WHERE product_id IS NOT NULL
                   UNION ALL
                   SELECT product_id FROM stock_move_line WHERE product_id IS NOT NULL)
        """)
        in_use |= {r[0] for r in self.env.cr.fetchall()}
        keep = Product.filtered(
            lambda p: (p.default_code or '') in registry
            or p.id in in_use).ids
        drop = [i for i in ids if i not in keep]
        if not drop:
            return 0
        # The DMS folder is named after the product and refuses a name with
        # '/', so the bridge is skipped; the folders go with SQL, the same
        # way the moves' folders do.
        # A folder can hold files; they go first, or the FK stops the delete.
        self.env.cr.execute(
            "DELETE FROM dms_file WHERE directory_id IN ("
            "  SELECT id FROM dms_directory WHERE res_model = 'product.template'"
            "  AND res_id = ANY(%s) AND is_root_directory = false)", (drop,))
        self.env.cr.execute(
            "DELETE FROM dms_directory WHERE res_model = 'product.template' "
            "AND res_id = ANY(%s) AND is_root_directory = false", (drop,))
        # The other tables that can point at a product. A product that
        # nothing refers to still has rows in the combo and optional-rel
        # tables (Odoo's own demo data) -- the FK would stop the delete.
        self.env.cr.execute(
            'DELETE FROM product_supplierinfo WHERE product_tmpl_id = ANY(%s)',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM product_combo_item WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM product_optional_rel WHERE src_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))'
            ' OR dest_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop, drop))
        # Quants, lots and their move lines, then the products themselves.
        # A quant is the on-hand row; it exists for a product nothing else
        # refers to, and it holds the lot.
        self.env.cr.execute(
            'DELETE FROM stock_valuation_layer WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM stock_quant WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM stock_move_line WHERE lot_id IN ('
            '  SELECT id FROM stock_lot WHERE product_id IN ('
            '    SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s)))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM stock_lot WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        # The sale order templates first: a template line cannot be
        # orphaned (a check constraint demands a product), so the line and
        # option rows go, and the template with them.
        self.env.cr.execute(
            'DELETE FROM sale_order_template_line WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM sale_order_template_option WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM sale_order_template WHERE id NOT IN ('
            '  SELECT DISTINCT sale_order_template_id FROM sale_order_template_line)')
        # Expense reports and sale order lines that point at a product we
        # drop: the product goes, so the row goes with it. A product we
        # keep is in `keep` above and is never reached here.
        self.env.cr.execute(
            'DELETE FROM hr_expense WHERE product_id IN ('
            '  SELECT id FROM product_product WHERE product_tmpl_id = ANY(%s))',
            (drop,))
        self.env.cr.execute(
            'DELETE FROM product_template WHERE id = ANY(%s)', (drop,))
        _logger.info(
            'account_demo: purged %s orphan products (%s kept: they are in '
            'the registry)', len(drop), len(keep))
        return len(drop)

    @api.model
    def _account_demo_unreconcile_quarter(self, dataset):
        """Drop payments and reconciliation for the quarter.

        Order matters: full reconcile, then partial, then payments, then
        bank statement lines. account.payment refuses to unlink while its
        move is still reconciled.
        """
        year = dataset.year
        quarter = int(dataset.quarter)
        start = f'{year}-{(quarter - 1) * 3 + 1:02d}-01'
        end = (f'{year + 1}-01-01' if quarter == 4
               else f'{year}-{quarter * 3 + 1:02d}-01')
        domain = [
            ('date', '>=', start),
            ('date', '<', end),
            ('company_id', '=', self._account_demo_company().id),
        ]

        Full = self.env['account.full.reconcile']
        Partial = self.env['account.partial.reconcile']
        Payment = self.env['account.payment']
        BankLine = self.env['account.bank.statement.line']

        moves = self.search(domain)
        lines = moves.line_ids

        # 1. Full reconciliations touching these lines
        fulls = Full.search([
            '|',
            ('reconciled_line_ids', 'in', lines.ids),
            ('exchange_move_id', 'in', moves.ids),
        ])
        if fulls:
            fulls.unlink()

        # 2. Partial reconciliations
        partials = Partial.search([
            '|', ('debit_move_id', 'in', lines.ids),
            ('credit_move_id', 'in', lines.ids),
        ])
        if partials:
            partials.unlink()

        # 3. Payments in the quarter
        payments = Payment.search(domain)
        if payments:
            payments.with_context(force_delete=True).unlink()

        # 4. Bank statement lines in the quarter
        bank_lines = BankLine.search(domain)
        count = len(bank_lines)
        if bank_lines:
            bank_lines.with_context(force_delete=True).unlink()

        _logger.info(
            'account_demo: unreconciled %s — %s full, %s partial, %s payments, '
            '%s bank lines', dataset.name, len(fulls), len(partials),
            len(payments), count)
        return count
