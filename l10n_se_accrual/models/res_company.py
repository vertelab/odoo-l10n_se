# -*- coding: utf-8 -*-
from odoo import models


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _l10n_se_create_accrual_templates(self):
        """Cron entrypoint: create the Swedish accrual templates once.

        The cron runs once in its own transaction and turns itself off
        afterwards - same pattern as l10n_se_default_k2/_k3. The creation
        is idempotent, so running it again does no harm.
        """
        from ..hooks import _create_accrual_templates
        _create_accrual_templates(self.env, source='l10n_se_accrual.cron')
        cron = self.env.ref(
            'l10n_se_accrual.cron_create_accrual_templates',
            raise_if_not_found=False,
        )
        if cron:
            cron.sudo().write({'active': False})
