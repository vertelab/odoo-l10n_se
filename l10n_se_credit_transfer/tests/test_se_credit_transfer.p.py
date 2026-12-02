# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from datetime import date

from lxml import etree

from odoo.tests import tagged, TransactionCase


def _setup_payment(cls, payment_method_ref, identifier, cpa_id=None):
    """Configure the payment method, mode, journal and partners for a test."""
    cls.payment_method = cls.env.ref(payment_method_ref)

    cls.env["account.payment.method.line"].create({
        "name": cls.payment_method.name,
        "payment_method_id": cls.payment_method.id,
        "journal_id": cls.journal.id,
    })

    mode_vals = {
        "name": "Swedish CT Mode",
        "payment_method_id": cls.payment_method.id,
        "company_id": cls.company.id,
        "bank_account_link": "fixed",
        "fixed_journal_id": cls.journal.id,
        "se_initiating_party_identifier": identifier,
    }
    if cpa_id:
        mode_vals["se_corporate_pay_agreement_id"] = cpa_id
    cls.payment_mode = cls.env["account.payment.mode"].create(mode_vals)


@tagged("post_install", "-at_install")
class TestSeCreditTransfer(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.company = cls.env.ref("base.main_company")
        # The company partner must carry a valid Peppol endpoint (10 digits)
        # before the country is switched to Sweden, otherwise the Peppol
        # constraint trips while writing the company.
        cls.company.partner_id.write(
            {"peppol_eas": "0007", "peppol_endpoint": "1234567890"}
        )
        cls.company.write({
            "country_id": cls.env.ref("base.se").id,
            "vat": "SE123456789701",
            "se_initiating_party_identifier": "012345678ORI0001",
            "se_corporate_pay_agreement_id": False,
        })
        cls.company.partner_id.write({
            "city": "Stockholm",
            "zip": "111 22",
            "street": "Kungsgatan 1",
        })

        cls.bank = cls.env["res.bank"].create({
            "name": "SwedBank",
            "bic": "SWEDSESSXXX",
        })

        cls.company_bank = cls.env["res.partner.bank"].create({
            "partner_id": cls.company.partner_id.id,
            "acc_number": "SE7335536296831513338982",
            "acc_type": "iban",
            "bank_id": cls.bank.id,
        })
        cls.journal = cls.env["account.journal"].create({
            "name": "Swedish Bank Journal",
            "type": "bank",
            "code": "SEBK",
            "company_id": cls.company.id,
            "bank_account_id": cls.company_bank.id,
            "currency_id": cls.env.ref("base.SEK").id,
        })

        cls.partner = cls.env["res.partner"].create({
            "name": "Swedish Supplier AB",
            "country_id": cls.env.ref("base.se").id,
            "city": "Stockholm",
            "zip": "111 22",
            "street": "Kungsgatan 10",
        })

        cls.partner_bank = cls.env["res.partner.bank"].create({
            "partner_id": cls.partner.id,
            "acc_number": "SE4550000000058398257466",
            "acc_type": "iban",
            "bank_id": cls.bank.id,
        })

    def _create_payment_order(self):
        order = self.env["account.payment.order"].create({
            "payment_type": "outbound",
            "payment_mode_id": self.payment_mode.id,
            "company_partner_bank_id": self.company_bank.id,
            "company_id": self.company.id,
            "batch_booking": True,
            "charge_bearer": "SHAR",
        })

        self.env["account.payment.line"].create({
            "order_id": order.id,
            "partner_id": self.partner.id,
            "partner_bank_id": self.partner_bank.id,
            "currency_id": self.env.ref("base.SEK").id,
            "amount_currency": 5000.00,
            "date": date.today(),
            "communication": "Invoice 12345",
            "communication_type": "normal",
        })

        return order

    # -----------------------------------------------------------------
    # Generic (se_credit_transfer)
    # -----------------------------------------------------------------

    def test_01_generic_xml(self):
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "SIGNER12345", "CPA00000001",
        )
        order = self._create_payment_order()
        xml_bytes, filename = order.generate_se_payment_file()

        self.assertTrue(filename.startswith("sct_se_"))
        self.assertTrue(filename.endswith(".xml"))

        root = etree.fromstring(xml_bytes)
        ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"}

        svc_lvl = root.xpath("//p:SvcLvl/p:Cd", namespaces=ns)
        self.assertEqual(svc_lvl[0].text, "NURG")

        self.assertFalse(root.xpath("//p:ChrgBr", namespaces=ns))
        self.assertFalse(root.xpath("//p:BtchBookg", namespaces=ns))
        self.assertFalse(root.xpath("//p:InitgPty/p:Nm", namespaces=ns))

        schme = root.xpath(
            "//p:GrpHdr/p:InitgPty/p:Id/p:OrgId/p:Othr/p:SchmeNm/p:Cd",
            namespaces=ns,
        )
        self.assertEqual(schme[0].text, "BANK")

        bic = root.xpath("//p:FinInstnId/p:BIC", namespaces=ns)
        self.assertTrue(bic)
        self.assertEqual(bic[0].text, "SWEDSESSXXX")

        amt = root.xpath("//p:InstdAmt", namespaces=ns)
        self.assertEqual(amt[0].get("Ccy"), "SEK")

        ibans = root.xpath("//p:IBAN", namespaces=ns)
        for iban in ibans:
            self.assertTrue(iban.text.startswith("SE"))

        dbtr_acct_ccy = root.xpath("//p:PmtInf/p:DbtrAcct/p:Ccy", namespaces=ns)
        self.assertEqual(dbtr_acct_ccy[0].text, "SEK")

        dbtr_id = root.xpath(
            "//p:PmtInf/p:Dbtr/p:Id/p:OrgId/p:Othr/p:Id", namespaces=ns)
        self.assertEqual(dbtr_id[0].text, "CPA00000001")
        dbtr_schme = root.xpath(
            "//p:PmtInf/p:Dbtr/p:Id/p:OrgId/p:Othr/p:SchmeNm/p:Cd",
            namespaces=ns,
        )
        self.assertEqual(dbtr_schme[0].text, "BANK")

    def test_02_missing_identifier_raises(self):
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "SIGNER12345", "CPA00000001",
        )
        order = self._create_payment_order()
        order.company_id.se_initiating_party_identifier = False
        order.payment_mode_id.se_initiating_party_identifier = False

        with self.assertRaises(Exception):
            order.generate_payment_file()

    def test_02b_bankgiro_identifier_is_accepted(self):
        """A Swedish bankgiro number (7 digits) is a valid identifier.

        The generic (non-MIG-2.0) branch used to require 9 characters, so
        every bankgiro number was rejected with "Expected 9-35 alphanumeric
        characters" even though the field help names a bankgiro as a valid
        value. Max35Text in pain.001.001.03/09 is minLength=1, maxLength=35.
        """
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "9938812",
        )
        order = self._create_payment_order()
        xml_bytes, _filename = order.generate_payment_file()
        self.assertTrue(xml_bytes)

    def test_02c_bankgiro_with_hyphen_is_sanitised(self):
        """993-8812 is written with a hyphen; the XML element is alphanumeric."""
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "993-8812",
        )
        order = self._create_payment_order()
        self.assertEqual(order._se_identifier(), "9938812")

        xml_bytes, _filename = order.generate_payment_file()
        root = etree.fromstring(xml_bytes)
        ns = {"p": root.nsmap[None]}
        initg_id = root.xpath(
            "//p:GrpHdr/p:InitgPty/p:Id/p:OrgId/p:Othr/p:Id", namespaces=ns)
        self.assertEqual(initg_id[0].text, "9938812")

    def test_02d_too_short_identifier_still_raises(self):
        """Seven is the floor: a six-character value is still rejected."""
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "123456",
        )
        order = self._create_payment_order()
        with self.assertRaises(Exception):
            order.generate_payment_file()

    def test_03_filename_format(self):
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "SIGNER12345", "CPA00000001",
        )
        order = self._create_payment_order()
        xml_bytes, filename = order.generate_se_payment_file()
        self.assertIn(order.name, filename)

    def test_04_non_swedbank_includes_btch_chrg(self):
        """Verify BtchBookg and ChrgBr are included for non-Swedbank banks."""
        nordea = self.env["res.bank"].create({
            "name": "Nordea",
            "bic": "NDEASESSXXX",
        })
        self.company_bank.bank_id = nordea
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "SIGNER12345", "CPA00000001",
        )
        order = self._create_payment_order()
        xml_bytes, filename = order.generate_se_payment_file()

        root = etree.fromstring(xml_bytes)
        ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"}

        chrg = root.xpath("//p:ChrgBr", namespaces=ns)
        self.assertTrue(chrg)
        self.assertEqual(chrg[0].text, "SHAR")

        btch = root.xpath("//p:BtchBookg", namespaces=ns)
        self.assertTrue(btch)
        self.assertEqual(btch[0].text, "true")

    def test_05_non_iban_bankgiro_account(self):
        """Verify non-IBAN (Bankgiro) accounts generate Othr/Id with SchmeNm/Prtry = BGNR,
        and that the debtor account also uses BGNR scheme when company bank is a Bankgiro number."""
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer",
            "SIGNER12345", "CPA00000001",
        )
        bg_bank_account = self.env["res.partner.bank"].create({
            "partner_id": self.company.partner_id.id,
            "acc_number": "12345678",
            "acc_type": "bank",
            "bank_id": self.bank.id,
        })
        order = self.env["account.payment.order"].create({
            "payment_type": "outbound",
            "payment_mode_id": self.payment_mode.id,
            "company_partner_bank_id": bg_bank_account.id,
            "company_id": self.company.id,
            "batch_booking": True,
            "charge_bearer": "SHAR",
        })

        bg_partner = self.env["res.partner"].create({
            "name": "Bankgiro Supplier",
            "country_id": self.env.ref("base.se").id,
            "city": "Stockholm",
            "zip": "111 22",
        })
        bg_bank = self.env["res.partner.bank"].create({
            "partner_id": bg_partner.id,
            "acc_number": "55183727",
            "acc_type": "bank",
            "bank_id": self.bank.id,
        })
        self.env["account.payment.line"].create({
            "order_id": order.id,
            "partner_id": bg_partner.id,
            "partner_bank_id": bg_bank.id,
            "currency_id": self.env.ref("base.SEK").id,
            "amount_currency": 3875.00,
            "date": date.today(),
            "communication": "005041",
            "communication_type": "normal",
        })

        self.assertEqual(bg_bank.acc_type, "bgnr")
        # The debtor side must also be a Bankgiro account: link the company's
        # Bankgiro account to the journal (UI: Journal > Bankgiro-konto).
        bg_bank_account.acc_type = "bgnr"
        order.journal_id.bankgiro_account_id = bg_bank_account
        self.assertEqual(order.journal_id.bankgiro_account_id.acc_type, "bgnr")

        xml_bytes, filename = order.generate_se_payment_file()
        root = etree.fromstring(xml_bytes)
        ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"}

        # -- Debtor agent (bank BIC) --
        # The Bankgiro account carries the bank here, so the BIC must come
        # from the account itself. A Bankgiro account without a bank (the
        # normal case) falls back to the journal's BIC — see _se_own_bank_bic.
        dbtr_bic = root.xpath(
            "//p:PmtInf/p:DbtrAgt/p:FinInstnId/p:BIC", namespaces=ns)
        self.assertTrue(dbtr_bic)
        self.assertEqual(dbtr_bic[0].text, self.bank.bic)

        # -- Creditor account (Bankgiro) --
        cdtr_othr_ids = root.xpath(
            "//p:CdtTrfTxInf/p:CdtrAcct/p:Id/p:Othr/p:Id", namespaces=ns)
        self.assertTrue(cdtr_othr_ids)
        self.assertEqual(cdtr_othr_ids[0].text, "55183727")

        cdtr_prtry = root.xpath(
            "//p:CdtTrfTxInf/p:CdtrAcct/p:Id/p:Othr/p:SchmeNm/p:Prtry",
            namespaces=ns,
        )
        self.assertTrue(cdtr_prtry)
        self.assertEqual(cdtr_prtry[0].text, "BGNR")

        cdtr_iban = root.xpath(
            "//p:CdtTrfTxInf/p:CdtrAcct/p:Id/p:IBAN", namespaces=ns)
        self.assertFalse(cdtr_iban)

        # -- Debtor account (must also use BGNR) --
        dbtr_othr_ids = root.xpath(
            "//p:PmtInf/p:DbtrAcct/p:Id/p:Othr/p:Id", namespaces=ns)
        self.assertTrue(dbtr_othr_ids)
        self.assertEqual(dbtr_othr_ids[0].text, "12345678")

        dbtr_prtry = root.xpath(
            "//p:PmtInf/p:DbtrAcct/p:Id/p:Othr/p:SchmeNm/p:Prtry",
            namespaces=ns,
        )
        self.assertTrue(dbtr_prtry)
        self.assertEqual(dbtr_prtry[0].text, "BGNR")

        dbtr_iban = root.xpath(
            "//p:PmtInf/p:DbtrAcct/p:Id/p:IBAN", namespaces=ns)
        self.assertFalse(dbtr_iban)

    # -----------------------------------------------------------------
    # Swedbank MIG 2.0 (se_credit_transfer_20)
    # -----------------------------------------------------------------

    def test_20_swedbank_02_xml(self):
        _setup_payment(
            self, "l10n_se_credit_transfer.se_credit_transfer_20",
            "012345678ORI0001", "123456789CPO0001",
        )
        order = self._create_payment_order()
        xml_bytes, filename = order.generate_se_payment_file()

        self.assertTrue(filename.startswith("sct_se_"))

        root = etree.fromstring(xml_bytes)
        ns = {"p": "urn:iso:std:iso:20022:tech:xsd:pain.001.001.03"}

        svc_lvl = root.xpath("//p:SvcLvl/p:Cd", namespaces=ns)
        self.assertEqual(svc_lvl[0].text, "NURG")

        # 2.0 has no ChrgBr
        self.assertFalse(root.xpath("//p:ChrgBr", namespaces=ns))

        # 2.0 has no BtchBookg
        self.assertFalse(root.xpath("//p:BtchBookg", namespaces=ns))

        # 2.0 has InitgPty/Nm
        nm = root.xpath("//p:InitgPty/p:Nm", namespaces=ns)
        self.assertTrue(nm)

        # 2.0 uses BANK scheme
        schme = root.xpath(
            "//p:GrpHdr/p:InitgPty/p:Id/p:OrgId/p:Othr/p:SchmeNm/p:Cd",
            namespaces=ns,
        )
        self.assertEqual(schme[0].text, "BANK")

        # 2.0 has DbtrAgt/FinInstnId/PstlAdr/Ctry
        ctry = root.xpath(
            "//p:PmtInf/p:DbtrAgt/p:FinInstnId/p:PstlAdr/p:Ctry",
            namespaces=ns,
        )
        self.assertTrue(ctry)
        self.assertEqual(ctry[0].text, "SE")

        # 2.0 has Dbtr/Id with CPA ID
        dbtr_id = root.xpath(
            "//p:PmtInf/p:Dbtr/p:Id/p:OrgId/p:Othr/p:Id", namespaces=ns)
        self.assertEqual(dbtr_id[0].text, "123456789CPO0001")
        dbtr_schme = root.xpath(
            "//p:PmtInf/p:Dbtr/p:Id/p:OrgId/p:Othr/p:SchmeNm/p:Cd",
            namespaces=ns,
        )
        self.assertEqual(dbtr_schme[0].text, "BANK")
