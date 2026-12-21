# -*- coding: utf-8 -*-
from odoo import models


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _l10n_se_create_asset_templates(self):
        """Cron entrypoint: create the Swedish asset templates once.

        The cron runs once in its own transaction and turns itself off
        afterwards - same pattern as l10n_se_default_k2/_k3. The creation
        is idempotent, so running it again does no harm.
        """
        from ..hooks import _create_asset_templates
        _create_asset_templates(self.env, source='l10n_se_asset_management.cron')
        cron = self.env.ref(
            'l10n_se_asset_management.cron_create_asset_templates',
            raise_if_not_found=False,
        )
        if cron:
            cron.sudo().write({'active': False})
