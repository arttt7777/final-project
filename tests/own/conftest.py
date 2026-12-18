"""Юнит-тесты не ходят ни в базу, ни в сеть."""

import os

os.environ.setdefault("JWT_SECRET", "unit-test-secret-0123456789")
