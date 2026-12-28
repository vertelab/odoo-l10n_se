# -*- coding: utf-8 -*-
##############################################################################
#
#    Odoo, Open Source Enterprise Management Solution, third party addon
#    Copyright (C) 2017 Vertel Sverige AB (<http://vertel.se>).
#
#    This program is free software: you can redistribute it and/or modify
#    it under the terms of the GNU Affero General Public License as
#    published by the Free Software Foundation, either version 3 of the
#    License, or (at your option) any later version.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU Affero General Public License for more details.
#
#    You should have received a copy of the GNU Affero General Public License
#    along with this program.  If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
from odoo import api, fields, models, _
import time
from datetime import datetime
from dateutil.relativedelta import relativedelta
from odoo.exceptions import ValidationError, UserError
import zipfile
import base64
import tempfile
from io import BytesIO
import csv
from zipfile import BadZipfile
from odoo.http import request

import logging

_logger = logging.getLogger(__name__)
logger = logging.getLogger(__name__)


class AccountBankStatementImport(models.TransientModel):
    """Add process_bgmax method to account.bank.statement.import."""
    _inherit = 'account.statement.import'

    @api.model
    def _parse_file(self, statement_file):
        """Parse a Mynt zip file."""
        # Not every caller is an HTTP request (the CLI, the cron and the tests
        # are not), so the client address is optional.
        try:
            remote = request.httprequest.environ.get('REMOTE_ADDR')
        except RuntimeError:
            remote = None
        _logger.debug("Mynt import from %s", remote)
        try:
            _logger.debug("Try parsing with Mynt.")
            return self.extract_zip(statement_file)
        except BadZipfile as e:
            _logger.debug("Was not a zip file.")
            return super(AccountBankStatementImport, self)._parse_file(statement_file)
        except ValueError as e:
            _logger.debug("Was a zip file but not a Mynt zip file. %s", e)
            return super(AccountBankStatementImport, self)._parse_file(statement_file)

    def extract_zip(self, statement_file):
        account_card_statement_id = False
        statement_file_copy = statement_file
        file_data = base64.b64decode(self.statement_file)
        with zipfile.ZipFile(BytesIO(file_data)) as data:
            # A list of filenames that end with .csv, this is used since I don't know what the csv file is called or
            # if there are several of them.
            filenames_csv = [filename for filename in data.namelist() if filename.endswith('.csv')]

            if not filenames_csv:
                raise ValueError("For Mynt Zip File,There is no content in the zipped file.")
            for filename in filenames_csv:
                data_read = data.read(filename)  # Is a byte string now with "\r\n" in it.
                # Seem to have to make into regular string and
                # make a list split on "\r\n" for the csv parser to work
                data_read = data_read.decode("utf-8").split("\r\n")
                csv_reader = csv.DictReader(data_read)
                first_row = next(csv.DictReader(data_read))
                _logger.warning(f"{first_row}")

                # checking all keys exist in dictionary Column names are Date, Account, Amount, Currency, Original
                # amount, Original currency, VAT amount, VAT rate, Description, Category, Comment, Filename,
                # Settlement status, Person, Card number, Accounting status, Cost center, Project
                expected_mynt_keys_v1 = (
                    'Date', 'Amount', 'Currency', 'Original amount', 'Original currency', 'VAT amount', 'VAT rate',
                    'Reverse VAT', 'Description', 'Account', 'Category', 'Comment', 'Filename', 'Settlement status',
                    'Person', 'Team', 'Card number', 'Card name', 'Accounting status')

                expected_mynt_keys_v2 = (
                    'Transaction date', 'Settlement date', 'Amount', 'Currency', 'Original amount', 'Original currency',
                    'VAT amount', 'VAT rate', 'Reverse VAT', 'Description', 'Account', 'Category', 'Comment',
                    'Filename', 'Settlement status', 'Person', 'Team', 'Card number', 'Card name', 'Accounting status')
                _logger.warning(f"{first_row.keys()}")
                if set(expected_mynt_keys_v1).issubset(first_row.keys()):
                    _logger.warning("given all keys are present in the dictionary. This seems to be a mynt csv file.")
                elif set(expected_mynt_keys_v2).issubset(first_row.keys()):
                    _logger.warning("given all keys are present in the dictionary. This seems to be a mynt csv file.")
                else:
                    _logger.warning(_("given all keys are not present in the dictionary. This is not a mynt csv file."))
                    raise ValueError(
                        _("given all keys are not present in the dictionary. This is not a mynt csv file."))

                # This far we have a zip file which contains a csv file that follows the mynt format. So we can now
                # check to see if the Journal is configured for mynt import.
                journal_id = self.env['account.journal'].browse(self.env.context.get('journal_id', False))
                _logger.warning(f"{journal_id=}")
                if not journal_id.type == "card":
                    raise UserError(_("For Mynt Zip File, please select a Card journal"))
                if not journal_id.card_debit_account:
                    raise UserError(_("For Mynt Zip Files, please select a card debit account on the selected Journal"))
                if not journal_id.card_credit_account:
                    raise UserError(
                        _("For Mynt Zip Files, please select a card credit account on the selected Journal"))

                total_amount = 0
                reverse_move_date = None
                account_card_statement_id = self.env["account.card.statement"]
                booking = self.env['l10n_se_mynt.booking']
                for row in csv_reader:
                    transaction = self._mynt_transaction(row)
                    date = transaction['date']
                    account_card_statement_id = booking.mynt_statement(
                        journal_id, date)
                    account_move = booking.mynt_create_move(
                        journal_id, transaction)
                    booking.mynt_create_statement_line(
                        transaction, account_move, account_card_statement_id)
                    total_amount += account_move.amount_total
                    if not reverse_move_date or date > reverse_move_date:
                        reverse_move_date = date
                    self._mynt_attach_receipt(
                        row, account_move, data.namelist(),
                        lambda name: data.read(name))

                if reverse_move_date:
                    reverse_move_date = reverse_move_date.replace(
                        day=5) + relativedelta(months=1)
                card_credit_account = journal_id.card_credit_account
                card_debit_account = journal_id.card_debit_account

                account_card_statement_id.journal_id = journal_id
                self.env['ir.attachment'].create({
                    'name': self.statement_filename,
                    'type': 'binary',
                    'res_model': "account.card.statement",
                    'res_id': account_card_statement_id.id,
                    'datas': self.statement_file,
                })
            return account_card_statement_id, "Mynt"

    def import_single_statement(self, single_statement_data, result):
        _logger.warning("import_single_statement" * 100)
        _logger.warning(f"{self} {single_statement_data} {result}")
        if single_statement_data[1] == "Mynt":
            result["statement_ids"] = single_statement_data
            result["notifications"] = "Mynt"
            return
        return super(AccountBankStatementImport, self).import_single_statement(single_statement_data, result)

    def _import_file(self):
        """Import a Mynt zip file, or delegate to the standard importer.

        The standard importer (account_statement_import_file) already calls
        import_single_file() itself, so calling it here as well would import
        the same file twice: the second pass finds the lines already created
        by the first one and raises "You have already imported this file".
        """
        self.ensure_one()
        file_data = base64.b64decode(self.statement_file)
        if not self._is_mynt_file(file_data):
            return super(AccountBankStatementImport, self)._import_file()

        logger.info("Start to import Mynt bank statement file %s", self.statement_filename)
        result = {
            "statement_ids": [],
            "notifications": [],
        }
        self.import_single_file(file_data, result)
        return result

    @api.model
    def _is_mynt_file(self, file_data):
        """Return True when file_data is a zip containing Mynt CSV files.

        This is a pure check: it must not call extract_zip(), which has side
        effects (it creates account.card.statement records).
        """
        try:
            with zipfile.ZipFile(BytesIO(file_data)) as data:
                return any(
                    filename.endswith(".csv") for filename in data.namelist()
                )
        except (BadZipfile, ValueError):
            return False

    def import_file_and_reconcile_button(self):
        """Process the file chosen in the wizard, create bank statement(s)
        and jump directly to the reconcilition widget"""
        # Do NOT call self._import_file() here: the parent implementation
        # (account_statement_import_file_reconcile_oca) already calls it.
        # Calling it twice imports the file twice and the second pass fails
        # with "You have already imported this file".
        return super(AccountBankStatementImport, self).import_file_and_reconcile_button()

    def import_file_button(self):
        """Process the file chosen in the wizard, create bank statement(s)
        and return an action."""
        self.ensure_one()
        result = {
            "statement_ids": [],
            "notifications": [],
        }
        logger.info("Start to import bank statement file %s", self.statement_filename)
        file_data = base64.b64decode(self.statement_file)
        self.import_single_file(file_data, result)

        _logger.warning(
            f"import_file_button {result=}")
        if result['notifications'] == 'Mynt':
            return {
                'name': _('Card Transaction'),
                'view_id': self.env.ref("account_journal_card_type.account_card_statement_form").id,
                'res_id': result['statement_ids'][0].id,
                # ~ 'domain': domain,
                'res_model': 'account.card.statement',
                'type': 'ir.actions.act_window',
                'view_mode': 'form',
            }

        logger.debug("result=%s", result)
        if not result["statement_ids"]:
            raise UserError(
                _(
                    "You have already imported this file, or this file "
                    "only contains already imported transactions."
                )
            )
        self.env["ir.attachment"].create(self._prepare_create_attachment(result))
        if self.env.context.get("return_regular_interface_action"):
            action = (
                self.env.ref("account.action_bank_statement_tree").sudo().read([])[0]
            )
            if len(result["statement_ids"]) == 1:
                action.update(
                    {
                        "view_mode": "form,tree",
                        "views": False,
                        "res_id": result["statement_ids"][0],
                    }
                )
            else:
                action["domain"] = [("id", "in", result["statement_ids"])]
        else:
            # dispatch to reconciliation interface
            # NOTE: the legacy client action tag "bank_statement_reconciliation_view"
            # no longer exists in Odoo 18 (removed with the old reconciliation
            # widget). Use the account_reconcile_oca action instead.
            action = self.env["ir.actions.actions"]._for_xml_id(
                "account_reconcile_oca.action_bank_statement_line_reconcile"
            )
            action["context"] = {
                "default_journal_id": self._context.get("journal_id"),
                "active_id": self._context.get("journal_id"),
                "active_ids": [self._context.get("journal_id")],
                "active_model": "account.journal",
                "search_default_not_reconciled": True,
                "view_ref": "account_reconcile_oca.bank_statement_line_form_reconcile_view",
            }
        return action

    def _mynt_transaction(self, row):
        """Map one CSV row to the booking's transaction dict."""
        def num(key):
            value = (row.get(key) or '').strip().replace(',', '.')
            return float(value) if value else 0.0

        rate = (row.get('VAT rate') or '').strip().replace('%', '')
        date = row.get('Date', row.get('Transaction date'))
        return {
            'date': datetime.strptime(date, '%Y-%m-%d').date(),
            'amount': num('Amount'),
            'currency': (row.get('Currency') or '').strip(),
            'original_amount': num('Original amount'),
            'original_currency': (row.get('Original currency') or '').strip(),
            'vat_amount': num('VAT amount'),
            'vat_rate': rate,
            'reverse_vat': row.get('Reverse VAT') or '',
            'description': row.get('Description') or '',
            'account_ref': (row.get('Account') or '').strip(),
            'category': row.get('Category') or '',
            'comment': row.get('Comment') or '',
            'filename': row.get('Filename') or '',
            'settlement_status': row.get('Settlement status') or '',
            'person': row.get('Person') or '',
            'team': row.get('Team') or '',
            'card_number': row.get('Card number') or '',
            'card_name': row.get('Card name') or '',
            'accounting_status': row.get('Accounting status') or '',
        }

    def _mynt_attach_receipt(self, row, account_move, names, reader):
        """Attach the receipt named in the CSV row, or flag the move."""
        filename = row.get('Filename') or ''
        found = None
        if filename and filename in names:
            found = filename
        elif filename and names and names[0] + filename in names:
            found = names[0] + filename
        if found:
            self.env['ir.attachment'].create({
                'name': filename,
                'type': 'binary',
                'res_model': 'account.move',
                'res_id': account_move.id,
                'raw': reader(found),
            })
        else:
            account_move.checked = False
