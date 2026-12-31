"""Keep the test suite away from a developer's working database.

The application now reads the repository-root .env, so without this guard a plain
`pytest` would write test rows into whatever database that file points to.
"""
import os

import pytest

from database_guard import UnsafeTestDatabase, use_test_database

try:
    use_test_database(os.environ)
    refusal = None
except UnsafeTestDatabase as error:
    refusal = str(error)
if refusal:
    raise pytest.UsageError(refusal)
