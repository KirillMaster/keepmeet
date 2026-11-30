

import pytest as _pytest


@_pytest.fixture(autouse=True)
def _reset_local_whisper_cache():
    from keepmeet.asr import local

    local._MODELS.clear()
    yield
    local._MODELS.clear()
