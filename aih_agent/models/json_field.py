"""``fields.Json`` with Odoo 19's serialisation, for Odoo 17.

Odoo 19 stores a Json value through ``json.dumps(..., default=json_default)``: bytes are decoded,
dates become strings, anything else is ``str()``-ed. Odoo 17 hands the value to ``json.dumps`` as
is, so ``read()`` output — binary fields as bytes, ``create_date`` as datetime — cannot be stored
(``TypeError: Object of type bytes is not JSON serializable``). The tool invocations keep exactly
that kind of value (``preview["before"]`` is a ``read()``), hence this field.
"""

import datetime
import json

from psycopg2.extras import Json as PsycopgJson

from odoo import fields
from odoo.tools.func import lazy
from odoo.tools.misc import ReadonlyDict


def json_default(obj):
    """Odoo 19's ``odoo.tools.json.json_default`` (19.0), minus the 19-only Domain type."""
    if isinstance(obj, datetime.datetime):
        return fields.Datetime.to_string(obj)
    if isinstance(obj, datetime.date):
        return fields.Date.to_string(obj)
    if isinstance(obj, lazy):
        return obj._value
    if isinstance(obj, ReadonlyDict):
        return dict(obj)
    if isinstance(obj, bytes):
        return obj.decode()
    return str(obj)


class Json(fields.Json):
    """Same column and reading as ``fields.Json``; values are serialised like Odoo 19 does."""

    def convert_to_cache(self, value, record, validate=True):
        if not value:
            return None
        return json.loads(json.dumps(value, ensure_ascii=False, default=json_default))

    def convert_to_column(self, value, record, values=None, validate=True):
        value = self.convert_to_cache(value, record)
        if value is None:
            return None
        return PsycopgJson(value)
