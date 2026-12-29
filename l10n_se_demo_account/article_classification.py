"""Classify an invoice line as an article, an expense, a subscription or
consumables -- and give it the key its product is grouped on.

The demo's vendor and customer invoices are free text. Grouping them on the
raw text produced 1 579 products, most of which were not articles at all:
a hotel night, a parking fee, a person's car insurance. This module decides
what a line *is* before anything is created, so the product registry can be
small and honest.

The rules are ordered and the first match wins (design D5). Order matters:
"Sina Rezaie: Google Workspace" is an expense, not a subscription, because
the person prefix is what makes it an expense.

Nothing here touches the line text. A line keeps "Jimmy Gussander: Hotel
Kalmar" -- the traceability is the point; it is the *product* that must not
carry the person or the town.
"""
import re

# The four classes.
ARTICLE = 'article'
EXPENSE = 'expense'
SUBSCRIPTION = 'subscription'
CONSUMABLE = 'consumable'

# Expense types, with the product name each one gets. The name is what an
# expense report shows, so it is a noun, not a code.
EXPENSE_TYPES = {
    'HOTELL': 'Hotellövernattning',
    'PARK': 'Parkering',
    'TAXI': 'Taxi',
    'RESA': 'Resa',
    'MALTID': 'Måltid',
    'FORDON': 'Fordon',
    'UTB': 'Utbildning',
    'OVRIGT': 'Utlägg',
}

# Ordered: the first pattern that matches decides the type. "Bolt
# Hotell-Oslo" is a taxi -- Bolt is the transport, not the hotel.
EXPENSE_PATTERNS = [
    # TAXI before HOTELL: "Bolt Hotell-Oslo" is a taxi ride to the hotel,
    # not a hotel night (design D5).
    ('TAXI', r'\btaxi\b|\bbolt\b|\buber\b'),
    ('HOTELL', r'hotell|hotel|\bövernatt|\bovernatt|scandic|clarion|strawberry|'
               r'best western|quality hotel|comfort hotel'),
    ('PARK', r'parkering|parking'),
    ('RESA', r'\bflyg|flight|arlanda express|\btåg\b|\btag\b|\btrain\b|'
             r'biljett|\bferry\b|\bfärja\b|\bbuss\b|enkelbiljett'),
    ('MALTID', r'\bmiddag\b|\blunch\b|\bfrukost\b|\bfika\b|restaurang|'
               r'\brepresentation|\brepres|\bsnacks\b|office dinner'),
    ('FORDON', r'\bbil\b|\bbilar\b|hyrbil|\bcar\b|drivmedel|bensin|diesel|'
               r'\bbiltvätt\b|\btvätt\b|\bwash\b|'
               r'laddning|charging|biltvätt|bilskatt|försäkring|försäkr|'
               r'\binsurance\b|leasing|\bservice\b|\bdäck\b|vinterhjul|'
               r'\breg avg\b|\bavg\b|biltvätt|tvätt|wash'),
    ('UTB', r'\bkurs\b|litteratur|utbildning|konferens|\bmässa\b|\bmassa\b|'
            r'\bid06\b|utbildningsmaterial'),
]

# Accounts that only ever carry expenses. A line here is an expense even
# when the text says nothing (the text may be a bare person's name).
# 7411-7414 are salaries, not expenses: a line there is payroll, not a
# cost an employee laid out. They are deliberately NOT in this set.
EXPENSE_ACCOUNTS = {
    '5611', '5612', '5613', '5614', '5615',   # personbilar
    '5720', '5721', '5722', '5723', '5724',   # resor
    '5810', '5811',                            # hotell/logi
    '5840', '5841', '5842', '5843',            # representation
    '7331', '7332', '7333', '7334',            # personalförsäkring, resor
    '7620', '7621', '7622',                    # försäkringar
}

# The account decides the type when the text does not. A line that is just
# a person's name ("Sina") says nothing about what the money was for -- the
# account does.
ACCOUNT_EXPENSE_TYPE = {
    '5611': 'FORDON', '5612': 'FORDON', '5613': 'FORDON',
    '5614': 'FORDON', '5615': 'FORDON',
    '5720': 'RESA', '5721': 'RESA', '5722': 'RESA',
    '5723': 'RESA', '5724': 'RESA',
    '5810': 'HOTELL', '5811': 'HOTELL',
    '5840': 'MALTID', '5841': 'MALTID', '5842': 'MALTID', '5843': 'MALTID',
    '7331': 'OVRIGT', '7332': 'RESA', '7333': 'RESA', '7334': 'RESA',
    '7620': 'FORDON', '7621': 'FORDON', '7622': 'FORDON',
}

# Suppliers that bill monthly. One product per supplier: the month belongs
# to the line and the quarter, not to the product.
SUBSCRIPTION_SUPPLIERS = {
    'google': 'GOOGLE',
    'microsoft': 'MICROSOFT',
    'docusign': 'DOCUSIGN',
    'adobe': 'ADOBE',
    'perplexity': 'PERPLEXITY',
    'cloudflare': 'CLOUDFLARE',
    'spotify': 'SPOTIFY',
    'fortnox': 'FOR TNOX',
    'visma': 'VISMA',
    'zoom': 'ZOOM',
    'slack': 'SLACK',
    'openai': 'OPENAI',
    'github': 'GITHUB',
    'metacompliance': 'METACOMPLIANCE',
    'axeptio': 'AXEPTIO',
    'centhys': 'CENTHYS',
    'tionis': 'TIONIS',
}

# Words that are a consumable rather than a distinct article.
CONSUMABLES = {
    'kaffe': 'KAFFE',
    'brevvåg': 'BREVVAG',
    'batteri': 'BATTERI',
    'diskmedel': 'DISKMEDEL',
    'kartonger': 'KARTONGER',
    'papper': ' PAPPER',
    'pennor': 'PENNOR',
    'blancoo': 'BLANCOO',
    'postbox': 'POSTBOX',
    'soft wall': 'SOFTWALL',
    'skyddskläder': 'SKYDDSKLADER',
    'paket': 'PAKET',
    'brev': 'BREV',
    'rakapparat': 'RAKAPPARAT',
    'kaffebryggare': 'KAFFEBRYGGARE',
}

MONTHS = ('jan(uari)?|feb(ruari)?|mar(s)?|apr(il)?|maj|may|jun(i)?|jul(i)?|'
          'aug(usti)?|sep(tember)?|okt(ober)?|oct(ober)?|nov(ember)?|dec(ember)?')

# Article numbers come in two shapes: "[MPR4NM]" and "[NRF 9046022]".
# The NRF form carries a space, so the character class has to allow it.
ARTNR = re.compile(r'\[([A-Z0-9][A-Z0-9-]*(?:\s+[A-Z0-9][A-Z0-9-]*)*)\]')
# " - 1 Month 2023/11/01 to 2023/11/30"
P_PERIOD_DAYS = re.compile(
    r'\s*[-–]\s*\d+\s*(Month|Månad)\s+\d{4}[/-]\d{2}[/-]\d{2}\s+to\s+'
    r'\d{4}[/-]\d{2}[/-]\d{2}\s*$', re.I)
# " jan-mar", " apr-sept 2026"
P_PERIOD_RANGE = re.compile(
    r'\s*,?\s*\b(?:%s)\s*[-–]\s*(?:%s)\b(\s+\d{4})?\s*$' % (MONTHS, MONTHS), re.I)
# " juni", " maj 2027" -- month, as a whole word, at the end
P_PERIOD_SINGLE = re.compile(r'\s*,?\s*\b(?:%s)\b(\s+\d{4})?\s*$' % MONTHS, re.I)
# Leading document prefix and "[ARTNR] ":
#   "P00006: [BL120163] Inloppsmuff" -> "Inloppsmuff"
#   "[MPR4NM] Motor"                  -> "Motor"
P_ARTNR_PREFIX = re.compile(
    r'^\s*(?:P\d{5}:\s*)?\[[A-Z0-9][A-Z0-9-]*(?:\s+[A-Z0-9][A-Z0-9-]*)*\]\s*')
# The characters dms_oca_fixes rejects when it uses the name as a folder.
NAME_UNSAFE = re.compile(r'[/\\:*?"<>|]')


def strip_period(text):
    """Remove a period suffix from a product name (design D3).

    "KIN oktober" -> "KIN"; "Parkering jan-mars 2026" -> "Parkering";
    "[CW-ZABBIX] X - 1 Month 2023/11/01 to 2023/11/30" -> "X".

    The month must be a whole word at the end of the text. "Danmark"
    contains "mar" but not as a word; "Julklappar" starts with "jul" but
    is the whole text, not a suffix.
    """
    if not text:
        return ''
    out = P_PERIOD_DAYS.sub('', text)
    out = P_PERIOD_RANGE.sub('', out)
    out = P_PERIOD_SINGLE.sub('', out)
    out = P_ARTNR_PREFIX.sub('', out.strip())
    out = NAME_UNSAFE.sub('-', out)
    return out.strip().rstrip(',').strip()


def expense_type(text, account_code=None):
    """The expense type for a line.

    The words decide first; when they say nothing (the line is a person's
    name and nothing else) the account decides. Only then the catch-all.
    """
    low = (text or '').lower()
    for code, pattern in EXPENSE_PATTERNS:
        if re.search(pattern, low):
            return code
    if account_code in ACCOUNT_EXPENSE_TYPE:
        return ACCOUNT_EXPENSE_TYPE[account_code]
    return 'OVRIGT'


def _name_pattern(names):
    """A regex matching any of the given names as a whole word at the start."""
    if not names:
        return None
    alts = '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    return re.compile(r'^\s*(%s)(\s|$|,|:)' % alts)


def classify(text, account_code=None, first_names=None):
    """Classify one invoice line.

    Returns ``(cls, key, rule)`` where ``key`` is the product's
    ``default_code`` and ``rule`` names the rule that decided -- so the
    classification artefact can be audited line by line.

    ``first_names`` is the list of employee first names (design D6). It is
    passed in rather than hardcoded: the demo company owns its staff.
    """
    raw = text or ''
    low = raw.lower()

    # 1. An article number in the text is an article, always.
    hit = ARTNR.search(raw)
    if hit:
        return ARTICLE, hit.group(1), 'artnr'

    person = _name_pattern(first_names or [])
    is_person = bool(person and person.match(raw))
    # 2-3. A person prefix makes the line an expense, whatever else it says.
    if is_person:
        return EXPENSE, 'UTL-' + expense_type(raw, account_code), 'person-prefix'
    # 4. An expense account.
    if account_code in EXPENSE_ACCOUNTS:
        return EXPENSE, 'UTL-' + expense_type(raw, account_code), 'expense-account'
    # 4b. A person's name at the start of the line, without a colon:
    #     "Jimmy Biltvätt", "Björn Karlsson Train ticket". The name is the
    #     person who paid; the rest is what for. Only the first word has to
    #     be a known first name -- a second name word alone is not enough,
    #     so a supplier whose name starts with a first name is not caught.
    if person and person.match(raw + ' '):
        return EXPENSE, 'UTL-' + expense_type(raw, account_code), 'person-name'
    # 5. An expense word even without a person or an expense account.
    #    "Bolt Hotell-Oslo" has neither -- the transport and the hotel are
    #    what make it an expense. The patterns are the same as for the type,
    #    so a line that only matches here still gets a sensible type.
    for _code, pattern in EXPENSE_PATTERNS:
        if re.search(pattern, low):
            return EXPENSE, 'UTL-' + expense_type(raw, account_code), 'expense-word'
    # 6. A subscription supplier.
    for name, code in SUBSCRIPTION_SUPPLIERS.items():
        if name in low:
            return SUBSCRIPTION, 'TJN-' + code.strip(), 'subscription'
    # 7. A consumable, matched on the whole normalised text.
    base = strip_period(raw).lower().strip()
    for name, code in CONSUMABLES.items():
        if base == name:
            return CONSUMABLE, 'FOR-' + code.strip(), 'consumable'
    # 8. Not recognised: keep it as it is (design D5, rule 7).
    return ARTICLE, None, 'unmatched'
