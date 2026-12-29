# -*- coding: utf-8 -*-
# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""Connection actions: event keys, onboarding, company and person mirroring."""
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


class L10nSeMyntApiConnection(models.Model):
    _inherit = 'l10n_se_mynt_api.connection'

    def _mynt_event_key(self, payload, raw=''):
        """Derive the event key and type of a payload.

        ``transaction:{id}:{rev}`` for transactions, the document id for
        document events, and a timestamp-based key for onboarding picks.
        """
        if not isinstance(payload, dict):
            return 'unknown', False
        if payload.get('id') and payload.get('rev') is not None \
                and payload.get('status'):
            return 'transaction', 'transaction:%s:%s' % (
                payload['id'], payload['rev'])
        if payload.get('event') == 'card_assignment_requested':
            return 'card_assignment', 'card_assignment:%s:%s' % (
                payload.get('companyId') or '', payload.get('timestamp') or '')
        if payload.get('documentId') or payload.get('sourceInvoiceId'):
            kind = payload.get('type') or payload.get('kind') or 'document'
            key = payload.get('documentId') or '%s:%s' % (
                payload.get('sourceInvoiceId'), kind)
            return 'document', 'document:%s:%s' % (kind, key)
        if payload.get('fileHandle') or payload.get('pdfUrl'):
            return 'document', 'document:%s' % (
                payload.get('documentId') or payload.get('sourceInvoiceId') or '')
        return 'unknown', False

    @api.model
    def _mynt_webhook_accept(self, slug, token):
        """Resolve a webhook call onto a connection.

        Returns ``(connection, status)``: 404 for an unknown slug, 403 for a
        wrong or missing token (nothing is stored then), 0 for an accepted
        call. Inactive connections are treated as unknown.
        """
        connection = self.sudo().search([
            ('webhook_slug', '=', slug or ''),
            ('active', '=', True),
        ], limit=1)
        if not connection:
            return self.browse(), 404
        if not connection.webhook_token or token != connection.webhook_token:
            return connection, 403
        return connection, 0

    def _mynt_journal(self):
        """The card journal transactions are booked on."""
        self.ensure_one()
        if self.journal_id:
            return self.journal_id
        return self.env['account.journal'].sudo().search([
            ('company_id', '=', self.company_id.id),
            ('type', '=', 'card'),
        ], limit=1)

    # ── Onboarding (task 3.3) ─────────────────────────────────────────

    def action_mynt_get_onboarding_url(self):
        self.ensure_one()
        Client = self.env['l10n_se_mynt_api.client']
        url, _result = Client.generate_onboarding_url(self)
        if not url:
            raise UserError(_("Mynt did not return an onboarding URL."))
        self.write({
            'last_onboarding_url': url,
            'last_onboarding_at': fields.Datetime.now(),
        })
        return True

    def action_mynt_send_onboarding_people(self):
        """POST the employee list to the generated onboarding link."""
        self.ensure_one()
        if not self.last_onboarding_url:
            raise UserError(_("Fetch the onboarding URL first."))
        people = self._mynt_people_for_onboarding()
        if not people:
            raise UserError(_(
                "No persons with a Mynt externalId to send. Set mynt_role and "
                "mynt_external_id on the persons first."))
        Client = self.env['l10n_se_mynt_api.client']
        Client.send_onboarding_people(self, self.last_onboarding_url, people)
        return True

    # ── Invitations (L2, task 2.2) ────────────────────────────────────

    def _mynt_invitable_partners(self):
        """The persons that exist at Mynt and can be invited.

        An invitation is an update of the person Mynt already has, so a
        partner without a Mynt id cannot be invited — the person is created
        first. This is why a repeated invitation never creates a second
        person.
        """
        self.ensure_one()
        return self.env['res.partner'].sudo().search([
            ('mynt_person_id', '!=', False),
            ('mynt_role', 'in', ('ADMIN', 'CARD_HOLDER', 'ACCOUNTANT')),
        ])

    def action_mynt_send_invitations(self):
        """Send the e-mail invitation to the registered persons.

        Running it again is how an invitation is repeated: the same
        ``externalId`` is used and Mynt updates the existing person.
        """
        self.ensure_one()
        partners = self._mynt_invitable_partners()
        if not partners:
            raise UserError(_(
                "No person is registered at Mynt yet. Create the company and "
                "the persons first — the invitation is sent to a person Mynt "
                "already has."))
        Client = self.env['l10n_se_mynt_api.client']
        for partner in partners:
            Client.invite_person(self, partner.mynt_external_id)
            partner.write({'mynt_invited_at': fields.Datetime.now()})
        return True

    def action_mynt_invite_again(self):
        """Re-send the invitation to the same persons (no new person)."""
        return self.action_mynt_send_invitations()

    def _mynt_people_for_onboarding(self):
        self.ensure_one()
        partners = self.env['res.partner'].sudo().search([
            ('mynt_external_id', '!=', False),
            ('mynt_role', 'in', ('ADMIN', 'CARD_HOLDER', 'ACCOUNTANT')),
        ])
        return [
            {'externalId': p.mynt_external_id, 'name': p.name}
            for p in partners
        ]

    # ── KYC and deposit (tasks 3.4, 3.5) ──────────────────────────────

    def action_mynt_check_kyc(self):
        self.ensure_one()
        Client = self.env['l10n_se_mynt_api.client']
        data, _result = Client.check_kyc(self)
        values = {}
        if data.get('kycStatus') in ('NOT_STARTED', 'PENDING', 'APPROVED'):
            values['kyc_status'] = data['kycStatus']
        elif data.get('kycStatus') == 'REJECTED':
            values['kyc_status'] = 'REJECTED'
        if data.get('creditStatus') in ('ENABLED', 'DISABLED'):
            values['credit_status'] = data['creditStatus']
        if values:
            self.write(values)
        if self.kyc_status == 'APPROVED':
            deposit, _result = Client.get_deposit_info(self)
            self.deposit_info = json.dumps(deposit) if deposit else False
        else:
            self.deposit_info = False
        return True

    # ── Company and persons (tasks 3.1, 3.2) ──────────────────────────

    def action_mynt_register_company(self):
        """Create the company at Mynt, or reuse the id we already have."""
        self.ensure_one()
        company = self.company_id
        if company.mynt_company_id:
            _logger.info(
                "Company %s already has Mynt id %s — reused",
                company.id, company.mynt_company_id)
            return company.mynt_company_id
        if not company.mynt_external_id:
            company.mynt_external_id = 'company-%s' % company.id
        Client = self.env['l10n_se_mynt_api.client']
        payload = {
            'name': company.name,
            'businessId': company.company_registry or '',
        }
        mynt_id, _result = Client.create_company(
            self, company.mynt_external_id, payload)
        company.mynt_company_id = mynt_id
        return mynt_id

    def _mynt_check_one_admin(self, persons):
        """At least one ADMIN must be present before calling Mynt."""
        if not any(p.get('role') == 'ADMIN' for p in persons):
            raise ValidationError(_(
                "At least one person must have the role ADMIN before the "
                "company and its persons are sent to Mynt."))

    def action_mynt_register_persons(self, persons=None):
        """Create the persons at Mynt with their roles.

        ``persons`` is a list of dicts with ``name``, ``role`` and an
        optional ``externalId``. A partner that already has a Mynt id is
        never created again.
        """
        self.ensure_one()
        persons = persons if persons is not None else self._mynt_pending_persons()
        if not persons:
            raise UserError(_("No persons to register."))
        # The gate looks at the company's persons, not just the pending ones:
        # an ADMIN who is already registered still counts.
        self._mynt_check_one_admin(self._mynt_all_roles() or persons)
        Client = self.env['l10n_se_mynt_api.client']
        for person in persons:
            partner = person.get('partner')
            external_id = (person.get('externalId')
                           or (partner and partner.mynt_external_id)
                           or 'person-%s' % ((partner.id if partner else 0),))
            if partner and partner.mynt_person_id:
                continue
            if partner and not partner.mynt_external_id:
                partner.mynt_external_id = external_id
            person_id, _result = Client.create_person(self, external_id, {
                'name': person.get('name'),
                'role': person.get('role') or 'CARD_HOLDER',
            })
            if partner:
                partner.write({
                    'mynt_person_id': person_id,
                    'mynt_external_id': external_id,
                    'mynt_role': person.get('role') or 'CARD_HOLDER',
                })
        return True

    def _mynt_all_roles(self):
        """Every person with a Mynt role (registered or not)."""
        self.ensure_one()
        partners = self.env['res.partner'].sudo().search([
            ('mynt_role', 'in', ('ADMIN', 'CARD_HOLDER', 'ACCOUNTANT')),
        ])
        return [{'name': p.name, 'role': p.mynt_role} for p in partners]

    def _mynt_pending_persons(self):
        self.ensure_one()
        partners = self.env['res.partner'].sudo().search([
            ('mynt_role', 'in', ('ADMIN', 'CARD_HOLDER', 'ACCOUNTANT')),
            ('mynt_person_id', '=', False),
        ])
        return [
            {'name': p.name, 'role': p.mynt_role, 'externalId': p.mynt_external_id,
             'partner': p} for p in partners
        ]


class L10nSeMyntApiDocument(models.Model):
    _inherit = 'l10n_se_mynt_api.document'

    def _mynt_store_from_payload(self, connection, payload, event_id=None):
        """Store a document event; "waiting" when it carries no PDF."""
        kind = payload.get('kind') or payload.get('type') or 'credit_invoice'
        if kind not in ('credit_invoice', 'reminder', 'topup_receipt'):
            kind = 'credit_invoice'
        pdf_url = payload.get('pdfUrl') or payload.get('url') or False
        doc_id = (payload.get('documentId')
                  or payload.get('sourceInvoiceId') or '')
        existing = self.sudo().search([
            ('connection_id', '=', connection.id),
            ('mynt_document_id', '=', doc_id),
            ('kind', '=', kind),
        ], limit=1)
        values = {
            'connection_id': connection.id,
            'event_id': event_id or False,
            'kind': kind,
            'mynt_document_id': doc_id,
            'pdf_url': pdf_url,
            'amount': float(payload.get('amount') or 0.0),
            'date': payload.get('date') or False,
            'source_invoice_id': payload.get('sourceInvoiceId') or False,
            'state': 'fetched' if pdf_url else 'waiting',
        }
        if existing:
            if pdf_url and not existing.pdf_url:
                existing.write({'pdf_url': pdf_url, 'state': 'fetched'})
            return existing
        return self.sudo().create(values)

    @api.model
    def _mynt_link_document(self, document):
        """Link a document to an entry when the match is unambiguous.

        Same sourceInvoiceId first, then amount + date as a fallback. Two
        candidates is not a match — the document then waits in the review list.
        """
        Move = self.env['account.move'].sudo()
        move = Move
        if document.source_invoice_id:
            move = Move.search([
                ('ref', 'ilike', document.source_invoice_id),
                ('journal_id.company_id', '=', document.company_id.id),
            ], limit=2)
            if len(move) != 1:
                move = Move
        if not move and document.amount and document.date:
            move = Move.search([
                ('date', '=', document.date),
                ('amount_total_signed', '=', document.amount),
                ('journal_id.company_id', '=', document.company_id.id),
            ], limit=2)
            if len(move) != 1:
                move = Move
        if move:
            document.write({'move_id': move.id, 'state': 'linked'})
            if document.attachment_id:
                document.attachment_id.write({
                    'res_model': 'account.move', 'res_id': move.id})
        else:
            document.write({'state': 'to_review'})
        return move

    @api.model
    def _cron_fetch_documents(self, limit=20):
        """Fetch the PDFs of documents waiting for one."""
        documents = self.search([
            ('state', '=', 'fetched'),
            ('pdf_url', '!=', False),
            ('attachment_id', '=', False),
        ], limit=limit)
        for document in documents:
            try:
                document._mynt_fetch_pdf()
            except Exception as error:  # noqa: BLE001 - kept on the record
                _logger.warning(
                    "Mynt document %s: PDF fetch failed: %s",
                    document.id, error)
        self.env.cr.commit()
        return True

    def _mynt_fetch_pdf(self):
        self.ensure_one()
        import requests
        response = requests.get(
            self.pdf_url,
            headers=self.connection_id and
            {'partner-api-token': self.connection_id.partner_api_token or ''} or {},
            timeout=30)
        if response.status_code != 200:
            return False
        attachment = self.env['ir.attachment'].sudo().create({
            'name': '%s-%s.pdf' % (self.kind, self.mynt_document_id or self.id),
            'type': 'binary',
            'res_model': 'l10n_se_mynt_api.document',
            'res_id': self.id,
            'raw': response.content,
        })
        self.write({'attachment_id': attachment.id, 'state': 'fetched'})
        self._mynt_link_document(self)
        return attachment
