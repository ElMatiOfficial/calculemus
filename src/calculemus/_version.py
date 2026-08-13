"""Single source of truth for the package version.

Kept in its own module so that `certificate.py` can stamp it into every record
without importing the package root (which would be circular).
"""

__version__ = "0.1.0"

#: Bumped whenever the certificate record shape changes in a way that older
#: readers cannot interpret. Ledgers are append-only and long-lived, so records
#: written today must stay readable.
CERTIFICATE_SCHEMA_VERSION = 1
