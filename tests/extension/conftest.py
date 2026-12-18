"""Фикстуры HTTP-тестов расширения: переиспользуем клиентов из приёмочных."""

from tests.acceptance.conftest import (  # noqa: F401 - фикстуры pytest
    admin,
    alice,
    anon,
    bob,
    resource,
)
