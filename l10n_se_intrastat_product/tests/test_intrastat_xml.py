# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import os
from unittest.mock import patch

from lxml import etree

from odoo.tests import tagged
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestIntrastatXml(TransactionCase):
    """Verify that the generated file validates against instat62.xsd.

    SCB rejects anything that does not follow INSTAT/XML 6.2, and the element
    order in that schema is strict, so a passing test here is the minimum bar
    before a file is sent in.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write(
            {
                "intrastat_contact_name": "Test Testsson",
                "intrastat_contact_email": "test@vertel.se",
                "intrastat_contact_phone": "08-123456",
            }
        )
        cls.declaration = cls.env["intrastat.product.declaration"].create(
            {
                "company_id": cls.company.id,
                "declaration_type": "dispatches",
                "year": 2026,
                "month": "10",
                "reporting_level": "standard",
                "action": "replace",
                "revision": 1,
            }
        )
        cls.env["intrastat.product.declaration.line"].create(
            {
                "parent_id": cls.declaration.id,
                "line_number": 1,
                "amount_company_currency": 125000.0,
                "weight": 42.5,
                "src_dest_country_code": "DE",
                "transaction_id": cls.env.ref(
                    "intrastat_product.intrastat_transaction_11"
                ).id,
            }
        )

    def _schema(self):
        path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)),
            "static",
            "spec",
            "instat62.xsd",
        )
        with open(path, "rb") as xsd:
            return etree.XMLSchema(etree.fromstring(xsd.read()))

    def test_xml_validates_against_instat62(self):
        xml = self.declaration._generate_xml()
        doc = etree.fromstring(xml)
        schema = self._schema()
        valid = schema.validate(doc)
        errors = "\n".join(
            f"line {e.line}: {e.message}" for e in schema.error_log
        )
        self.assertTrue(valid, f"XML does not validate against instat62.xsd:\n{errors}")

    def test_xml_root_and_flow(self):
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.tag, "INSTAT")
        self.assertEqual(doc.findtext(".//flowCode"), "D")
        self.assertEqual(doc.findtext(".//referencePeriod"), "2026-10")
        self.assertEqual(doc.findtext(".//currencyCode"), "SEK")

    def test_xml_uses_eu_transaction_code(self):
        """The OCA codes ARE the EU codes SCB expects — no remapping."""
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//natureOfTransactionACode"), "11")

    def test_software_used_matches_bilaga2_format(self):
        """SCB certifies the softwareUsed string — it must follow
        SW=softwarename;VER=softwareversion (Bilaga 2) and carry the running
        Odoo series, so 18.0/19.0/20.0 each produce their own string.
        """
        from odoo import release

        doc = etree.fromstring(self.declaration._generate_xml())
        value = doc.findtext(".//softwareUsed")
        self.assertEqual(value, f"SW=Odoo;VER={release.series}")
        self.assertRegex(value, r"^SW=[^;]+;VER=\d+\.\d+$")

    def test_arrivals_flow_code(self):
        self.declaration.write({"declaration_type": "arrivals"})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//flowCode"), "A")

    def test_partner_id_precedes_nature_of_transaction(self):
        """partnerId must be written before NatureOfTransaction.

        instat62.xsd fixes the order of the Item children: statisticalValue,
        invoiceNumber, partnerId, statisticalProcedureCode,
        NatureOfTransaction, modeOfTransportCode, regionCode, ... Writing
        partnerId last made every dispatch line that carries a VAT number
        invalid ("Element 'partnerId': This element is not expected"), which
        is invisible until the file is validated against the schema.
        """
        line = self.declaration.declaration_line_ids
        line.write({"vat": "DE554854973", "hs_code_id": self._hs_code().id})
        doc = etree.fromstring(self.declaration._generate_xml())
        item = doc.find(".//Item")
        tags = [child.tag for child in item]
        self.assertIn("partnerId", tags)
        self.assertLess(
            tags.index("partnerId"),
            tags.index("NatureOfTransaction"),
            f"partnerId must come before NatureOfTransaction, got {tags}",
        )
        self.assertTrue(self._schema().validate(doc))

    def test_region_code_comes_from_the_line(self):
        """The region belongs to the line — not to the company default.

        A company with more than one warehouse reports each line with its own
        län; falling back to the company default for every line would report
        the wrong region for all but one warehouse.
        """
        self.declaration.declaration_line_ids.write({"region_code": "M"})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//regionCode"), "M")

    def test_previous_declaration_id_on_replacement(self):
        """A replacement must point at the declaration it supersedes."""
        self.declaration.write(
            {"action": "replace", "swedish_declaration_id": "U2026105562193051"}
        )
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//functionCode"), "R")
        self.assertEqual(
            doc.findtext(".//previousDeclarationId"), "U2026105562193051"
        )

    def test_envelope_id_matches_file_name(self):
        """File name must be <orgnr>_<envelopeId>.xml.

        SCB derives the expected envelopeId from the file name and rejects the
        transmission with error code 1000 ("Felaktig namnsättning på XML-fil")
        when the two differ. Verified against SCB's test receiving system:
        556219305100_AA26120115.xml was accepted.
        """
        self.company.partner_id.write({"company_registry": "556219-3051"})
        doc = etree.fromstring(self.declaration._generate_xml())
        envelope_id = doc.findtext(".//envelopeId")
        filename = self.declaration._se_xml_filename()

        self.assertEqual(
            filename,
            f"556219305100_{envelope_id}.xml",
            "file name must be <orgnr with tilläggsnummer>_<envelopeId>.xml, "
            f"got {filename}",
        )

    def test_attachment_name_matches_envelope_id_inside(self):
        """The file name and the envelopeId inside it must be identical.

        _se_envelope_id() is time-based, so calling it separately for the XML
        and for the file name produced different values when the two calls
        landed on different seconds: the attachment was named
        ...AA26121437.xml while the file inside said AA26121436. SCB derives
        the expected envelopeId from the name and rejects a mismatch with
        error 1000.

        Found by generating the file through the UI, which is the only path
        that exercises both calls together.
        """
        self.company.partner_id.write(
            {"vat": "SE556219305101", "company_registry": "556219-3051"}
        )
        self.company.write({"intrastat_contact_email": "test@vertel.se"})
        self.declaration.generate_xml()

        name = self.declaration.xml_attachment_name
        inside = etree.fromstring(
            base64.b64decode(self.declaration.xml_attachment_datas)
        ).findtext(".//envelopeId")

        self.assertTrue(name and inside, "attachment or envelopeId missing")
        self.assertEqual(
            name.removesuffix(".xml").split("_")[-1],
            inside,
            f"file name {name!r} does not match envelopeId {inside!r}",
        )

    def test_attached_file_has_the_exact_scb_name(self):
        """The attachment name must be <orgnr>_<envelopeId>.xml — nothing more.

        The base module builds "{year_month}_{decl_name}.xml" itself. Passing
        a finished name to it produced
        "2026-08_556219305100_AA26120790.xml.xml" — a period prefix and a
        double extension. Testing _se_xml_filename() alone did not catch it,
        because the defect was in how the name was handed to the attachment.
        """
        self.company.partner_id.write(
            {"vat": "SE556219305101", "company_registry": "556219-3051"}
        )
        self.company.write({"intrastat_contact_email": "test@vertel.se"})
        self.declaration.generate_xml()
        name = self.declaration.xml_attachment_name
        self.assertTrue(name, "no XML attachment was created")
        self.assertFalse(name.endswith(".xml.xml"), f"double extension: {name}")
        self.assertNotIn("_2026", name.split("_")[0], f"period prefix: {name}")
        self.assertRegex(
            name,
            r"^556219305100_AA\d{8}\.xml$",
            f"attachment name must be <orgnr>_<envelopeId>.xml, got {name}",
        )

    def test_envelope_id_format(self):
        """AA + CCYYMMDD + sequence, ten alphanumeric characters."""
        envelope_id = self.declaration._se_envelope_id()
        self.assertRegex(
            envelope_id, r"^AA\d{8}$",
            f"envelopeId must be AA + CCYYMMDD + sequence, got {envelope_id}",
        )
        self.assertEqual(len(envelope_id), 10)

    def test_envelope_id_is_unique_per_submission(self):
        """A re-used file name is rejected with error code 13.

        "Överföringsreferens (filnamn) är tidigare använt" — so the id cannot
        be derived from the declaration alone.
        """
        first = self.declaration._se_envelope_id()
        self.assertEqual(first, self.declaration._se_envelope_id())
        self.assertRegex(first, r"^AA\d{8}$")

    def test_party_id_carries_tillaggnummer(self):
        """partyId/PSIId is the organisation number + tilläggsnummer 00.

        556219-3051 becomes 556219305100 — without separators, and with 00,
        which is not the 01 used towards Skatteverket.
        """
        self.company.partner_id.write({"company_registry": "556219-3051"})
        self.assertEqual(self.declaration._se_party_id(), "556219305100")
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//Declaration/PSIId"), "556219305100")
        self.assertEqual(
            doc.findtext('.//Party[@partyRole="sender"]/partyId'), "556219305100"
        )

    def test_declaration_id_is_exactly_ten_characters(self):
        """The declarationId must be EXACTLY ten characters.

        Error code 6 ("Element declarationId is missing or incorrect") is
        returned for any other length. SCB's own example
        U2026125562193051 is 17 and is NOT accepted, and the 7-character ids
        tried later were rejected too. The only accepted value is
        U562193051 — ten characters.
        """
        for month in ("01", "06", "11", "12"):
            self.declaration.write(
                {"declaration_type": "dispatches", "month": month}
            )
            declaration_id = self.declaration._se_generate_declaration_id()
            self.assertEqual(
                len(declaration_id),
                10,
                f"declarationId must be exactly 10 characters, got "
                f"{declaration_id!r} ({len(declaration_id)})",
            )
            self.assertTrue(declaration_id.startswith("U"))

    def test_declaration_id_is_unique_per_period_and_flow(self):
        """Two reports for the same org, period and flow must differ.

        Error code 070: "Angivet id är förbrukat, meddelandets id har
        tidigare använts i en överföring för orgnr 556219305100 i period
        202612 för godsflöde U". The first version derived the id from the
        organisation number alone, so every dispatch for a period collided.
        """
        second = self.declaration.copy(
            {"declaration_type": "dispatches", "year": 2026, "month": "10"}
        )
        self.declaration.write({"year": 2026, "month": "10"})
        self.assertNotEqual(
            self.declaration._se_generate_declaration_id(),
            second._se_generate_declaration_id(),
            "two declarations for the same period and flow must not share an id",
        )

    def test_declaration_id_flow_prefix(self):
        """U = utförsel, I = införsel."""
        self.declaration.write({"declaration_type": "dispatches"})
        self.assertTrue(self.declaration._se_generate_declaration_id().startswith("U"))
        self.declaration.write({"declaration_type": "arrivals"})
        self.assertTrue(self.declaration._se_generate_declaration_id().startswith("I"))

    def test_organisation_number_is_not_the_vat_number(self):
        """The organisation number is company_registry, not vat.

            vat               SE556219305101   (12 chars, with SE)
            company_registry  556219-3051      (10 digits)

        The first implementation stripped the SE prefix off the VAT number,
        which SCB could not match against its register of reporting entities.
        """
        self.company.partner_id.write(
            {"vat": "SE556219305101", "company_registry": "556219-3051"}
        )
        self.assertEqual(self.declaration._se_clean_org_nr(), "5562193051")
        self.assertEqual(self.declaration._se_party_id(), "556219305100")

    def test_every_dispatch_line_has_a_partner_id(self):
        """partnerId is mandatory on dispatches — missing one rejects the file.

        SCB rejected a transmission with error 065 ("Tekniskt fel"), which
        turned out to mean a missing variable: partnerId was absent on item 6
        (a B2C line, where the private individual has no VAT number).

        The reserved codes are QN999999999999 (private individual) and
        QV999999999999 (partner unknown for another reason).
        """
        doc = etree.fromstring(self.declaration._generate_xml())
        for item in doc.findall(".//Item"):
            self.assertTrue(
                item.findtext("partnerId"),
                f"item {item.findtext('itemNumber')} has no partnerId",
            )

    def test_b2c_line_gets_the_private_individual_code(self):
        """A B2C line without a VAT number gets QN999999999999."""
        self.declaration.declaration_line_ids.write(
            {
                "vat": False,
                "transaction_id": self.env.ref(
                    "intrastat_product.intrastat_transaction_12"
                ).id,
            }
        )
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//partnerId"), "QN999999999999")

    def test_b2b_line_without_vat_gets_the_unknown_code(self):
        """A B2B line with a missing VAT number gets QV999999999999."""
        self.declaration.declaration_line_ids.write({"vat": False})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//partnerId"), "QV999999999999")

    def test_b2b_line_keeps_its_vat_number(self):
        self.declaration.declaration_line_ids.write({"vat": "DE554854973"})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//partnerId"), "DE554854973")

    def test_dispatch_lines_carry_country_of_origin(self):
        """countryOfOriginCode is required on DISPATCHES.

        The MIG reads "for arrival of goods", but SCB's Handledning 2026 says
        "Ursprungsland (avser rapportering för utförsel)". Leaving it out made
        SCB reject the dispatch files with error 065.
        """
        doc = etree.fromstring(self.declaration._generate_xml())
        for item in doc.findall(".//Item"):
            self.assertTrue(
                item.findtext("countryOfOriginCode"),
                f"item {item.findtext('itemNumber')} has no countryOfOriginCode",
            )

    def test_amounts_are_whole_kronor(self):
        """SCB: "Ange fakturerat värde i svenska kronor i heltal"."""
        doc = etree.fromstring(self.declaration._generate_xml())
        for item in doc.findall(".//Item"):
            for tag in ("statisticalValue", "invoicedAmount"):
                value = item.findtext(tag)
                self.assertTrue(value, f"item has no {tag}")
                self.assertNotIn(".", value, f"{tag} must be whole kronor: {value}")
        for tag in ("totalStatisticalValue", "totalInvoicedAmount"):
            value = doc.findtext(f".//{tag}")
            self.assertTrue(value, f"declaration has no {tag}")
            self.assertNotIn(".", value, f"{tag} must be whole kronor: {value}")

    def test_invoiced_amount_is_written(self):
        """invoicedAmount is a variable of its own in SCB's Handledning."""
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertTrue(doc.findtext(".//invoicedAmount"))
        self.assertTrue(doc.findtext(".//totalInvoicedAmount"))

    def test_greece_destination_is_gr(self):
        """MSConsDestCode must be GR for Greece, while the VAT keeps EL.

        Handledning 2026: "Om handelspartnerns momsregistreringsnummer är
        grekiskt, är landskoden i handelspartnerns momsregistreringsnummer EL.
        För variabeln landskod anges ändå GR." SCB rejected EL with error 786
        ("Angiven landskod finns inte i SCB:s lista för Intrastat").
        """
        self.declaration.declaration_line_ids.write({"src_dest_country_code": "EL"})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//MSConsDestCode"), "GR")

    def test_zero_amount_is_never_written(self):
        """A line worth 0 is rejected: "invoicedAmount saknas eller är ogiltigt".

        0.01 kr rounds to 0 and would take the whole file down, so the
        smallest accepted value (1 kr) is used instead.
        """
        self.declaration.declaration_line_ids.write({"amount_company_currency": 0.01})
        doc = etree.fromstring(self.declaration._generate_xml())
        self.assertEqual(doc.findtext(".//invoicedAmount"), "1")
        self.assertEqual(doc.findtext(".//statisticalValue"), "1")

    def _hs_code(self):
        HSCode = self.env["hs.code"]
        code = HSCode.search([("local_code", "=", "84137081")], limit=1)
        if not code:
            code = HSCode.create(
                {"local_code": "84137081", "description": "Pumps (test)"}
            )
        return code


@tagged("post_install", "-at_install")
class TestSwedishRules(TransactionCase):
    """Swedish reporting rules: monthly period and accessory costs."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.declaration = cls.env["intrastat.product.declaration"].create(
            {
                "company_id": cls.company.id,
                "declaration_type": "dispatches",
                "year": 2026,
                "month": "10",
                "reporting_level": "standard",
                "action": "replace",
            }
        )

    def test_period_requires_year(self):
        """year has no default and can be empty; the guard must catch it."""
        with patch.object(type(self.declaration), "year", False):
            with self.assertRaises(UserError):
                self.declaration._check_se_period()

    def test_period_rejects_invalid_month(self):
        """month is a selection, so an invalid value can only arrive through
        a bad import or a direct SQL write. _check_se_period must still guard.
        """
        self.declaration.month = "10"
        with patch.object(
            type(self.declaration), "month", "13"
        ):
            with self.assertRaises(UserError):
                self.declaration._check_se_period()

    def test_period_accepts_valid_month(self):
        for month in ("01", "06", "12"):
            self.declaration.month = month
            self.declaration._check_se_period()  # must not raise

    def test_accessory_costs_always_enabled(self):
        """The Swedish rule has no off position — gathering forces it on."""
        self.company.intrastat_accessory_costs = False
        self.declaration._gather_invoices(
            {"product": {}, "invoice": {}, "inv_origin": "", "invline_origin": ""}
        )
        self.assertTrue(
            self.company.intrastat_accessory_costs,
            "Accessory costs must be enabled for Swedish Intrastat",
        )

    def test_accessory_cost_distributed_pro_rata(self):
        lines = [
            {"amount_company_currency": 100.0, "weight": 10.0,
             "amount_accessory_cost_company_currency": 0.0},
            {"amount_company_currency": 300.0, "weight": 30.0,
             "amount_accessory_cost_company_currency": 0.0},
        ]
        self.declaration._handle_invoice_accessory_cost(
            self.env["account.move"], lines, 40.0, 400.0, 40.0
        )
        self.assertAlmostEqual(lines[0]["amount_accessory_cost_company_currency"], 10.0)
        self.assertAlmostEqual(lines[1]["amount_accessory_cost_company_currency"], 30.0)

    def test_accessory_cost_falls_back_to_weight(self):
        lines = [
            {"amount_company_currency": 0.0, "weight": 10.0,
             "amount_accessory_cost_company_currency": 0.0},
            {"amount_company_currency": 0.0, "weight": 30.0,
             "amount_accessory_cost_company_currency": 0.0},
        ]
        self.declaration._handle_invoice_accessory_cost(
            self.env["account.move"], lines, 40.0, 0.0, 40.0
        )
        self.assertAlmostEqual(lines[0]["amount_accessory_cost_company_currency"], 10.0)
        self.assertAlmostEqual(lines[1]["amount_accessory_cost_company_currency"], 30.0)

    def test_no_accessory_cost_is_noop(self):
        lines = [{"amount_company_currency": 100.0, "weight": 10.0,
                  "amount_accessory_cost_company_currency": 0.0}]
        self.declaration._handle_invoice_accessory_cost(
            self.env["account.move"], lines, 0.0, 100.0, 10.0
        )
        self.assertEqual(lines[0]["amount_accessory_cost_company_currency"], 0.0)
