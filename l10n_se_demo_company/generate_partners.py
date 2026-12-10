#!/usr/bin/env python3
"""Generate anonymised demo partners from the SFA production database.

Reads the partners that actually have invoices in 2024-2027, replaces every
identifying field (name, org number, VAT, address, bank giro) with invented
data, and writes an XML data file for l10n_se_demo_company.

The structure is preserved: same number of customers and suppliers, the same
customer/supplier split, and company-vs-person distribution. Only the
identities change.
"""
import hashlib
import os
import re
import subprocess
import sys

# The SFA database is only reachable over SSH on that host, not over TCP
# from here. The query is run through ssh and the rows are read from stdin
# instead — see fetch_rows() below.
SSH_HOST = '192.168.11.145'
SSH_DB = 'odoo-sfa-ce-18-se-production'

OUT = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    'data', 'partners.xml')

# Invented company names. Deterministic order, no relation to the source.
COMPANY_WORDS = [
    'Nordkap', 'Berglind', 'Sjöhaga', 'Fjällmark', 'Stenbro', 'Vitsippa',
    'Granlund', 'Havsörn', 'Kvarnvik', 'Lindbacke', 'Örtagård', 'Svedjemo',
    'Tornfallet', 'Vindskydd', 'Ängsmark', 'Björkdal', 'Cederskog', 'Duvholm',
    'Ekbacken', 'Furuvik', 'Grankulla', 'Hedlunda', 'Isdala', 'Junibacken',
    'Kilfors', 'Ljusdal', 'Mossberg', 'Norrsken', 'Ormberg', 'Pilgård',
    'Rimforsa', 'Solvik', 'Timrå', 'Ulvsjö', 'Vallmo', 'Ytterby',
    'Åkerslund', 'Älvdal', 'Ödeshög', 'Storfors', 'Lillhamra', 'Mellby',
    'Sörgården', 'Norrgården', 'Västanvik', 'Östanfors', 'Mittåsen',
    'Högfors', 'Låglanda', 'Bredvik',
]
COMPANY_SUFFIX = [
    'AB', 'AB', 'AB', 'AB', 'Sverige AB', 'Nordic AB', 'Gruppen AB',
    'Teknik AB', 'Service AB', 'Partner AB', 'Industri AB', 'Handel AB',
]

FIRST_NAMES = [
    'Alva', 'Bengt', 'Cecilia', 'Dan', 'Elin', 'Folke', 'Greta', 'Håkan',
    'Ines', 'Jonas', 'Kajsa', 'Lars', 'Maja', 'Nils', 'Olga', 'Per',
    'Qarin', 'Rolf', 'Sara', 'Tore', 'Ulla', 'Viktor', 'Wilma', 'Yngve',
    'Åsa', 'Ärling', 'Örjan', 'Beata', 'Casper', 'Dagny', 'Evert', 'Frida',
    'Göran', 'Hedvig', 'Ivar', 'Josefin', 'Klas', 'Lovisa', 'Magnus', 'Nora',
    'Oskar', 'Petra', 'Rasmus', 'Signe', 'Tobias', 'Ulrika', 'Valter', 'Ylva',
    'Åke', 'Örjan', 'Bertil', 'Carina', 'Douglas', 'Ebba', 'Filip', 'Gunilla',
    'Henrik', 'Isabella', 'Joakim', 'Kristina', 'Leif', 'Monica', 'Niklas',
]
LAST_NAMES = [
    'Ahlberg', 'Bergström', 'Cederlund', 'Dahlgren', 'Eklund', 'Falk',
    'Grenholm', 'Hedberg', 'Isaksson', 'Jonsson', 'Kallström', 'Lindqvist',
    'Malmberg', 'Nordström', 'Olausson', 'Palmgren', 'Qvist', 'Rydell',
    'Sandberg', 'Thorsell', 'Udd', 'Vesterlund', 'Wahlgren', 'Ytterberg',
    'Åkerlind', 'Ängqvist', 'Öberg', 'Bäckman', 'Cronvall', 'Dufva',
    'Engvall', 'Forsell', 'Gustafsson', 'Hultgren', 'Ivarsson', 'Jernberg',
    'Kvarnström', 'Lundell', 'Moberg', 'Nyström',
]

CITIES = [
    ('Stockholm', '111 20'), ('Göteborg', '411 03'), ('Malmö', '211 20'),
    ('Uppsala', '753 20'), ('Västerås', '721 30'), ('Örebro', '702 10'),
    ('Linköping', '582 20'), ('Helsingborg', '252 20'), ('Jönköping', '553 20'),
    ('Norrköping', '602 20'), ('Lund', '221 00'), ('Umeå', '903 20'),
    ('Gävle', '802 50'), ('Borås', '501 10'), ('Södertälje', '151 20'),
    ('Eskilstuna', '632 20'), ('Halmstad', '302 30'), ('Växjö', '352 30'),
    ('Karlstad', '651 80'), ('Sundsvall', '852 30'),
]

STREETS = [
    'Industrivägen', 'Verkstadsgatan', 'Handelsvägen', 'Norra Strandgatan',
    'Södra Esplanaden', 'Fabriksgatan', 'Lagervägen', 'Kontorsvägen',
    'Bergsgatan', 'Sjövägen', 'Järnvägsgatan', 'Storgatan', 'Skolgatan',
    'Parkvägen', 'Björkallén', 'Ekvägen', 'Hantverkargatan', 'Smedjegatan',
]


def stable_int(key, modulo):
    """Deterministic index from a key — same source always maps the same way."""
    h = hashlib.sha256(key.encode('utf-8')).hexdigest()
    return int(h[:12], 16) % modulo


def _luhn_check_digit(digits):
    """Swedish org numbers use the Luhn algorithm over the first 9 digits."""
    total = 0
    for i, ch in enumerate(digits):
        d = int(ch)
        # Positions alternate: double every other digit starting from the first
        if i % 2 == 0:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return (10 - total % 10) % 10


def fake_orgnr(key):
    """Invented but Luhn-valid Swedish org number, 556xxx-xxxx."""
    base = f"556{stable_int(key + 'org', 10 ** 7):07d}"  # 10 digits, last is check
    first9 = base[:9]
    check = _luhn_check_digit(first9)
    return f"{first9[:6]}-{first9[6:]}{check}"


def fake_vat(key):
    """VAT number: SE + the 10 org number digits + 01. No extra check digit."""
    orgnr = fake_orgnr(key).replace('-', '')  # 10 digits
    return 'SE' + orgnr + '01'                # 12 digits after SE


# EU member states, with the country code the VAT number carries and the
# format the number must have. The demo data books EU acquisitions on 2645/
# 2614 for seven suppliers; those partners are registered as SE today,
# which makes the VAT account and the partner contradict each other.
EU_COUNTRIES = [
    ('AT', 'ATU########', 'Österrike'),
    ('BE', 'BE0#########', 'Belgien'),
    ('DK', 'DK########', 'Danmark'),
    ('EE', 'EE#########', 'Estland'),
    ('FI', 'FI########', 'Finland'),
    ('DE', 'DE#########', 'Tyskland'),
    ('NL', 'NL#########B##', 'Nederländerna'),
    ('PL', 'PL##########', 'Polen'),
]

# The VAT number format per country, as a regex -- the shape only.
VAT_FORMATS = {
    'SE': r'SE\d{10}01',
    'AT': r'ATU\d{8}',
    'BE': r'BE0\d{10}',
    'DK': r'DK\d{8}',
    'EE': r'EE\d{9}',
    'FI': r'FI\d{8}',
    'DE': r'DE\d{9}',
    'NL': r'NL\d{9}B\d{2}',
    'PL': r'PL\d{10}',
}


def _luhn_ok(digits):
    """Luhn over a digit string, check digit included."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _mod97_ok(digits):
    return int(digits) % 97 == 1


def validate_vat_checksum(number):
    """The country's own check, not just the shape (task 3.3).

    A number that passes the regex can still be wrong; this is the check
    the country's tax authority would run. Only the countries the demo
    data needs are implemented -- an unknown country is a hard error, so a
    new country cannot slip through unchecked.
    """
    country = number[:2]
    body = number[2:]
    if country == 'SE':
        org, suffix = body[:10], body[10:]
        if suffix != '01':
            raise ValueError(f'{number!r}: SE VAT must end in 01')
        if not _luhn_ok(org):
            raise ValueError(f'{number!r}: SE org number fails Luhn')
    elif country == 'DE':
        # ISO 7064 MOD 11,10 over the first eight digits.
        product, sum_ = 10, 0
        for ch in body[:8]:
            sum_ = (product + int(ch)) % 10 or 10
            product = (2 * sum_) % 11
        check = 11 - product
        if check == 10:
            check = 0
        if check != int(body[8]):
            raise ValueError(f'{number!r}: DE VAT fails MOD 11,10')
    elif country == 'NL':
        # NL: nine digits + B + two digits. The nine digits are a MOD 11
        # check where the ninth digit is the check, and the B-suffix (the
        # two digits after B) is a separate check: 97 minus the nine-digit
        # number modulo 97.
        digits = body[:9]
        if body[9] != 'B' or not body[10:].isdigit():
            raise ValueError(f'{number!r}: NL VAT must carry B + 2 digits')
        total = sum(int(d) * w for d, w in zip(digits[:8], (9, 8, 7, 6, 5, 4, 3, 2)))
        if total % 11 != int(digits[8]):
            raise ValueError(f'{number!r}: NL VAT fails MOD 11')
        if 97 - (int(digits) % 97) != int(body[10:]):
            raise ValueError(f'{number!r}: NL VAT fails the B-suffix check')
    elif country == 'BE':
        # The leading 0 is part of the number: BE0 + 9 digits, where the
        # last two are the check. The whole thing is 1 modulo 97.
        if not _mod97_ok(body):
            raise ValueError(f'{number!r}: BE VAT fails MOD 97')
    elif country == 'DK':
        total = sum(int(d) * w
                    for d, w in zip(body[:8], (2, 7, 6, 5, 4, 3, 2, 1)))
        if total % 11 != 0:
            raise ValueError(f'{number!r}: DK VAT fails MOD 11')
    elif country == 'FI':
        total = sum(int(d) * w
                    for d, w in zip(body[:7], (7, 9, 10, 5, 8, 4, 2)))
        if (11 - total % 11) % 11 != int(body[7]):
            raise ValueError(f'{number!r}: FI VAT fails MOD 11')
    elif country == 'EE':
        total = sum(int(d) * w
                    for d, w in zip(body[:8], (3, 7, 1, 3, 7, 1, 3, 7)))
        if (10 - total % 10) % 10 != int(body[8]):
            raise ValueError(f'{number!r}: EE VAT fails the check digit')
    elif country == 'PL':
        weights = (6, 5, 7, 2, 3, 4, 5, 6, 7)
        total = sum(int(d) * w for d, w in zip(body[:9], weights))
        if total % 11 != int(body[9]):
            raise ValueError(f'{number!r}: PL VAT fails MOD 11')
    elif country == 'AT':
        # ATU + 8 digits. The check digit is 10 - ((sum of the first seven
        # digits, with 1 and 2 alternating starting at 1, cross-summed) + 4)
        # modulo 10. Odoo's own example is ATU12345675, which this must
        # reproduce -- otherwise the partner is rejected at load.
        digits = [int(d) for d in body[1:8]]
        total = sum(sum(int(x) for x in str(d * w))
                    for d, w in zip(digits, (1, 2, 1, 2, 1, 2, 1)))
        if (10 - (total + 4) % 10) % 10 != int(body[8]):
            raise ValueError(f'{number!r}: AT VAT fails the check digit')
    else:
        raise ValueError(f'{number!r}: no VAT checksum for {country!r}')


def _nl_nine_ok(nine):
    """The MOD 11 check on the nine digits of a Dutch VAT number."""
    total = sum(int(d) * w for d, w in zip(nine[:8], (9, 8, 7, 6, 5, 4, 3, 2)))
    if total % 11 != int(nine[8]):
        raise ValueError(f'{nine!r}: NL VAT fails MOD 11')


def _check_digit(body, check, width=1):
    """Append the check digit ``check(body)`` produces, trying 0-9 (or 00-99).

    ``width`` is 2 for Belgium, whose check is two digits; every other
    country accepts the first single-digit hit.
    """
    for d in range(10 ** width):
        candidate = f'{body}{d:0{width}d}'
        try:
            check(candidate)
            return candidate
        except ValueError:
            continue
    raise ValueError(f'no check digit makes {body!r} valid')


def fake_eu_vat(key, country):
    """An invented but checksum-correct VAT number for an EU country.

    The number is built from the partner key, so the same supplier always
    gets the same number, and the check digit is computed with the
    country's own algorithm -- a number that only looks right is exactly
    the mistake this must not make. ``validate_vat`` is the final gate.
    """
    digits = str(stable_int(key + 'eu', 10 ** 10)).rjust(10, '0')
    if country == 'AT':
        body = 'ATU' + digits[:7]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    elif country == 'BE':
        # BE: the last two digits are 97 minus the number modulo 97,
        # so the whole number is 1 modulo 97.
        body = '0' + digits[:8]
        number = 'BE' + _check_digit(body, lambda n: validate_vat_checksum(
            'BE' + n), width=2)
    elif country == 'DK':
        body = 'DK' + digits[:7]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    elif country == 'EE':
        body = 'EE' + digits[:8]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    elif country == 'FI':
        body = 'FI' + digits[:7]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    elif country == 'DE':
        body = 'DE' + digits[:8]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    elif country == 'NL':
        # NL: nine digits (the last is a MOD 11 check) + B + two digits.
        body = 'NL' + digits[:8]
        nine = _check_digit(
            body, lambda n: _nl_nine_ok(n[2:]))
        number = nine + 'B' + f'{97 - (int(nine[2:]) % 97):02d}'
    elif country == 'PL':
        body = 'PL' + digits[:9]
        number = _check_digit(body, lambda n: validate_vat_checksum(n))
    else:
        raise ValueError(f'no VAT format for {country}')
    validate_vat(number)
    return number


def validate_vat(number):
    """Check a VAT number against its country's format (task 3.3).

    Raises instead of returning False: a number that does not match its
    country is a generator bug, and it must stop the run.

    The SE check is the strict one: SE + ten digits + 01, where the ten
    digits are the org number the partner also carries. The EU formats are
    prefix + digit count, which is what the country's own check would
    reject first; the checksum is not reproduced here.
    """
    country = (number or '')[:2].upper()
    pattern = VAT_FORMATS.get(country)
    if not pattern:
        raise ValueError(f'{number!r}: no VAT format for country {country!r}')
    if not re.fullmatch(pattern, number):
        raise ValueError(
            f'{number!r} does not match the {country} format {pattern}')
    validate_vat_checksum(number)



def fake_bankgiro(key):
    n = stable_int(key + 'bg', 10 ** 8)
    return f"{n:08d}"[:7] + '-' + f"{n:08d}"[7:]


def fake_name(key, is_company):
    if is_company:
        w = COMPANY_WORDS[stable_int(key + 'w', len(COMPANY_WORDS))]
        s = COMPANY_SUFFIX[stable_int(key + 's', len(COMPANY_SUFFIX))]
        return f"{w} {s}"
    f = FIRST_NAMES[stable_int(key + 'f', len(FIRST_NAMES))]
    l = LAST_NAMES[stable_int(key + 'l', len(LAST_NAMES))]
    return f"{f} {l}"


def fake_address(key):
    street = STREETS[stable_int(key + 'st', len(STREETS))]
    num = 1 + stable_int(key + 'nr', 180)
    city, zipc = CITIES[stable_int(key + 'c', len(CITIES))]
    return street, str(num), zipc, city


def xml_escape(s):
    if s is None:
        return ''
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


QUERY = """
        SELECT rp.id, rp.name, rp.is_company,
               (SELECT count(*) FROM account_move am
                  WHERE am.partner_id = rp.id
                    AND am.move_type = 'out_invoice'
                    AND am.date >= '2023-10-01' AND am.date < '2028-01-01') AS n_customer,
               (SELECT count(*) FROM account_move am
                  WHERE am.partner_id = rp.id
                    AND am.move_type = 'in_invoice'
                    AND am.date >= '2023-10-01' AND am.date < '2028-01-01') AS n_supplier,
               (SELECT mode() WITHIN GROUP (ORDER BY am.invoice_date_due - am.invoice_date)
                  FROM account_move am
                 WHERE am.partner_id = rp.id
                   AND am.move_type = 'in_invoice'
                   AND am.invoice_date IS NOT NULL
                   AND am.invoice_date_due IS NOT NULL
                   AND am.date >= '2023-10-01' AND am.date < '2028-01-01') AS term_days,
               (SELECT mode() WITHIN GROUP (ORDER BY aa.code_store->>'1')
                  FROM account_move_line l
                  JOIN account_move am ON am.id = l.move_id
                  JOIN account_account aa ON aa.id = l.account_id
                 WHERE am.partner_id = rp.id
                   AND am.move_type = 'in_invoice'
                   AND aa.code_store->>'1' IN ('2641', '2645', '2614')
                   AND am.date >= '2023-10-01' AND am.date < '2028-01-01') AS vat_account
        FROM res_partner rp
        WHERE rp.id IN (
            SELECT DISTINCT partner_id FROM account_move
            WHERE move_type IN ('out_invoice', 'in_invoice')
              AND partner_id IS NOT NULL
              AND date >= '2023-10-01' AND date < '2028-01-01')
        ORDER BY rp.id
"""


def fetch_rows():
    """Run the query over ssh and parse the pipe-separated output."""
    sql = QUERY.replace('"', '\\"').replace('\n', ' ')
    cmd = [
        'ssh', '-o', 'ConnectTimeout=10', SSH_HOST,
        f'sudo -n -u postgres psql -d {SSH_DB} -At -F"|" -c "{sql}"',
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True)
    rows = []
    for line in out.stdout.strip().splitlines():
        parts = line.split('|')
        if len(parts) != 7:
            continue
        pid, name, is_company, n_cust, n_supp, term, vat_acct = parts
        rows.append({
            'id': int(pid),
            'name': name,
            'is_company': is_company == 't',
            'n_customer': int(n_cust or 0),
            'n_supplier': int(n_supp or 0),
            'term_days': int(term) if term else None,
            'vat_account': vat_acct or '',
        })
    return rows


def main():
    rows = fetch_rows()
    print(f"partners: {len(rows)}", file=sys.stderr)

    used_names = set()
    out = []
    for r in rows:
        key = f"sfa-{r['id']}"
        is_company = bool(r['is_company'])
        name = fake_name(key, is_company)
        # Guarantee unique names — a collision would merge two partners.
        n = 1
        while name in used_names:
            n += 1
            name = fake_name(key + str(n), is_company)
        used_names.add(name)

        street, num, zipc, city = fake_address(key)
        is_customer = r['n_customer'] > 0
        is_supplier = r['n_supplier'] > 0

        # Country from the VAT account (task 3.2): an EU acquisition is
        # booked on 2645/2614, a Swedish purchase on 2641. A supplier with
        # no VAT account at all is Swedish.
        is_eu = r['vat_account'] in ('2645', '2614')
        if is_eu:
            country = EU_COUNTRIES[stable_int(key + 'eu-c',
                                              len(EU_COUNTRIES))][0]
            vat = fake_eu_vat(key, country) if is_company else ''
        else:
            country = 'SE'
            vat = fake_vat(key) if is_company else ''
        if vat:
            validate_vat(vat)
        if is_eu:
            # The country and the VAT number must agree: a DE partner with
            # an SE number is exactly the contradiction this fixes.
            if not vat.startswith(country):
                raise ValueError(
                    f'DEMO-{r["id"]}: country {country} but VAT {vat!r}')
            if not is_company:
                raise ValueError(
                    f'DEMO-{r["id"]}: EU acquisition on a person, no VAT')

        out.append({
            'id': r['id'],
            'name': name,
            'is_company': is_company,
            'street': f"{street} {num}",
            'zip': zipc,
            'city': city,
            'country': country,
            'vat': vat,
            'orgnr': fake_orgnr(key) if is_company else '',
            'bankgiro': fake_bankgiro(key),
            'customer': is_customer,
            'supplier': is_supplier,
            'term_days': r['term_days'],
        })

    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('<?xml version="1.0" encoding="utf-8"?>\n')
        f.write('<odoo>\n')
        # No noupdate: the partners are generated, and a regeneration must
        # reach a database that already has them. With noupdate="1" the
        # country and the VAT number written the first time stayed forever
        # -- the EU fix never arrived.
        f.write('    <data>\n\n')
        f.write('        <!-- ================================================== -->\n')
        f.write('        <!-- Customers and suppliers                                    -->\n')
        f.write('        <!--                                                             -->\n')
        f.write('        <!-- Generated from the SFA production database and anonymised:  -->\n')
        f.write('        <!-- name, org number, VAT, address and bank giro are invented.  -->\n')
        f.write('        <!-- Structure (count, customer/supplier split, company vs       -->\n')
        f.write('        <!-- person) is preserved from the source.                       -->\n')
        f.write('        <!-- ================================================== -->\n\n')
        f.write('        <!-- ================================================== -->\n')
        f.write('        <!-- Payment terms, one per delay the invoices use          -->\n')
        f.write('        <!-- ================================================== -->\n\n')
        for days in sorted({p['term_days'] for p in out
                            if p['term_days'] is not None}):
            f.write(f'        <record id="payment_term_{days}" '
                    'model="account.payment.term">\n')
            f.write(f'            <field name="name">{days} days</field>\n')
            # The line is written with (0, 0, ...) on the parent record, so
            # the percent line exists before the term's constraint runs.
            # A separate <record> for the line does not: the term is
            # validated with no lines at all ("must have at least one
            # percent line").
            f.write('            <field name="line_ids" eval="'
                    "[Command.clear(), Command.create("
                    "{'value': 'percent', 'value_amount': 100.0, "
                    f"'nb_days': {days}, "
                    "'delay_type': 'days_after'})]"
                    '"/>\n')
            f.write('        </record>\n\n')

        for p in out:
            f.write(f'        <record id="partner_{p["id"]}" model="res.partner">\n')
            f.write(f'            <field name="name">{xml_escape(p["name"])}</field>\n')
            f.write(f'            <field name="company_type">{"company" if p["is_company"] else "person"}</field>\n')
            f.write(f'            <field name="street">{xml_escape(p["street"])}</field>\n')
            f.write(f'            <field name="zip">{xml_escape(p["zip"])}</field>\n')
            f.write(f'            <field name="city">{xml_escape(p["city"])}</field>\n')
            f.write(f'            <field name="country_id" '
                    f'ref="base.{p["country"].lower()}"/>\n')
            if p['is_company']:
                f.write(f'            <field name="vat">{p["vat"]}</field>\n')
                f.write(f'            <field name="company_registry">{p["orgnr"]}</field>\n')
            f.write(f'            <field name="ref">DEMO-{p["id"]}</field>\n')
            if p['customer']:
                f.write('            <field name="customer_rank">1</field>\n')
            if p['supplier']:
                f.write('            <field name="supplier_rank">1</field>\n')
            if p['term_days'] is not None:
                # Only the terms the invoices actually use (task 3.1). The
                # term is a days_after line; the invoice data has no
                # end-of-month variant to support.
                f.write('            <field name="property_supplier_payment_term_id" '
                        f'ref="payment_term_{p["term_days"]}"/>\n')
            f.write('        </record>\n\n')
        f.write('    </data>\n</odoo>\n')

    print(f"wrote {OUT}", file=sys.stderr)
    print(f"customers: {sum(1 for p in out if p['customer'])}", file=sys.stderr)
    print(f"suppliers: {sum(1 for p in out if p['supplier'])}", file=sys.stderr)
    print(f"companies: {sum(1 for p in out if p['is_company'])}", file=sys.stderr)


if __name__ == '__main__':
    main()
