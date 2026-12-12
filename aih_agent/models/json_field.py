"""``fields.Json`` with the value normalisation Odoo 19 applies.

Odoo 19's Json field passes every value through ``json.dumps(default=json_default)``
before caching or storing it, so datetimes become strings and binary values (bytes)
are decoded. Odoo 18's Json field calls plain ``json.dumps``: storing ``recs.read()``
(the "before" preview of write_records holds partner images as bytes and
create_date/write_date as datetimes) fails with "Object of type bytes is not JSON
serializable". This field restores 19's behaviour for this module's Json fields.
"""
import json

from psycopg2.extras import Json as PsycopgJson

from odoo import fields
from odoo.tools.json import json_default


class Json(fields.Json):

    def convert_to_cache(self, value, record, validate=True):
        if not value:
            return None
        return json.loads(json.dumps(value, ensure_ascii=False, default=json_default))

    def convert_to_column(self, value, record, values=None, validate=True):
        if validate:
            value = self.convert_to_cache(value, record)
        if value is None:
            return None
        return PsycopgJson(value)
