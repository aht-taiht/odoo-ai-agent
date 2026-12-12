"""JSON schemas for the aih_agent_sale tools.

Each function returns the OpenAI function-calling JSON for one tool.
Descriptions are written in English (the LLM parses them) but reference
Vietnamese user language so the LLM knows to expect it.
"""


def _order_line_schema():
    return {"type": "object", "properties": {
        "product": {"type": "string",
                    "description": "Product display name."},
        "quantity": {"type": "number", "description": "Defaults to 1."},
        "price": {"type": "number",
                  "description": "Optional unit price override."},
    }, "required": ["product"]}


# ----- create_sale_order ---------------------------------------------

def create_sale_order_schema():
    return {"type": "function", "function": {
        "name": "create_sale_order",
        "description": (
            "Create a NEW sales quotation/order (model sale.order). The "
            "customer and products are looked up by NAME (case-insensitive). "
            "The user must confirm before the order is saved."
        ),
        "parameters": {"type": "object", "properties": {
            "partner": {"type": "string",
                        "description": "Customer display name."},
            "lines": {"type": "array", "items": _order_line_schema(),
                      "description": "Order lines (at least one)."},
            "notes": {"type": "string"},
        }, "required": ["partner", "lines"]}}}


# ----- create_partner ------------------------------------------------

def create_partner_schema():
    return {"type": "function", "function": {
        "name": "create_partner",
        "description": (
            "Create a NEW contact (model res.partner). type='person' for a "
            "natural person, type='company' for a legal entity. Set "
            "is_customer / is_vendor to mark the contact as a customer or "
            "vendor in the same call."
        ),
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "type": {"type": "string", "enum": ["person", "company"]},
            "email": {"type": "string"},
            "phone": {"type": "string"},
            "street": {"type": "string"},
            "city": {"type": "string"},
            "country": {"type": "string",
                        "description": "Country name (looked up)."},
            "is_customer": {"type": "boolean", "default": False},
            "is_vendor": {"type": "boolean", "default": False},
        }, "required": ["name"]}}}


# ----- create_product ------------------------------------------------

def create_product_schema():
    return {"type": "function", "function": {
        "name": "create_product",
        "description": (
            "Create a NEW product in the catalog (model product.template). "
            "Use THIS instead of create_record for products in Odoo 17. "
            "Type values: 'goods' (physical/storable, default for hàng hóa), "
            "'service' (dịch vụ), 'combo' (combo, needs Point of Sale). For "
            "inventory tracking (kho), also pass is_storable=True (requires "
            "stock module; saved as Odoo 17's Storable Product type)."
        ),
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"},
            "type": {"type": "string",
                     "enum": ["goods", "service", "combo"]},
            "is_storable": {"type": "boolean"},
            "sale_price": {"type": "number"},
            "cost": {"type": "number"},
            "category": {"type": "string"},
            "can_be_sold": {"type": "boolean", "default": True},
            "can_be_purchased": {"type": "boolean", "default": True},
        }, "required": ["name"]}}}


# ----- confirm_sale_order --------------------------------------------

def confirm_sale_order_schema():
    return {"type": "function", "function": {
        "name": "confirm_sale_order",
        "description": (
            "Confirm a sale order (transition from draft/sent → sale). "
            "Use when the user says 'xác nhận đơn bán hàng' / 'confirm "
            "quotation' / 'SO001 xác nhận'. Looks up the order by id or "
            "name. Returns a clear error if the order is in the wrong "
            "state (already sale, cancelled, or locked)."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer",
                          "description": "sale.order id."},
            "record_name": {"type": "string",
                            "description": "sale.order name (e.g. 'SO001')."},
        }}}}


# ----- cancel_sale_order ---------------------------------------------

def cancel_sale_order_schema():
    return {"type": "function", "function": {
        "name": "cancel_sale_order",
        "description": (
            "Cancel a sale order. Use when the user says 'hủy đơn bán' / "
            "'cancel SO001' / 'so001 hủy'. The order must NOT be locked."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


# ----- send_quotation ------------------------------------------------

def send_quotation_schema():
    return {"type": "function", "function": {
        "name": "send_quotation",
        "description": (
            "Send a quotation email to the customer (state draft → sent). "
            "Use when the user says 'gửi báo giá cho khách' / 'send quotation "
            "to customer' / 'email SO001 to the customer'. Returns a wizard "
            "description (mail composer) for the LLM to fill in a follow-up."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


# ----- view_invoice --------------------------------------------------

def view_invoice_schema():
    return {"type": "function", "function": {
        "name": "view_invoice",
        "description": (
            "Show the invoice(s) linked to a sale order. Use when the user "
            "asks 'hóa đơn của SO001' / 'invoice for SO001' / 'show me the "
            "invoices'. Returns a list of invoice ids and an action dict "
            "that the chat client can open."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}
