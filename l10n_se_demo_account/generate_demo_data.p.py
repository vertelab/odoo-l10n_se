#!/usr/bin/env python3
"""Generate quarterly accounting demo datasets from the SFA production database.

Reads the moves for each quarter, maps accounts to BAS codes (which both
SFA and the demo company's se_K2 chart use), maps partners to the
anonymised demo partners, and writes one JSON file per quarter.

The output is what l10n_se_demo_account loads through demo.dataset.
"""
import gzip
import json
import os
import re
import statistics
import subprocess
import sys
from collections import Counter, defaultdict

SSH_HOST = '192.168.11.145'
SSH_DB = 'odoo-sfa-ce-18-se-production'

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, 'data', 'datasets')
PRODUCTS_PATH = os.path.join(HERE, 'data', 'products.json.gz')

# Article numbers sit in the invoice line text: "P00105: [MPR4NM] Motor...".
# Article numbers come in two shapes: "[MPR4NM]" and "[NRF 9046022]" /
# "[SN31-12V]". The first version matched only the first, so 838 lines
# carried an article number that never became a default_code -- and the
# loader could not link them. The classification module already had the
# wider pattern.
ARTNR = re.compile(r'\[([A-Z0-9][A-Z0-9-]*(?:\s+[A-Z0-9][A-Z0-9-]*)*)\]')
PURCHASE = ('in_invoice', 'in_refund')
SALE = ('out_invoice', 'out_refund')
# An article is a stock item when it is invoiced on a stock account. The
# vendor bills book articles on 1459 ("Change in stocks of finished
# goods"), the stock journal moves them between 1450 and 1455, and 1450
# ("Stocks of finished goods") is the balance the stock report must match.
# All three say "this is a stock item"; 1450 alone would miss every
# article that is only ever bought.
STOCK_ACCOUNTS = ('1450', '1455', '1459')
STOCK_BALANCE_ACCOUNT = '1450'

# Article numbers and article names are NOT anonymised. They are product
# designations (Sanicubic, Saniaccess), not personal data, and they carry no
# customer information -- the article number is what makes the data usable
# for purchase matching and AI invoice extraction. Customer and supplier
# names, organisation numbers and bank giro numbers ARE anonymised (see
# l10n_se_demo_company/generate_partners.py). This is a deliberate choice,
# not an oversight.

# 2023Q4 .. 2027Q4 — SFA accounting data starts 2023-10-31
QUARTERS = [(2023, 4)] + [
    (year, quarter)
    for year in (2024, 2025, 2026, 2027)
    for quarter in (1, 2, 3, 4)
]


def quarter_bounds(year, quarter):
    start_month = (quarter - 1) * 3 + 1
    start = f'{year}-{start_month:02d}-01'
    if quarter == 4:
        end = f'{year + 1}-01-01'
    else:
        end = f'{year}-{quarter * 3 + 1:02d}-01'
    return start, end


def run_sql(sql):
    """Run a query over ssh and return pipe-separated rows."""
    flat = ' '.join(sql.split())
    # Move line names contain '|' and would otherwise split the row in the
    # wrong place. '~|~' does not occur in the data and survives the shell.
    sep = '~|~' 
    cmd = [
        'ssh', '-o', 'ConnectTimeout=10', SSH_HOST,
        f'sudo -n -u postgres psql -d {SSH_DB} -At -F"{sep}" -c "{flat}"',
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return [line for line in out.stdout.splitlines() if line]


def fetch_moves(start, end):
    sql = f"""
        SELECT am.id, am.name, am.date, am.move_type,
               COALESCE(aj.code, ''), COALESCE(am.partner_id, 0),
               COALESCE(am.invoice_date, am.date),
               COALESCE(am.invoice_date_due, am.date),
               regexp_replace(COALESCE(am.payment_reference, ''), E'[\n\r\t]+', ' ', 'g')
        FROM account_move am
        LEFT JOIN account_journal aj ON aj.id = am.journal_id
        WHERE am.state = 'posted'
          AND am.date >= '{start}' AND am.date < '{end}'
        ORDER BY am.id
    """
    rows = []
    for line in run_sql(sql):
        parts = line.split('~|~')
        if len(parts) != 9:
            continue
        rows.append({
            'id': int(parts[0]),
            'name': parts[1],
            'date': parts[2],
            'move_type': parts[3],
            'journal_code': parts[4],
            'partner_id': int(parts[5]),
            'invoice_date': parts[6],
            'invoice_date_due': parts[7],
            'payment_reference': parts[8],
        })
    return rows


def fetch_lines(move_ids):
    if not move_ids:
        return {}
    ids = ','.join(str(i) for i in move_ids)
    sql = f"""
        SELECT aml.move_id, COALESCE(aa.code_store->>'1', ''),
               COALESCE(aml.partner_id, 0), aml.debit, aml.credit,
               regexp_replace(COALESCE(aml.name, ''), E'[\\n\\r\\t]+', ' ', 'g'), COALESCE(aml.display_type, ''),
               COALESCE(aml.sequence, 0), COALESCE(aml.date_maturity, aml.date),
               COALESCE(at.name->>'en_US', ''),
               COALESCE(aml.quantity, 0), COALESCE(aml.price_unit, 0)
        FROM account_move_line aml
        LEFT JOIN account_account aa ON aa.id = aml.account_id
        LEFT JOIN account_tax at ON at.id = aml.tax_line_id
        WHERE aml.move_id IN ({ids})
        ORDER BY aml.move_id, aml.sequence, aml.id
    """
    result = {}
    for line in run_sql(sql):
        parts = line.split('~|~')
        if len(parts) != 12:
            continue
        mid = int(parts[0])
        result.setdefault(mid, []).append({
            'account_code': parts[1],
            'partner_id': int(parts[2]),
            'debit': float(parts[3] or 0),
            'credit': float(parts[4] or 0),
            'name': parts[5],
            'display_type': parts[6],
            'sequence': int(parts[7] or 0),
            'date_maturity': parts[8],
            'tax_name': parts[9],
            # SFA has a quantity and a unit price. The first version of the
            # loader did not read them: a purchase line on 144 232 kr for an
            # article that sells for 7 311 kr was read as one article, not
            # as 20, and the derived quantity had to guess.
            'quantity': float(parts[10] or 0),
            'price_unit': float(parts[11] or 0),
        })
    return result


def fetch_partner_ids():
    """Partners with invoices in the demo period — the ones that were anonymised."""
    sql = """
        SELECT DISTINCT partner_id FROM account_move
        WHERE move_type IN ('out_invoice', 'in_invoice')
          AND partner_id IS NOT NULL
          AND date >= '2023-10-01' AND date < '2028-01-01'
    """
    return {int(r) for r in run_sql(sql) if r.isdigit()}


def _median(values):
    """Median of a non-empty list, or None."""
    return statistics.median(values) if values else None


def build_product_registry():
    """Build the article registry from the quarterly files.

    Reads the already generated quarters -- not the SFA database -- so the
    registry and the invoice lines can never drift apart: both come from the
    same files. Purchase, sale and stock-journal lines are all read: an
    article that is only sold still becomes a product (with no cost), and an
    article that only appears in a stock move still gets a product so the
    move can be linked.

    Returns the dict written to products.json.gz.
    """
    names = {}
    accounts = defaultdict(set)
    buy_prices = defaultdict(list)
    sell_prices = defaultdict(list)
    suppliers = defaultdict(Counter)

    for year, quarter in QUARTERS:
        path = os.path.join(OUT_DIR, f'{year}q{quarter}.json.gz')
        if not os.path.exists(path):
            continue
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            moves = json.load(f)
        for move in moves:
            is_buy = move['move_type'] in PURCHASE
            is_sell = move['move_type'] in SALE
            if not (is_buy or is_sell):
                continue
            for line in move['line_ids']:
                if line.get('display_type') != 'product':
                    continue
                hit = ARTNR.search(line.get('name') or '')
                if not hit:
                    continue
                article = hit.group(1)
                accounts[article].add(line['account_code'])
                # The name is the text after the article number. Purchase
                # lines carry an SFA document prefix ("P00105: [ARTNR] Name"),
                # sale lines do not ("[ARTNR] Name") -- strip whatever sits
                # before the article number, then the leading colon.
                name = line['name'][hit.end():].lstrip(': ').strip()
                if name and article not in names:
                    names[article] = name
                amount = abs((line.get('debit') or 0) - (line.get('credit') or 0))
                # Zero-amount lines (free samples, rounding) carry no price
                # information and would drag the median to zero.
                if amount <= 0:
                    continue
                # The unit price from SFA, not the line amount: a purchase
                # line of 144 232 kr is 88 pumps at 1 639 -- a median of the
                # amounts sets the standard price 88 times too high, and the
                # stock value with it. Fall back to the amount when the
                # source has no price.
                unit = line.get('price_unit') or 0.0
                value = unit if unit > 0 else amount
                if is_buy:
                    buy_prices[article].append(value)
                    if move.get('partner_ref'):
                        suppliers[article][move['partner_ref']] += 1
                elif is_sell:
                    sell_prices[article].append(value)

    products = {}
    for article in sorted(accounts):
        accs = sorted(accounts[article])
        stocked = any(a in accs for a in STOCK_ACCOUNTS)
        buys = buy_prices.get(article) or []
        sells = sell_prices.get(article) or []
        products[article] = {
            'default_code': article,
            'name': names.get(article) or article,
            'is_storable': stocked,
            'standard_price': round(_median(buys), 2) if buys else 0.0,
            'list_price': round(_median(sells), 2) if sells else 0.0,
            'supplier_ref': (suppliers[article].most_common(1)[0][0]
                             if suppliers[article] else None),
            'category': 'lager' if stocked else 'kostnad',
            'accounts': accs,
            'mixed_accounts': stocked and len(accs) > 1,
        }
    return products


def write_product_registry(products):
    """Write products.json.gz deterministically (sorted, no timestamps).

    gzip stamps the header with the current time by default, so two runs
    produced byte-different files with identical content. mtime=0 makes the
    file bit-identical, which is what "generated artefact" has to mean.
    """
    payload = json.dumps(products, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode('utf-8')
    with gzip.GzipFile(PRODUCTS_PATH, 'wb', mtime=0) as f:
        f.write(payload)
    size = os.path.getsize(PRODUCTS_PATH) / 1024
    stocked = sum(1 for p in products.values() if p['is_storable'])
    only_sold = sum(1 for p in products.values()
                    if not p['is_storable'] and p['standard_price'] == 0)
    print(f"artikelregister: {len(products)} artiklar "
          f"({stocked} lagerforda, {only_sold} bara salda), {size:.0f} kB",
          file=sys.stderr)


def synthesise_from(template_moves, year, quarter, seed,
                    partner_pool=None):
    """Build a quarter from another quarter's shape.

    Used for 2027, which does not exist in the source. Same move types,
    journals and account structure — dates shifted into the target
    quarter and amounts scaled slightly.

    ``partner_pool`` (optional) lets the caller re-draw the partner on
    each invoice, so two quarters built from the same template do not
    invoice the exact same customers. Without it the partner is kept.
    """
    import hashlib
    import random

    rng = random.Random(seed)
    start, end = quarter_bounds(year, quarter)
    start_y, start_m = int(start[:4]), int(start[5:7])
    end_y, end_m = (int(end[:4]), int(end[5:7])) if end[5:7] != '01' else (int(end[:4]), 12)
    months = [(start_y, start_m), (start_y, start_m + 1), (start_y, start_m + 2)]

    out = []
    for i, m in enumerate(template_moves):
        src_month = int(m['date'][5:7])
        target_y, target_m = months[(src_month - 1) % 3]
        day = int(m['date'][8:10])
        # Clamp to the target month's length — 31 January must not become
        # 31 February.
        import calendar
        last = calendar.monthrange(target_y, target_m)[1]
        new_date = f'{target_y}-{target_m:02d}-{min(day, last):02d}'
        scale = 1.0 + rng.uniform(-0.12, 0.12)
        lines = []
        for ln in m['line_ids']:
            lines.append({
                **ln,
                'debit': round(ln['debit'] * scale, 2),
                'credit': round(ln['credit'] * scale, 2),
                'date_maturity': new_date,
            })
        # Sequence numbers must be unique inside a quarter. The template
        # quarter's numbers are reused, so each move gets a new index.
        prefix = m['name'].split('/')[0]
        new_name = f"{prefix}/{year}/{target_m:02d}/{i + 1:04d}"
        # Rounding the scaled amounts can leave a one-öre gap. Absorb it in
        # the largest line so every generated move balances exactly.
        debit = sum(ln['debit'] for ln in lines)
        credit = sum(ln['credit'] for ln in lines)
        gap = round(debit - credit, 2)
        if abs(gap) >= 0.01 and lines:
            biggest = max(lines, key=lambda ln: ln['debit'] + ln['credit'])
            if biggest['debit'] >= biggest['credit']:
                biggest['debit'] = round(biggest['debit'] - gap, 2)
            else:
                biggest['credit'] = round(biggest['credit'] + gap, 2)
        partner_ref = m.get('partner_ref')
        if partner_pool and m['move_type'] in (
                'out_invoice', 'in_invoice', 'out_refund', 'in_refund'):
            partner_ref = 'DEMO-%s' % rng.choice(partner_pool)
        out.append({
            **m,
            'name': new_name,
            'date': new_date,
            'invoice_date': new_date,
            'invoice_date_due': new_date,
            'partner_ref': partner_ref,
            'line_ids': lines,
        })
    return out


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    known_partners = fetch_partner_ids()
    print(f"kända demopartners: {len(known_partners)}", file=sys.stderr)

    total = 0
    for year, quarter in QUARTERS:
        start, end = quarter_bounds(year, quarter)
        moves = fetch_moves(start, end)
        if not moves:
            print(f"{year}Q{quarter}: inga moves", file=sys.stderr)
            continue
        lines = fetch_lines([m['id'] for m in moves])

        out = []
        for m in moves:
            if m.get('journal_code') == 'STJ':
                # The stock journal is not loaded any more: the purchase
                # and sale orders drive the stock, and their receipts and
                # deliveries book 1450/1459. An STJ entry on top of that
                # would book the same movement twice.
                continue
            partner = m['partner_id']
            # SFA has 'rounding' lines (öresutjämning). Odoo's
            # _compute_balance resets balance to 0 for them on invoices, so
            # the amount is folded into the payment_term line here instead
            # of being written as its own row.
            raw_lines = m['_lines'] if '_lines' in m else lines.get(m['id'], [])
            rounding = sum((ln['debit'] or 0) - (ln['credit'] or 0)
                           for ln in raw_lines
                           if ln.get('display_type') == 'rounding')
            kept = [ln for ln in raw_lines if ln.get('display_type') != 'rounding']
            if rounding and kept:
                target = next((ln for ln in kept
                               if ln.get('display_type') == 'payment_term'), None)
                if target is None:
                    target = max(kept, key=lambda ln: ln['debit'] + ln['credit'])
                if target['credit']:
                    target['credit'] = round(target['credit'] - rounding, 2)
                else:
                    target['debit'] = round(target['debit'] + rounding, 2)
            out.append({
                'name': m['name'],
                'date': m['date'],
                'move_type': m['move_type'],
                'journal_code': m['journal_code'],
                'partner_ref': f'DEMO-{partner}' if partner in known_partners else '',
                'invoice_date': m['invoice_date'],
                'invoice_date_due': m['invoice_date_due'],
                'payment_reference': m['payment_reference'],
                'line_ids': [
                    {
                        'account_code': ln['account_code'],
                        'partner_ref': (f"DEMO-{ln['partner_id']}"
                                        if ln['partner_id'] in known_partners
                                        else ''),
                        'debit': ln['debit'],
                        'credit': ln['credit'],
                        'name': ln['name'],
                        'display_type': ln['display_type'],
                        'sequence': ln['sequence'],
                        'date_maturity': ln['date_maturity'],
                        'tax_name': ln['tax_name'],
                        # The article number, when the line carries one.
                        # The loader links the line to its product with it;
                        # the text is left untouched.
                        'default_code': (
                            ARTNR.search(ln['name']).group(1)
                            if ln.get('name') and ARTNR.search(ln['name'])
                            else ''),
                        # The quantity and the unit price from SFA. They were
                        # in the source all along; the generator simply did
                        # not carry them. Without them a purchase line of
                        # 144 232 kr had to be guessed as "1 x 144 232".
                        'quantity': ln.get('quantity') or 0.0,
                        'price_unit': ln.get('price_unit') or 0.0,
                    }
                    for ln in kept
                ],
            })

        path = os.path.join(OUT_DIR, f'{year}q{quarter}.json.gz')
        with gzip.open(path, 'wt', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
        size = os.path.getsize(path) / 1024
        total += len(out)
        print(f"{year}Q{quarter}: {len(out)} moves, {size:.0f} kB",
              file=sys.stderr)

    # 2027 does not exist in the source. Build it from the four 2026
    # quarters so each 2027 quarter keeps the shape of "the same quarter
    # last year" -- a business grows quarter over quarter, it does not
    # repeat Q1 four times.
    #
    # The first version of this block used ONE template (2026Q1) for all
    # four 2027 quarters. The seed only scaled the amounts, so the four
    # quarters ended up with identical move names, identical accounts and
    # identical invoice lines -- four copies of Q1. That is why 2027 looked
    # cyclic in the database.
    for quarter in (1, 2, 3, 4):
        template = None
        for year in (2026, 2025, 2024):
            path = os.path.join(OUT_DIR, f'{year}q{quarter}.json.gz')
            if os.path.exists(path):
                with gzip.open(path, 'rt', encoding='utf-8') as f:
                    template = json.load(f)
                print(f"2027Q{quarter} mall: {year}Q{quarter} "
                      f"({len(template)} moves)", file=sys.stderr)
                break
        if not template:
            print(f"2027Q{quarter}: ingen mall, hoppar", file=sys.stderr)
            continue
        out = synthesise_from(template, 2027, quarter,
                              seed=2027 * 10 + quarter,
                              partner_pool=sorted(known_partners))
        path = os.path.join(OUT_DIR, f'2027q{quarter}.json.gz')
        with gzip.open(path, 'wt', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
        total += len(out)
        print(f"2027Q{quarter}: {len(out)} moves (syntetisk från "
              f"{2026 if template else '?'}Q{quarter})", file=sys.stderr)

    print(f"totalt {total} moves", file=sys.stderr)

    # The article registry is built from the files just written, so it can
    # never describe articles the invoices do not contain.
    write_product_registry(build_product_registry())


if __name__ == '__main__':
    main()
