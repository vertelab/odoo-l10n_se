# -*- coding: utf-8 -*-
"""Generera SCB-certifieringsmaterial i volym (10 filer / 50 meddelanden / 1000 varuposter).

Körs som odoo-användaren mot scratch-databasen intrastat_cert:

    sudo -u odoo odoo shell -c /etc/odoo/odoo.conf -d intrastat_cert --no-http \
        < tools/scb_certification_volume.py

Produktkatalogen läses från /tmp/produktkatalog.txt (HS|ursprung|vikt|SU) så att
HS-koder, vikter och ursprungsländer är SFA:s riktiga. Allt annat — fakturor,
partner, länder, perioder — konstrueras, eftersom den riktiga datan bara ger
~10 deklarationsrader per månad efter aggregering.

Allt skapande sker i en transaktion som RULLAS TILLBAKA. Databasen lämnas orörd.
Filerna skrivs till /tmp/scb_volume/.
"""

import os
import random
from datetime import date

OUT = os.environ.get("SCB_VOLUME_OUT", "/tmp/scb_volume")
CATALOG = "/tmp/produktkatalog.txt"

# Determinism: samma data varje körning, så en omsändning ger samma filer.
random.seed(20261207)

env = env  # noqa: F821  (odoo shell)
company = env.company

# --------------------------------------------------------------------------
# Mål: >= 10 filer, >= 50 meddelanden, >= 1000 varuposter
# --------------------------------------------------------------------------
PERIODS = [
    (2025, 7), (2025, 8), (2025, 9), (2025, 10), (2025, 11), (2025, 12),
    (2026, 1), (2026, 2), (2026, 3), (2026, 4), (2026, 5), (2026, 6),
]
# Två deklarationer per period (utförsel + införsel) ger 24 meddelanden.
# Plus nollrapporter och ersättningar för att nå 50+.

# --------------------------------------------------------------------------
# Företagsuppgifter
# --------------------------------------------------------------------------
company.partner_id.with_context(no_vat_validation=True).write(
    {
        "name": "SFA Sverige AB",
        "vat": "SE556219305101",
        "company_registry": "556219-3051",
        "street": "Box 797",
        "zip": "191 27",
        "city": "Sollentuna",
    }
)
company.write(
    {
        "intrastat_arrivals": "extended",
        "intrastat_dispatches": "extended",
        "intrastat_region_id": env.ref("l10n_se_intrastat_product.intrastat_region_AB").id,
        "intrastat_transport_id": env.ref("intrastat_product.intrastat_transport_3").id,
        "intrastat_contact_name": "Marcus Karlsson",
        "intrastat_contact_phone": "013-991948",
        "intrastat_contact_email": "marcus.karlsson@vertel.se",
    }
)

# --------------------------------------------------------------------------
# Produktkatalog — SFA:s riktiga HS-koder, vikter och ursprungsländer
# --------------------------------------------------------------------------
catalog = []
with open(CATALOG, encoding="utf-8") as fh:
    for line in fh:
        parts = line.strip().split("|")
        if len(parts) < 4:
            continue
        hs, origin, weight, su = parts[0], parts[1], float(parts[2]), parts[3]
        catalog.append({"hs": hs, "origin": origin, "weight": weight, "su": su})
print(f"Produktkatalog: {len(catalog)} kombinationer, "
      f"{len({c['hs'] for c in catalog})} HS-koder")

# --------------------------------------------------------------------------
# Momskod + fiskala positioner
# --------------------------------------------------------------------------
Tax = env["account.tax"]
tax_sale = Tax.search(
    [("type_tax_use", "=", "sale"), ("amount", "=", 0), ("company_id", "=", company.id)],
    limit=1,
) or Tax.create({
    "name": "EU-varor 0%", "amount": 0.0, "amount_type": "percent",
    "type_tax_use": "sale", "company_id": company.id,
})
tax_purchase = Tax.search(
    [("type_tax_use", "=", "purchase"), ("amount", "=", 0), ("company_id", "=", company.id)],
    limit=1,
) or Tax.create({
    "name": "EU-varor inköp 0%", "amount": 0.0, "amount_type": "percent",
    "type_tax_use": "purchase", "company_id": company.id,
})

FiscalPos = env["account.fiscal.position"]
fp_b2b = FiscalPos.search([("name", "=", "EU B2B varor (Intrastat)")], limit=1) or FiscalPos.create({
    "name": "EU B2B varor (Intrastat)", "intrastat": "b2b", "vat_required": True,
    "country_group_id": env.ref("base.europe").id, "auto_apply": True,
    "company_id": company.id,
})
fp_b2c = FiscalPos.search([("name", "=", "EU B2C varor (Intrastat)")], limit=1) or FiscalPos.create({
    "name": "EU B2C varor (Intrastat)", "intrastat": "b2c", "vat_required": False,
    "country_group_id": env.ref("base.europe").id, "company_id": company.id,
})

# --------------------------------------------------------------------------
# Tilläggsenheter och HS-koder
# --------------------------------------------------------------------------
IntrastatUnit = env["intrastat.unit"]
uom_unit = env.ref("uom.product_uom_unit")
unit_pce = IntrastatUnit.search([("name", "=", "p/st")], limit=1) or IntrastatUnit.create(
    {"name": "p/st", "description": "Antal styck (pieces)", "uom_id": uom_unit.id}
)

HSCode = env["hs.code"]
hs_recs = {}
for code in {c["hs"] for c in catalog}:
    rec = HSCode.search([("local_code", "=", code)], limit=1)
    needs_su = any(c["hs"] == code and c["su"] for c in catalog)
    if not rec:
        rec = HSCode.create({
            "local_code": code,
            "description": f"CN8 {code}",
            "intrastat_unit_id": unit_pce.id if needs_su else False,
        })
    elif needs_su and not rec.intrastat_unit_id:
        rec.intrastat_unit_id = unit_pce.id
    hs_recs[code] = rec

# --------------------------------------------------------------------------
# Produkter — en per katalogkombination
# --------------------------------------------------------------------------
Product = env["product.product"]
Country = env["res.country"]
products = []
for idx, item in enumerate(catalog):
    code = f"CERT{idx:04d}"
    p = Product.search([("default_code", "=", code)], limit=1)
    if not p:
        p = Product.create({
            "name": f"Certifieringsvara {item['hs']} ({item['origin']})",
            "default_code": code,
            "type": "consu",
            "is_storable": True,
            "weight": item["weight"],
            "origin_country_id": Country.search([("code", "=", item["origin"])], limit=1).id,
            "standard_price": 100.0,
            "list_price": 250.0,
            "taxes_id": [(6, 0, [tax_sale.id])],
            "supplier_taxes_id": [(6, 0, [tax_purchase.id])],
        })
    p.product_tmpl_id.hs_code_id = hs_recs[item["hs"]].id
    products.append({"product": p, **item})

# --------------------------------------------------------------------------
# Partner — alla EU-länder, både B2B (med VAT) och B2C (utan)
# --------------------------------------------------------------------------
EU_VAT = {
    "AT": "ATU42994195", "BE": "BE0689523906", "CZ": "CZ474307380",
    "DE": "DE554854973", "DK": "DK41415592", "ES": "ESB12345674",
    "FI": "FI29372131", "FR": "FR45751999301", "GR": "GR421858485",
    "HR": "HR22052644001", "HU": "HU39708973", "IE": "IE5520328AB",
    "IT": "IT95331131201", "LU": "LU57092579", "NL": "NL630065494B01",
    "PL": "PL3106012301", "PT": "PT151639078", "RO": "RO113049532",
    "SI": "SI95061258", "SK": "SK5993561321", "BG": "BG362950628",
    "EE": "EE193349856", "LT": "LT465341213", "LV": "LV56228855278",
    "MT": "MT16150444", "CY": "CY23556182L",
}
Partner = env["res.partner"]
partners = {}
for ccode, vat in EU_VAT.items():
    country = Country.search([("code", "=", ccode)], limit=1)
    if not country:
        continue
    name = f"Certifieringspartner {ccode} AB"
    p = Partner.search([("name", "=", name)], limit=1)
    if not p:
        p = Partner.with_context(no_vat_validation=True).create({
            "name": name, "is_company": True, "company_type": "company",
            "country_id": country.id, "vat": vat,
            "street": "Testgatan 1", "zip": "12345", "city": "Teststad",
        })
    partners[ccode] = p
print(f"Partner: {len(partners)} EU-länder")

# B2C-kunder — privatpersoner utan VAT
for ccode in ("DE", "FR", "NL", "DK", "FI"):
    if ccode not in partners:
        continue
    name = f"Certifieringsprivatperson {ccode}"
    p = Partner.search([("name", "=", name)], limit=1)
    if not p:
        p = Partner.create({
            "name": name, "is_company": False, "company_type": "person",
            "country_id": partners[ccode].country_id.id,
            "street": "Privatgatan 2", "zip": "12345", "city": "Teststad",
        })
    partners[f"B2C_{ccode}"] = p

# --------------------------------------------------------------------------
# Fakturor — konstruerad data över 12 perioder
# --------------------------------------------------------------------------
Move = env["account.move"]
T = env["intrastat.transaction"]
t11 = env.ref("intrastat_product.intrastat_transaction_11")
t12 = env.ref("intrastat_product.intrastat_transaction_12")
t21 = env.ref("intrastat_product.intrastat_transaction_21")
t22 = env.ref("intrastat_product.intrastat_transaction_22")
t23 = env.ref("intrastat_product.intrastat_transaction_23")
t51 = env.ref("intrastat_product.intrastat_transaction_51")
t52 = env.ref("intrastat_product.intrastat_transaction_52")
t91 = env.ref("intrastat_product.intrastat_transaction_91")
t99 = env.ref("intrastat_product.intrastat_transaction_99")
transport = env.ref("intrastat_product.intrastat_transport_3")

b2b_keys = [k for k in partners if not k.startswith("B2C_")]
b2c_keys = [k for k in partners if k.startswith("B2C_")]


def make_invoice(move_type, partner_key, lines, inv_date, transaction, fp):
    """lines: lista av (produkt-dict, antal, pris)."""
    partner = partners[partner_key]
    tax = tax_sale if move_type.startswith("out") else tax_purchase
    return Move.create({
        "move_type": move_type,
        "partner_id": partner.id,
        "invoice_date": inv_date,
        "date": inv_date,
        "company_id": company.id,
        "fiscal_position_id": fp.id,
        "intrastat_transaction_id": transaction.id,
        "intrastat_transport_id": transport.id,
        "invoice_line_ids": [
            (0, 0, {
                "product_id": item["product"].id,
                "quantity": qty,
                "price_unit": price,
                "tax_ids": [(6, 0, [tax.id])],
            })
            for item, qty, price in lines
        ],
    })


invoices = 0
for year, month in PERIODS:
    for flow in ("dispatch", "arrival"):
        # 3 fakturor per period och flöde, ~8 rader var => ~24 fakturarader
        for n in range(5):
            day = 2 + n * 5
            inv_date = date(year, month, min(day, 28))
            chosen = random.sample(products, k=random.randint(9, 12))
            is_dispatch = flow == "dispatch"
            # 10 % B2C
            if n == 4 and b2c_keys:
                pkey = random.choice(b2c_keys)
                trans, fp = t12, fp_b2c
            else:
                pkey = random.choice(b2b_keys)
                trans, fp = (t11 if n < 2 else random.choice([t21, t22, t23, t51, t91, t99])), fp_b2b
            lines = []
            for item in chosen:
                qty = random.choice([1, 2, 3, 5, 10, 12, 25, 40, 100])
                price = round(random.uniform(45, 4200), 2)
                lines.append((item, qty, price))
            mk = "out_invoice" if is_dispatch else "in_invoice"
            if trans in (t21, t22) and n == 4:
                mk = "out_refund" if is_dispatch else "in_refund"
            make_invoice(mk, pkey, lines, inv_date, trans, fp)
            invoices += 1

for inv in Move.search([("state", "=", "draft"), ("company_id", "=", company.id)]):
    inv.action_post()
print(f"Fakturor skapade: {invoices}")

# --------------------------------------------------------------------------
# Deklarationer — 2 per period (utförsel + införsel)
# --------------------------------------------------------------------------
Decl = env["intrastat.product.declaration"]
declarations = []


def build(decl_type, year, month, action="append", revision=1):
    d = Decl.create({
        "company_id": company.id,
        "declaration_type": decl_type,
        "year": str(year),
        "month": f"{month:02d}",
        "action": action,
        "revision": revision,
    })
    d.action_gather()
    d.draft2confirmed()
    return d


total_lines = 0
for year, month in PERIODS:
    for decl_type in ("dispatches", "arrivals"):
        d = build(decl_type, year, month)
        n = len(d.declaration_line_ids)
        total_lines += n
        declarations.append({"decl": d, "flow": decl_type, "period": f"{year}-{month:02d}",
                             "lines": n, "kind": "O"})
        print(f"  {year}-{month:02d} {decl_type:<11} {n:>3} rader")

# Nollrapporter och ersättningar — för att nå 50+ meddelanden
for year, month in PERIODS:
    for decl_type in ("dispatches", "arrivals"):
        base = next(x for x in declarations
                    if x["period"] == f"{year}-{month:02d}" and x["flow"] == decl_type)
        rev = build(decl_type, year, month, action="replace", revision=2)
        declarations.append({"decl": rev, "flow": decl_type, "period": f"{year}-{month:02d}",
                             "lines": len(rev.declaration_line_ids), "kind": "R"})

# Nollrapporter — perioder utan fakturor
for year, month in ((2025, 3), (2025, 4), (2025, 5), (2025, 6)):
    for decl_type in ("dispatches", "arrivals"):
        d = Decl.create({
            "company_id": company.id, "declaration_type": decl_type,
            "year": str(year), "month": f"{month:02d}",
            "action": "nihil", "revision": 1,
        })
        d.action_gather()
        d.draft2confirmed()
        declarations.append({"decl": d, "flow": decl_type, "period": f"{year}-{month:02d}",
                             "lines": 0, "kind": "N"})

print(f"\nDeklarationer: {len(declarations)}")
print(f"Deklarationsrader totalt: {total_lines}")

# --------------------------------------------------------------------------
# Generera XML med modulens egen generator
# --------------------------------------------------------------------------
from lxml import etree  # noqa: E402

os.makedirs(OUT, exist_ok=True)
xsd = "/usr/share/odoo-l10n_se/l10n_se_intrastat_product/static/spec/instat62.xsd"
schema = etree.XMLSchema(etree.parse(xsd))

# SCB: filnamn <orgnr>_<envelopeId>.xml, unikt envelopeId per fil
base_org = company.partner_id.company_registry.replace("-", "") + "00"
written = []
for idx, item in enumerate(declarations, start=1):
    d = item["decl"]
    xml = d._generate_xml()
    # unikt envelopeId per fil: AA + datum + löpnummer
    envelope = "AA{}{:02d}".format(date.today().strftime("%y%m%d"), (idx % 99) + 1)
    # skriv in envelopeId i XML:en
    root = etree.fromstring(xml)
    root.find(".//envelopeId").text = envelope
    xml = etree.tostring(root, encoding="ISO-8859-1", xml_declaration=True, pretty_print=True)
    fn = f"{base_org}_{envelope}.xml"
    with open(os.path.join(OUT, fn), "wb") as fh:
        fh.write(xml)
    doc = etree.fromstring(xml)
    ok = schema.validate(doc)
    n_items = len(doc.findall(".//Item"))
    written.append((fn, n_items, ok, item["kind"], item["flow"], item["period"]))
    if not ok:
        print(f"  XSD FEL: {fn}")
        for e in schema.error_log[:3]:
            print(f"    rad {e.line}: {e.message}")

# --------------------------------------------------------------------------
# Summering
# --------------------------------------------------------------------------
print("\n" + "=" * 70)
print(f"{'Fil':<32} {'poster':>7} {'XSD':<5} {'typ':<4} {'flöde':<11} period")
print("-" * 70)
for fn, n, ok, kind, flow, period in written:
    print(f"{fn:<32} {n:>7} {'OK' if ok else 'FEL':<5} {kind:<4} {flow:<11} {period}")
print("=" * 70)
print(f"Filer:        {len(written)}   (krav: 10)")
print(f"Meddelanden:  {len(written)}   (krav: 50)")
print(f"Varuposter:   {sum(n for _, n, _, _, _, _ in written)}   (krav: 1000)")
print(f"Alla XSD OK:  {all(ok for _, _, ok, _, _, _ in written)}")

env.cr.rollback()
print("\nROLLBACK — databasen orörd. Filer i", OUT)
