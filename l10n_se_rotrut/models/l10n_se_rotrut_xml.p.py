# -*- coding: utf-8 -*-
# Copyright (C) 2026 Vertel Sverige AB
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Build the payout request XML per Skatteverket schema 1.1."""

import xml.etree.ElementTree as ET

NS = 'http://xmls.skatteverket.se/se/skatteverket/skattered/begaran/1.1'
P = '{%s}' % NS

# The prefix used by Skatteverket's own examples. Both forms validate, but
# matching the examples makes the file readable next to theirs.
ET.register_namespace('p', NS)


def _sub(parent, tag, text=None):
    el = ET.SubElement(parent, P + tag)
    if text is not None:
        el.text = str(text)
    return el


def build_begaran(namn, typ, utforare, arenden):
    """Return the XML document as bytes.

    :param namn: NamnPaBegaran (1..16 characters)
    :param typ: TypAvBegaran — ROT, RUT or GRON_TEKNIK
    :param utforare: the executor's personal or organisation number
    :param arenden: list of dicts, see ``arende_element``
    """
    root = ET.Element(P + 'Begaran')
    _sub(root, 'NamnPaBegaran', namn)
    _sub(root, 'TypAvBegaran', typ)
    _sub(root, 'Utforare', utforare)
    for arende in arenden:
        arende_element(root, arende)
    return ET.tostring(root, encoding='UTF-8', xml_declaration=True)


def arende_element(root, arende):
    el = _sub(root, 'Arende')
    if arende.get('faktura_nr'):
        _sub(el, 'FakturaNr', arende['faktura_nr'])
    _sub(el, 'Kopare', arende['kopare'])
    fastighet = arende.get('fastighet') or {}
    if fastighet.get('beteckning'):
        f = _sub(el, 'Fastighet')
        _sub(f, 'Fastighetsbeteckning', fastighet['beteckning'])
        if fastighet.get('lagenhets_nr'):
            _sub(f, 'LagenhetsNr', fastighet['lagenhets_nr'])
        if fastighet.get('brf_orgnr'):
            _sub(f, 'BrfOrgNr', fastighet['brf_orgnr'])
    for arbete in arende.get('arbeten', []):
        a = _sub(el, 'UtfortArbete')
        _sub(a, 'TypAvUtfortArbete', arbete['typ'])
        if arbete.get('timmar') is not None:
            _sub(a, 'AntalTimmar', arbete['timmar'])
        if arbete.get('kostnad') is not None:
            _sub(a, 'Kostnad', arbete['kostnad'])
    if arende.get('ovrig_kostnad') is not None:
        _sub(el, 'OvrigKostnad', arende['ovrig_kostnad'])
    if arende.get('betalningsdatum'):
        _sub(el, 'Betalningsdatum', arende['betalningsdatum'])
    if arende.get('arbetskostnad') is not None:
        _sub(el, 'Arbetskostnad', arende['arbetskostnad'])
    _sub(el, 'BetaltBelopp', arende['betalt_belopp'])
    _sub(el, 'BegartBelopp', arende['begart_belopp'])
    _sub(el, 'Underentreprenor',
         'true' if arende.get('underentreprenor') else 'false')
    _sub(el, 'Bemanningsforetag',
         'true' if arende.get('bemanningsforetag') else 'false')
    return el
