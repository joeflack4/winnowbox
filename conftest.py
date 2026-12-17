"""Root pytest configuration. Shared fixtures live in tests/pgfixtures.py (database).

``tests/conftest.py`` belongs to WP5; this file belongs to WP0 so that every package can use
the database fixtures from the start.
"""

pytest_plugins = ["tests.pgfixtures"]
