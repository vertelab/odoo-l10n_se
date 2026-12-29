#!/usr/bin/env python3
"""Write articles.json.gz: one entry per distinct invoice line text.

The classification is a generated artefact, not a hand-written table: the
same text always gets the same class, key and rule, so the result can be
audited line by line and reproduced byte for byte.

Run from the module directory:

    python3 generate_articles.py

Output: data/articles.json.gz
"""
import gzip
import json
import os
import sys

import article_classification as ac

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(HERE, 'data', 'datasets')
OUT = os.path.join(HERE, 'data', 'articles.json.gz')

QUARTERS = [(2023, 4)] + [
    (year, quarter) for year in (2024, 2025, 2026, 2027)
    for quarter in (1, 2, 3, 4)
]
INVOICE_TYPES = ('in_invoice', 'in_refund', 'out_invoice', 'out_refund')

# The first names that occur as a person prefix in the data, measured
# 2026-12-09. They are NOT the demo company's employees: the demo company
# has nine invented staff (Asse, Camilla, ...), while the invoice texts
# carry SFA's real staff names, which were never anonymised because the
# line text is kept for traceability.
#
# Design D6 says the names should come from the staff register rather than
# a hardcoded list. That is right for the *company*, but wrong for this
# data: the register does not contain these people. The list is therefore
# measured from the data and kept here, with the counts it came from, so a
# reader can see it is not a guess:
#
#   Sina 246, Sven-Erik 226, Patrik 158, Jimmy 155, Mats 88,
#   Reino 18, Björn 7, Maria 16, Mehdi 2   (as "Firstname Lastname:" prefixes)
#
# Maria was missing until 2026-12-29, so "Maria KINLEY- Computer glasses for
# work" and "Maria ny dator" became products named after her instead of
# UTL-*. She is staff: the payroll texts on 7212/7412/7312 and the travel
# expenses on 5890 carry her name (92 journal entry lines in account18_test).
#
# The bare-first-name form ("Sina", "Jimmy") is handled by the same list.
FIRST_NAMES = [
    'Sina', 'Sven-Erik', 'Patrik', 'Jimmy', 'Mats',
    'Reino', 'Björn', 'Maria', 'Mehdi',
]


def build():
    """Return {text: {class, key, rule, name}} for every distinct text."""
    out = {}
    for year, quarter in QUARTERS:
        path = os.path.join(DATA_DIR, f'{year}q{quarter}.json.gz')
        if not os.path.exists(path):
            continue
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            moves = json.load(f)
        for move in moves:
            if move['move_type'] not in INVOICE_TYPES:
                continue
            for line in move['line_ids']:
                if line.get('display_type') != 'product':
                    continue
                text = (line.get('name') or '').strip()
                if not text or text in out:
                    continue
                cls, key, rule = ac.classify(
                    text, line.get('account_code'), FIRST_NAMES)
                out[text] = {
                    'class': cls,
                    'key': key,
                    'rule': rule,
                    'name': ac.strip_period(text),
                }
    return out


def main():
    articles = build()
    payload = json.dumps(articles, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':')).encode('utf-8')
    with gzip.GzipFile(OUT, 'wb', mtime=0) as f:
        f.write(payload)

    counts = {}
    for a in articles.values():
        counts[a['class']] = counts.get(a['class'], 0) + 1
    types = {}
    for a in articles.values():
        if a['class'] == ac.EXPENSE:
            t = a['key'].replace('UTL-', '')
            types[t] = types.get(t, 0) + 1
    print(f'{len(articles)} texter, {os.path.getsize(OUT) / 1024:.0f} kB',
          file=sys.stderr)
    print(f'klasser: {counts}', file=sys.stderr)
    print(f'utlägg:  {sorted(types.items(), key=lambda x: -x[1])}',
          file=sys.stderr)


if __name__ == '__main__':
    main()
