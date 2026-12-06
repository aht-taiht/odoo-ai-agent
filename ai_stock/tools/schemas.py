def confirm_picking_schema():
    return {"type": "function", "function": {
        "name": "confirm_picking",
        "description": (
            "Confirm a stock picking (transition draft → confirmed). "
            "Reserves stock if available. Use when the user says 'xác "
            "nhận picking' / 'confirm transfer WH/OUT/0001'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def assign_picking_schema():
    return {"type": "function", "function": {
        "name": "assign_picking",
        "description": (
            "Force reservation of stock for a picking. Use when the user "
            "says 'reserve stock' / 'assign picking WH/IN/0001'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def validate_picking_schema():
    return {"type": "function", "function": {
        "name": "validate_picking",
        "description": (
            "Validate a stock picking (mark as done). May return a "
            "backorder wizard if some quantities are still pending. Use "
            "when the user says 'validate' / 'hoàn thành picking' / "
            "'WH/OUT/0001 done'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def cancel_picking_schema():
    return {"type": "function", "function": {
        "name": "cancel_picking",
        "description": (
            "Cancel a stock picking. Use when the user says 'hủy picking' "
            "/ 'cancel transfer'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}
