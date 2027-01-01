"""Standard-library JSON backend for the LoxBerry headless PyMammotion build.

Copyright 2026 Jochim VanDorpe
SPDX-License-Identifier: GPL-3.0-only
"""

from mashumaro.mixins.json import DataClassJSONMixin as _JSONMixin


class DataClassJSONMixin(_JSONMixin):
    """Keep PyMammotion's JSON-bytes convenience API without a native backend."""

    def to_jsonb(self, **kwargs) -> bytes:
        value = self.to_json(**kwargs)
        return value.encode("utf-8") if isinstance(value, str) else value
