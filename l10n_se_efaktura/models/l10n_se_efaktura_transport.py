# Copyright 2026 Vertel Sverige AB (https://vertel.se)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The transport interface: send, list, fetch (design D9).

SFTP and FTPS are the first implementations. Connect:Direct, BgCom and
BgLink are agreed alternatives and are documented, not built. A test can
mock `_open` and the interface still behaves the same.
"""

import logging

from odoo import _, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

TIMEOUT = 30


class TransportError(UserError):
    """The file could not be transferred."""


class L10nSeEfakturaTransport(models.AbstractModel):
    _name = 'l10n_se_efaktura.transport'
    _description = 'e-faktura Transport'

    # ── The interface ─────────────────────────────────────────────────

    def send(self, connection, file_name, content):
        """Upload one file. `content` is the base64 field value."""
        data = _bytes(content)
        if connection.transport_type == 'sftp':
            return self._send_sftp(connection, file_name, data)
        if connection.transport_type == 'ftps':
            return self._send_ftps(connection, file_name, data)
        raise UserError(_("No transport is configured on %s.",
                          connection.display_name))

    def list_(self, connection, path=None):
        """List the files in the report directory."""
        if connection.transport_type == 'sftp':
            return self._list_sftp(connection, path)
        if connection.transport_type == 'ftps':
            return self._list_ftps(connection, path)
        return []

    def fetch(self, connection, file_name, path=None):
        """Download one report file and return the bytes."""
        if connection.transport_type == 'sftp':
            return self._fetch_sftp(connection, file_name, path)
        if connection.transport_type == 'ftps':
            return self._fetch_ftps(connection, file_name, path)
        raise UserError(_("No transport is configured on %s.",
                          connection.display_name))

    # ── SFTP ──────────────────────────────────────────────────────────

    def _connect_sftp(self, connection):
        try:
            import paramiko
        except ImportError as error:  # pragma: no cover
            raise TransportError(_(
                "SFTP needs the python package paramiko.")) from error
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        try:
            client.connect(
                connection.transport_host,
                port=connection.transport_port or 22,
                username=connection.transport_user,
                password=connection.transport_password,
                timeout=TIMEOUT)
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "SFTP connection to %(host)s failed: %(error)s",
                host=connection.transport_host, error=error)) from error
        return client

    def _send_sftp(self, connection, file_name, data):
        client = self._connect_sftp(connection)
        try:
            sftp = client.open_sftp()
            try:
                with sftp.open(
                        _join(connection.transport_path, file_name),
                        'wb') as handle:
                    handle.write(data)
            finally:
                sftp.close()
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "SFTP upload of %(file)s failed: %(error)s",
                file=file_name, error=error)) from error
        finally:
            client.close()
        return True

    def _list_sftp(self, connection, path=None):
        client = self._connect_sftp(connection)
        try:
            sftp = client.open_sftp()
            try:
                return sftp.listdir(path or connection.transport_path or '/')
            finally:
                sftp.close()
        finally:
            client.close()

    def _fetch_sftp(self, connection, file_name, path=None):
        client = self._connect_sftp(connection)
        try:
            sftp = client.open_sftp()
            try:
                with sftp.open(
                        _join(path or connection.transport_path, file_name),
                        'rb') as handle:
                    return handle.read()
            finally:
                sftp.close()
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "SFTP fetch of %(file)s failed: %(error)s",
                file=file_name, error=error)) from error
        finally:
            client.close()

    # ── FTPS ──────────────────────────────────────────────────────────

    def _connect_ftps(self, connection):
        from ftplib import FTP_TLS
        client = FTP_TLS(timeout=TIMEOUT)
        try:
            client.connect(connection.transport_host,
                           connection.transport_port or 21)
            client.login(connection.transport_user,
                         connection.transport_password)
            client.prot_p()
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "FTPS connection to %(host)s failed: %(error)s",
                host=connection.transport_host, error=error)) from error
        return client

    def _send_ftps(self, connection, file_name, data):
        import io
        client = self._connect_ftps(connection)
        try:
            client.storbinary('STOR ' + file_name, io.BytesIO(data))
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "FTPS upload of %(file)s failed: %(error)s",
                file=file_name, error=error)) from error
        finally:
            client.quit()
        return True

    def _list_ftps(self, connection, path=None):
        client = self._connect_ftps(connection)
        try:
            return client.nlst(path or connection.transport_path)
        finally:
            client.quit()

    def _fetch_ftps(self, connection, file_name, path=None):
        import io
        client = self._connect_ftps(connection)
        buffer = io.BytesIO()
        try:
            client.retrbinary(
                'RETR ' + _join(path or connection.transport_path, file_name),
                buffer.write)
        except Exception as error:  # noqa: BLE001
            raise TransportError(_(
                "FTPS fetch of %(file)s failed: %(error)s",
                file=file_name, error=error)) from error
        finally:
            client.quit()
        return buffer.getvalue()


def _bytes(content):
    import base64
    if isinstance(content, bytes):
        return content
    if isinstance(content, str):
        return base64.b64decode(content)
    return b''


def _join(path, name):
    path = path or '/'
    if not path.endswith('/'):
        path += '/'
    return path + name
