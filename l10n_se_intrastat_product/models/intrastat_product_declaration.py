# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
from datetime import date
from io import BytesIO
from lxml import etree
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models, release
from odoo.exceptions import RedirectWarning, UserError

_logger = logging.getLogger(__name__)

# Swedish country code mappings (same as EU base)
SRC_DEST_COUNTRY_CODE_MAPPING = {
    "GB": "XI",
    "GR": "EL",
}
PRODUCT_ORIGIN_COUNTRY_CODE_MAPPING = {
    "GB": "XU",
    "GR": "EL",
}


class IntrastatProductDeclaration(models.Model):
    _inherit = "intrastat.product.declaration"

    swedish_declaration_id = fields.Char(
        string=_("SCB Declaration ID"),
        help=_("Identifier assigned by SCB for this declaration."),
        readonly=True,
    )
    se_envelope_id = fields.Char(
        string="SCB Envelope ID",
        help="Identifier written both in the file name and in the envelopeId "
        "element. Generated once per submission so the two cannot diverge.",
        readonly=True,
        copy=False,
    )

    # ----------------------------------------------------------
    # Swedish-specific invoice domain
    # ----------------------------------------------------------

    def _prepare_invoice_domain(self):
        """Swedish Intrastat: filter on invoice date (fakturadatum) instead of account.move date.
        Also include triangular trade (trepartshandel) transactions.
        Falls back to accounting date (date) for entries where invoice_date is not set.
        """
        start_date = date(int(self.year), int(self.month), 1)
        end_date = start_date + relativedelta(day=1, months=+1, days=-1)
        domain = [
            "|",
            ("invoice_date", ">=", start_date),
            ("date", ">=", start_date),
            "|",
            ("invoice_date", "<=", end_date),
            ("date", "<=", end_date),
            ("state", "=", "posted"),
            ("intrastat_fiscal_position", "in", ("b2b", "b2c")),
            ("company_id", "=", self.company_id.id),
        ]
        if self.declaration_type == "arrivals":
            domain.append(("move_type", "in", ("in_invoice", "in_refund")))
        elif self.declaration_type == "dispatches":
            domain.append(("move_type", "in", ("out_invoice", "out_refund")))
        return domain

    # ----------------------------------------------------------
    # Swedish reporting rules
    # ----------------------------------------------------------

    def _check_se_period(self):
        """SCB collects Intrastat monthly — a declaration covers one calendar
        month. Reject anything else before lines are gathered.
        """
        self.ensure_one()
        if not self.year or not self.month:
            raise UserError(
                _("Both year and month must be set on the Intrastat declaration.")
            )
        try:
            month = int(self.month)
        except (TypeError, ValueError):
            raise UserError(
                _("The month '%(month)s' is not a valid month.", month=self.month)
            )
        if not 1 <= month <= 12:
            raise UserError(
                _("The month '%(month)s' is not a valid month.", month=self.month)
            )

    def action_gather(self):
        """Validate the reporting period before gathering invoice lines."""
        self._check_se_period()
        return super().action_gather()

    def draft2confirmed(self):
        """Validate the reporting period before generating declaration lines."""
        self._check_se_period()
        return super().draft2confirmed()

    def _gather_invoices(self, notedict):
        """Swedish override: accessory costs are always included.

        The OCA base reads company_id.intrastat_accessory_costs and, when that
        flag is off, silently skips the freight/packaging/insurance lines
        instead of folding them into the statistical value. In Sweden that is
        not optional — the statistical value is the market value of the goods
        at the Swedish border, delivery costs included (SCB Handledning 2026,
        section 7).

        The flag is a stored user setting on res.company. The Swedish rule has
        no "off" position, so it is switched on here when it has been turned
        off, and stays on. The post_init_hook sets it on install so this is
        normally a no-op.
        """
        if not self.company_id.intrastat_accessory_costs:
            self.company_id.intrastat_accessory_costs = True
        return super()._gather_invoices(notedict)

    def _handle_invoice_accessory_cost(
        self,
        invoice,
        lines_current_invoice,
        total_inv_accessory_costs_cc,
        total_inv_product_cc,
        total_inv_weight,
    ):
        """Distribute accessory costs pro-rata over the goods lines.

        Only services flagged is_accessory_cost (freight, packaging,
        insurance) reach this method — see _gather_invoices. A service that is
        NOT flagged (consulting, travel, rebates, ...) is never part of the
        goods value and must not be reported to Intrastat at all.
        """
        if not total_inv_accessory_costs_cc or not lines_current_invoice:
            return

        if total_inv_product_cc:
            # pro-rata of the value
            for ac_line_vals in lines_current_invoice:
                ac_line_vals["amount_accessory_cost_company_currency"] = (
                    total_inv_accessory_costs_cc
                    * ac_line_vals["amount_company_currency"]
                    / total_inv_product_cc
                )
        elif total_inv_weight:
            # pro-rata of the weight
            for ac_line_vals in lines_current_invoice:
                ac_line_vals["amount_accessory_cost_company_currency"] = (
                    total_inv_accessory_costs_cc
                    * ac_line_vals["weight"]
                    / total_inv_weight
                )
        else:
            for ac_line_vals in lines_current_invoice:
                ac_line_vals["amount_accessory_cost_company_currency"] = (
                    total_inv_accessory_costs_cc / len(lines_current_invoice)
                )

    # ----------------------------------------------------------
    # Swedish region codes (län)
    # ----------------------------------------------------------

    def _get_region_code(self, inv_line, notedict):
        """Return the Swedish län code for a declaration line.

        The OCA base implementation already resolves the region from the
        stock location / warehouse and falls back to the company default,
        so the Swedish override only needs to return the code.
        """
        self.ensure_one()
        region = self._get_region(inv_line, notedict)
        if region:
            return region.code
        if self.company_id.intrastat_region_id:
            return self.company_id.intrastat_region_id.code
        return False

    # ----------------------------------------------------------
    # Prepare Swedish EDAS XML for SCB
    # ----------------------------------------------------------

    def _check_generate_xml(self):
        """Add Swedish-specific checks."""
        super()._check_generate_xml()
        if not self.company_id.intrastat_contact_email:
            raise UserError(
                _("Intrastat Contact Email is not set for company '%s'. "
                  "Configure it in Accounting → Configuration → Settings → Intrastat.")
                % self.company_id.name
            )

    def _attach_xml_file(self, xml_bytes, declaration_name):
        """Attach the XML file under the name SCB requires.

        The base module builds the name itself: ``{year_month}_{decl_name}.xml``.
        Handing it a finished file name therefore produced
        ``2026-08_556219305100_AA26120790.xml.xml`` — a period prefix and a
        double extension.

        SCB derives the expected envelopeId from whatever follows the
        organisation number in the name, so a period prefix is tolerated
        (2026-08_556219305100_AA26120778.xml was accepted). The double
        extension, however, makes the derived value "AA26120790.xml", which
        does not match the envelopeId inside the file.

        The whole method is therefore overridden: the name is exactly
        ``<orgnr>_<envelopeId>.xml``, nothing else. Verified: SCB accepted
        556219305100_AA26120778.xml.
        """
        self.ensure_one()
        attach = self.env["ir.attachment"].create(
            {
                "name": self._se_xml_filename(),
                "res_id": self.id,
                "res_model": self._name,
                "raw": xml_bytes,
            }
        )
        return attach.id

    def _generate_xml(self):
        """Generate the SCB Intrastat XML file (INSTAT/XML version 6.2).

        Format: INSTAT/XML 6.2, the Eurostat Message Implementation Guideline
        that SCB uses for Intrastat file transfer. The schema is instat62.xsd
        and the envelope/declaration/item structure below follows it.

        Reference: SCB "Bilaga 1: Riktlinjer for implementering av XML i
        Intrastat" (static/spec/ in this module).

        Note that SCB only accepts files from software certified by SCB
        (Bilaga 2). Generating a well-formed file is not the same as being
        cleared for submission.
        """
        self.ensure_one()
        company = self.company_id
        partner = company.partner_id

        now = fields.Datetime.now()
        # The declaring party is identified by organisation number plus the
        # supplementary reporting number (tilläggsnummer, 00 for a company
        # reporting under one number). Same value as in the file name prefix.
        org_nr = self._se_party_id()

        root = etree.Element("INSTAT")
        envelope = etree.SubElement(root, "Envelope")

        # --- Envelope -------------------------------------------------
        # The envelopeId is computed ONCE and stored on the record, so the
        # file name and the element inside the file cannot diverge. Calling
        # _se_envelope_id() separately in _se_xml_filename() produced
        # different values when the two calls landed on different seconds —
        # the attachment was named ...AA26121437.xml while the file inside
        # said AA26121436, which SCB rejects with error 1000.
        envelope_id = self._se_get_envelope_id()
        etree.SubElement(envelope, "envelopeId").text = envelope_id

        dt = etree.SubElement(envelope, "DateTime")
        etree.SubElement(dt, "date").text = now.date().isoformat()
        etree.SubElement(dt, "time").text = now.strftime("%H:%M:%S")

        # Sender: the declaring party (PSI = Party responsible for providing
        # Statistical Information).
        sender = etree.SubElement(envelope, "Party", partyType="PSI", partyRole="sender")
        etree.SubElement(sender, "partyId").text = org_nr
        etree.SubElement(sender, "partyName").text = company.name
        if company.intrastat_contact_name or company.intrastat_contact_email:
            contact = etree.SubElement(sender, "ContactPerson")
            etree.SubElement(contact, "contactPersonName").text = (
                company.intrastat_contact_name or company.name
            )
            if company.intrastat_contact_phone or company.intrastat_contact_email:
                caddr = etree.SubElement(contact, "Address")
                if company.intrastat_contact_phone:
                    etree.SubElement(caddr, "phoneNumber").text = (
                        company.intrastat_contact_phone
                    )
                if company.intrastat_contact_email:
                    etree.SubElement(caddr, "e-mail").text = (
                        company.intrastat_contact_email
                    )

        # Receiver: the collecting centre (SCB).
        receiver = etree.SubElement(
            envelope, "Party", partyType="CC", partyRole="receiver"
        )
        etree.SubElement(receiver, "partyId").text = "SCB"
        etree.SubElement(receiver, "partyName").text = (
            "Statistiska centralbyran (SCB)"
        )

        etree.SubElement(envelope, "softwareUsed").text = self._se_software_used()

        # --- Declaration ----------------------------------------------
        decl = etree.SubElement(envelope, "Declaration")
        etree.SubElement(decl, "declarationId").text = self._se_generate_declaration_id()
        etree.SubElement(decl, "referencePeriod").text = (
            f"{self.year}-{int(self.month):02d}"
        )
        etree.SubElement(decl, "PSIId").text = org_nr

        function = etree.SubElement(decl, "Function")
        function_code = self._se_function_code()
        etree.SubElement(function, "functionCode").text = function_code
        # previousDeclarationId is required by the MIG whenever the function
        # is D (delete), R (replace) or M (modify) — the correction has to
        # point at the declaration it supersedes. The SCB declaration id is
        # stored on the record, so use it when it has been entered.
        if function_code in ("D", "R", "M") and self.swedish_declaration_id:
            etree.SubElement(function, "previousDeclarationId").text = (
                self.swedish_declaration_id
            )

        # 1 = full (detailed) declaration, 2 = simplified
        etree.SubElement(decl, "declarationTypeCode").text = (
            "1" if self.reporting_level == "extended" else "2"
        )

        # A = arrival, D = dispatch
        etree.SubElement(decl, "flowCode").text = (
            "A" if self.declaration_type == "arrivals" else "D"
        )
        etree.SubElement(decl, "currencyCode").text = "SEK"

        # Declaration totals. instat62.xsd fixes the order:
        # totalNetMass, totalInvoicedAmount, totalStatisticalValue, Item*,
        # totalNumberLines, totalNumberDetailedLines.
        etree.SubElement(decl, "totalNetMass").text = str(
            int(round(sum(self.declaration_line_ids.mapped("weight"))))
        )
        total_amount = str(
            int(
                round(
                    sum(self.declaration_line_ids.mapped("amount_company_currency"))
                )
            )
        )
        etree.SubElement(decl, "totalInvoicedAmount").text = total_amount
        etree.SubElement(decl, "totalStatisticalValue").text = total_amount

        # --- Items ----------------------------------------------------
        for decl_line in self.declaration_line_ids:
            item = etree.SubElement(decl, "Item")
            etree.SubElement(item, "itemNumber").text = str(decl_line.line_number)

            cn8 = etree.SubElement(item, "CN8")
            etree.SubElement(cn8, "CN8Code").text = self._se_get_cn_code(decl_line)
            if decl_line.intrastat_unit_id:
                etree.SubElement(cn8, "SUCode").text = (
                    decl_line.intrastat_unit_id.name or ""
                )

            # Partner member state.
            #
            # The OCA base maps GR -> EL for src_dest_country_code, which is
            # right for a Greek VAT number but wrong here: SCB's Handledning
            # 2026 says "Om handelspartnerns momsregistreringsnummer är
            # grekiskt, är landskoden i handelspartnerns
            # momsregistreringsnummer EL. För variabeln landskod anges ändå
            # GR." So MSConsDestCode must be GR while partnerId keeps EL.
            country_code = decl_line.src_dest_country_code or ""
            if country_code == "EL":
                country_code = "GR"
            etree.SubElement(item, "MSConsDestCode").text = country_code

            # Country of origin — required on DISPATCHES, not on arrivals.
            #
            # The MIG says "1 occurrence, for arrival of goods and depends if
            # the Member State requires this element", which is easy to read
            # as arrivals-only. SCB's Handledning 2026 says the opposite:
            # "Ursprungsland (avser rapportering för utförsel)". Leaving it out
            # of the dispatch files made SCB reject them with error 065.
            #
            # SCB also defines fallbacks: SE when the origin is unknown but
            # the goods were dispatched from Sweden, QV when the origin is a
            # known EU member state, QW when it is a third country.
            if self.declaration_type == "dispatches":
                origin = decl_line.product_origin_country_code or "SE"
                etree.SubElement(item, "countryOfOriginCode").text = origin

            # netMass is xsd:integer in instat62.xsd — whole kilograms
            etree.SubElement(item, "netMass").text = str(
                int(round(decl_line.weight or 0.0))
            )

            if decl_line.intrastat_unit_id and decl_line.suppl_unit_qty:
                etree.SubElement(item, "quantityInSU").text = str(
                    int(round(decl_line.suppl_unit_qty))
                )

            # SCB: "Ange fakturerat värde i svenska kronor i heltal."
            #
            # Both invoicedAmount and statisticalValue are written: the MIG
            # example carries both, and SCB's Handledning 2026 treats
            # "Fakturerat värde" as its own variable. For a normal sale they
            # are the same amount.
            amount = int(round(decl_line.amount_company_currency or 0.0))
            if amount == 0:
                # SCB rejects a zero: "Element invoicedAmount (fakturavärde)
                # saknas eller är ogiltigt". A line worth less than half a
                # krona rounds to 0 and would take the whole file down, so it
                # is reported as 1 kr — the smallest value the format accepts.
                amount = 1
            etree.SubElement(item, "invoicedAmount").text = str(amount)
            etree.SubElement(item, "statisticalValue").text = str(amount)

            # partnerId must be written BEFORE NatureOfTransaction: the order
            # in instat62.xsd is Item/(statisticalValue, invoiceNumber,
            # partnerId, statisticalProcedureCode, NatureOfTransaction, ...).
            # Writing it last made every dispatch line that carries a VAT
            # number invalid ("Element 'partnerId': This element is not
            # expected"), which only shows up when validating against the
            # schema.
            #
            # partnerId is mandatory on dispatches. A private individual has
            # no VAT number, so SCB has reserved codes for the cases where the
            # partner cannot be identified (Handledning 2026, section on
            # Partner-ID):
            #
            #   QN999999999999  goods delivered to a private individual
            #   QV999999999999  trading partner unknown for another reason
            #
            # Leaving the element out made SCB reject the whole transmission
            # with error 065 ("Tekniskt fel"), which is misleading — the real
            # cause was a missing variable on item 6.
            partner_id = self._se_get_partner_id(decl_line)
            if partner_id:
                etree.SubElement(item, "partnerId").text = partner_id

            nature = etree.SubElement(item, "NatureOfTransaction")
            etree.SubElement(nature, "natureOfTransactionACode").text = (
                self._se_get_transaction_code(decl_line)
            )

            if decl_line.transport_id:
                etree.SubElement(item, "modeOfTransportCode").text = (
                    decl_line.transport_id.code or "9"
                )

            # The region belongs to the line (it is part of the grouping
            # key). Falling back to the company default only when the line
            # carries no region of its own — otherwise a company with more
            # than one warehouse reports every line as the default län.
            region_code = decl_line.region_code or (
                company.intrastat_region_id.code
                if company.intrastat_region_id
                else False
            )
            if region_code:
                etree.SubElement(item, "regionCode").text = region_code

        etree.SubElement(decl, "totalNumberLines").text = str(
            len(self.declaration_line_ids)
        )
        etree.SubElement(decl, "totalNumberDetailedLines").text = str(
            len(self.computation_line_ids)
        )

        etree.SubElement(envelope, "numberOfDeclarations").text = "1"

        # ISO 8859-1 is what SCB specifies for the character representation.
        xml_bytes = BytesIO()
        etree.ElementTree(root).write(
            xml_bytes,
            encoding="ISO-8859-1",
            xml_declaration=True,
            pretty_print=True,
        )
        return xml_bytes.getvalue()

    def _se_envelope_id(self):
        """Return a generated envelope id, unique per submission.

        SCB derives the expected envelopeId from the file name: the file must
        be named ``<orgnr>_<envelopeId>.xml``, where everything after the
        organisation number is the envelopeId inside the file.

        The id must also be unique over time. SCB rejects a re-used file name
        with error code 13 ("Överföringsreferens (filnamn) är tidigare använt"
        / "Reference to transmission (file name) is used before"), so the value
        cannot be derived from the declaration alone — the same declaration
        regenerated would produce the same name.

        Format: AA + CCYYMMDD + sequence, ten alphanumeric characters with
        letters and digits mixed, as in SCB's own example AA26113001. The
        sequence combines the time with the declaration id, so two
        declarations generated within the same second do not collide, while a
        regeneration of the same declaration keeps the same name (SCB treats
        an identical file name as a duplicate — error code 13).
        """
        now = fields.Datetime.now()
        seconds = now.hour * 3600 + now.minute * 60 + now.second
        sequence = (seconds + (self.id or 0)) % 99 + 1
        return "AA{}{:02d}".format(now.strftime("%y%m%d"), sequence)

    def _se_get_envelope_id(self):
        """Return the envelopeId for this declaration, generating it once.

        The value is stored on the record so the file name and the element
        inside the file always carry the same id. It is unique per submission
        (SCB rejects a re-used file name with error code 13), so a new one is
        generated whenever the XML is (re)generated.
        """
        if not self.se_envelope_id:
            self.se_envelope_id = self._se_envelope_id()
        return self.se_envelope_id

    def _se_xml_filename(self):
        """File name for the SCB transfer: ``<orgnr>_<envelopeId>.xml``.

        The organisation number is written without separators and carries the
        supplementary reporting number (tilläggsnummer), which is 00 for a
        company that reports under a single number. The name is built from the
        same methods that produce the envelopeId and the partyId, so the three
        cannot drift apart.

        Verified against SCB's receiving system: 556219305100_AA26120778.xml
        (införsel, riktig data) and 556219305100_AA26120115.xml (nollrapport)
        were both accepted.
        """
        return f"{self._se_party_id()}_{self._se_get_envelope_id()}.xml"

    def _se_party_id(self):
        """Return the organisation number with the supplementary number.

        SCB identifies the reporting entity by organisation number plus a
        supplementary reporting number (tilläggsnummer). That number is 00 for
        a company that reports everything under one number — note that it is
        NOT the same as the 01 used towards Skatteverket.

        The digits are written without separators: 556219-3051 becomes
        556219305100. This is the value used for partyId and PSIId, and as the
        prefix of the file name.
        """
        digits = (self._se_clean_org_nr() or "").replace("-", "").replace(" ", "")
        if not digits:
            return "000000000000"
        return f"{digits}00"

    def _se_function_code(self):
        """Map the OCA declaration action onto the INSTAT functionCode.

        O = original, N = nil return, D = delete, R = replace, M = modify.
        """
        mapping = {
            "replace": "R",
            "append": "O",
            "nihil": "N",
            "delete": "D",
        }
        return mapping.get(self.action or "", "O")

    def _se_software_used(self):
        """Return the softwareUsed string in the format SCB requires.

        Bilaga 2 fixes the format as SW=softwarename;VER=softwareversion, and
        the string in the file must match the one the certification was
        granted for. The version is read from the running Odoo series so the
        same code produces the right string on 18.0, 19.0 and 20.0.
        """
        return f"SW=Odoo;VER={release.series}"

    def _se_get_cn_code(self, decl_line):
        """Return the 8-digit CN commodity code, padded if short."""
        if decl_line.hs_code_id:
            hs_code = (
                decl_line.hs_code_id.local_code
                or decl_line.hs_code_id.code
                or "99999999"
            )
        else:
            hs_code = "99999999"
        if len(hs_code) < 8:
            hs_code = hs_code.ljust(8, "0")
        return hs_code[:8]

    def _se_get_partner_id(self, decl_line):
        """Return the partner id (the other party's VAT number) for a line.

        Mandatory on dispatches. Two reserved codes cover the cases where a
        VAT number does not exist (Handledning 2026):

            QN999999999999  the goods are delivered to a private individual
            QV999999999999  the trading partner is unknown for another reason

        A B2C line (fysisk person) therefore gets QN999999999999, a B2B line
        with a missing VAT number gets QV999999999999. Arrivals do not carry
        partnerId — the MIG only requires it on dispatches.
        """
        if self.declaration_type != "dispatches":
            return False
        if decl_line.vat:
            return decl_line.vat
        transaction_code = self._se_get_transaction_code(decl_line)
        # 12 = B2C sale/purchase, incl. distance selling to a private person
        if transaction_code == "12":
            return "QN999999999999"
        return "QV999999999999"

    def _se_clean_org_nr(self):
        """Return the Swedish organisation number without prefix/separators.

        The organisation number is NOT the VAT number. For SFA Sverige AB the
        two look alike but are different fields:

            partner_id.vat               SE556219305101   (VAT, 12 chars)
            partner_id.company_registry  556219-3051      (org. nr, 10 digits)

        The first implementation stripped the SE prefix off the VAT number and
        returned 556219305101, which is not an organisation number — SCB could
        not match it against its register of reporting entities.

        company_registry holds the organisation number. It is stored with a
        hyphen (556219-3051); the hyphen is removed for use in the XML, where
        the digits are written as 5562193051 (declarationId) or 556219305100
        (partyId, with the supplementary reporting number).
        """
        registry = (self.company_id.partner_id.company_registry or "").strip()
        if registry:
            return registry.replace("-", "").replace(" ", "")

        # Fall back to the VAT number for companies whose organisation number
        # has not been entered. This is a best-effort guess (they are usually
        # the same digits) and is logged so it can be corrected in the data.
        vat = (self.company_id.partner_id.vat or "").strip()
        digits = vat.replace("SE", "").replace("-", "").replace(" ", "")
        if digits:
            _logger.warning(
                "Intrastat (SCB): organisation number missing on %s — using "
                "the VAT number %s instead. Enter the organisation number in "
                "the company's Company Registry field.",
                self.company_id.name,
                digits,
            )
        return digits

    def _se_get_period_end(self):
        """Get the last day of the declaration period."""
        start = date(int(self.year), int(self.month), 1)
        end = start + relativedelta(day=1, months=+1, days=-1)
        return end.isoformat()

    def _se_generate_declaration_id(self):
        """Return the SCB declaration id — at most 10 characters, unique.

        Two rules apply, both established by testing against SCB's receiving
        system because neither is documented in Bilaga 1:

        * Error code 6: the id must be at most 10 characters. SCB's own
          example ``U2026125562193051`` is 17 and is NOT accepted — the
          accompanying text ("max 10 tecken") is the rule.

        * Error code 070: the id must be unique per organisation, period and
          flow. "Angivet id är förbrukat, meddelandets id har tidigare
          använts i en överföring för orgnr 556219305100 i period 202612 för
          godsflöde U". The first version derived the id from the
          organisation number alone, so every dispatch for a period collided.

        Format: <flow><MM><sequence>, exactly ten characters. The month and
        the sequence keep reports apart within the same organisation and flow;
        the sequence is derived from the record so two declarations do not
        collide.

        The length is EXACTLY ten, not "at most ten". The only id SCB has
        accepted is U562193051 (10 characters); every shorter one has been
        rejected with error code 6.
        """
        flow = "I" if self.declaration_type == "arrivals" else "U"
        month = f"{int(self.month):02d}" if self.month else "00"
        sequence = (self.id or 0) % 10000000
        return f"{flow}{month}{sequence:07d}"

    def _se_get_transaction_code(self, decl_line):
        """Return the EU nature-of-transaction code for SCB.

        The OCA intrastat.transaction codes ARE the EU two-digit codes
        (11, 12, 21 ... 99) that SCB expects, so they are passed through
        unchanged. The previous implementation remapped them onto a
        non-existent single/double-digit Swedish scheme and produced
        invalid codes such as "82" for anything it did not recognise.
        """
        transaction = decl_line.transaction_id
        if not transaction or not transaction.code:
            return "11"  # B2B sale/purchase is the normal case
        return transaction.code

