# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).


from odoo import _, api, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = 'account.move'

    billo_delivery_ids = fields.One2many(
        'l10n_se_billo.delivery', 'move_id', string="Billo Deliveries")
    billo_delivery_count = fields.Integer(
        string="Number of Billo Deliveries",
        compute='_compute_billo_delivery_count')
    billo_object_key = fields.Char(
        string="Billo Object Key", compute='_compute_billo_delivery_count',
        store=True, index=True,
        help="The object key of the last successful delivery.")
    billo_delivery_state = fields.Selection(
        [('none', 'Not sent'), ('sent', 'Sent'), ('error', 'Error')],
        string="Billo Status", compute='_compute_billo_delivery_count')

    @api.depends('billo_delivery_ids.state', 'billo_delivery_ids.object_key')
    def _compute_billo_delivery_count(self):
        for move in self:
            deliveries = move.billo_delivery_ids
            move.billo_delivery_count = len(deliveries)
            sent = deliveries.filtered(lambda d: d.state == 'sent')
            last = sent[:1] or deliveries[:1]
            move.billo_object_key = last.object_key or False
            if sent:
                move.billo_delivery_state = 'sent'
            elif deliveries.filtered(lambda d: d.state == 'error'):
                move.billo_delivery_state = 'error'
            else:
                move.billo_delivery_state = 'none'

    def _billo_sent_delivery(self):
        """An already sent delivery — never send the same invoice twice."""
        self.ensure_one()
        return self.billo_delivery_ids.filtered(lambda d: d.state == 'sent')[:1]

    # ── Payloads ──────────────────────────────────────────────────────

    def _billo_invoice_payload(self, connection, recipient, pdf_values,
                               payload_builder, content_type='invoice',
                               generated_at=None):
        """The `invoice` payload: PDF + payment details with SE_OCR.

        The amount is the remaining amount (`amount_residual`), the
        reference is the invoice's own OCR number — the same number that is
        printed on the PDF (l10n_se_ocr).
        """
        self.ensure_one()
        pdf_bytes = pdf_values.get('raw')
        if not pdf_bytes:
            raise UserError(_(
                "%s has no rendered PDF to send to Billo.", self.name))
        files = [payload_builder.pdf_part(
            pdf_values.get('name') or '%s.pdf' % (self.name or 'invoice'),
            pdf_bytes)]
        payment = payload_builder.payment_details(
            connection,
            amount=self.amount_residual,
            due_date=self.invoice_date_due or self.invoice_date,
            reference=self.ocr_number or '')
        subject = _("Invoice %s", self.name or '')
        return payload_builder.build(
            connection, content_type, recipient, subject, files,
            payment=payment,
            invoice_reference=subject,
            generated_at=generated_at)

    def _billo_letter_payload(self, connection, recipient, pdf_bytes,
                              payload_builder, content_type='letter',
                              subject=None, generated_at=None,
                              retain=False, retention_days=None):
        """A non-payable payload (`letter`, `letter.salary`, ...).

        No payment details; `retain` only when the type allows it.
        """
        self.ensure_one()
        files = [payload_builder.pdf_part(
            '%s.pdf' % (self.name or 'letter'), pdf_bytes)]
        return payload_builder.build(
            connection, content_type, recipient,
            subject or _("Letter %s", self.name or ''), files,
            retain=retain, retention_days=retention_days,
            generated_at=generated_at)

    # ── Actions ───────────────────────────────────────────────────────

    def action_billo_deliveries(self):
        """Smart button: the deliveries of this invoice."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Billo Deliveries'),
            'res_model': 'l10n_se_billo.delivery',
            'view_mode': 'list,form',
            'domain': [('move_id', '=', self.id)],
            'context': {'default_move_id': self.id},
        }
