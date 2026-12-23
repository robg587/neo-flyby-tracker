import pytest

import fresh_code


@pytest.fixture(autouse=True)
def _code_is_current():
    """Tests swap in fake JPL functions on the loaded modules. Mark the code as current so the app's
    fresh-code check doesn't drop those modules and load clean copies."""
    fresh_code._last["stamp"] = fresh_code.stamp()
