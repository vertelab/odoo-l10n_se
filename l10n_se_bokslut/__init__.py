from . import models
# No `from . import tests` here: Odoo imports the test package itself when
# --test-enable is on. Importing it from the module root pulls odoo.tests
# into every production registry load (ERROR odoo.tests.common: Importing
# test framework ... on every start, sfa18-test 2026-12-10).
