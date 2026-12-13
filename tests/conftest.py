"""Shared pytest fixtures ensuring rate-limit cache isolation between tests."""

import pytest
from django.core.cache import cache


@pytest.fixture(autouse=True)
def _clear_django_cache():
    cache.clear()
    yield
    cache.clear()
