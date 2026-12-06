def _order_line_schema():
    return {"type": "object", "properties": {
        "product": {"type": "string"},
        "quantity": {"type": "number", "description": "Defaults to 1."},
        "price": {"type": "number"},
    }, "required": ["product"]}


def create_purchase_order_schema():
    return {"type": "function", "function": {
        "name": "create_purchase_order",
        "description": (
            "Create a NEW purchase order / RFQ (model purchase.order). The "
            "vendor and products are looked up by NAME. The user must "
            "confirm before the order is saved."
        ),
        "parameters": {"type": "object", "properties": {
            "vendor": {"type": "string",
                       "description": "Vendor display name."},
            "lines": {"type": "array", "items": _order_line_schema(),
                      "description": "At least one line."},
            "notes": {"type": "string"},
        }, "required": ["vendor", "lines"]}}}


def confirm_purchase_order_schema():
    return {"type": "function", "function": {
        "name": "confirm_purchase_order",
        "description": (
            "Confirm a purchase order (transition draft/sent/to_approve → "
            "purchase). Use when the user says 'xác nhận đơn mua' / 'confirm "
            "PO' / 'PO001 duyệt'. If approval is required the order goes "
            "to 'to approve' state first."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def cancel_purchase_order_schema():
    return {"type": "function", "function": {
        "name": "cancel_purchase_order",
        "description": (
            "Cancel a purchase order. Use when the user says 'hủy đơn mua' / "
            "'cancel PO001'. The order must NOT be locked and must not have "
            "non-draft/non-cancel invoices."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def create_vendor_bill_schema():
    return {"type": "function", "function": {
        "name": "create_vendor_bill",
        "description": (
            "Generate a vendor bill (account.move) from a confirmed "
            "purchase order. Use when the user says 'tạo hóa đơn mua' / "
            "'create vendor bill for PO001'. Requires the PO to be in "
            "'purchase' state."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def view_vendor_bill_schema():
    return {"type": "function", "function": {
        "name": "view_vendor_bill",
        "description": (
            "Show the vendor bill(s) linked to a purchase order. Returns "
            "an action dict the chat client can open."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}
