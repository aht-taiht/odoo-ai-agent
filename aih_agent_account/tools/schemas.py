def post_invoice_schema():
    return {"type": "function", "function": {
        "name": "post_invoice",
        "description": (
            "Post (validate) a draft invoice / bill. Use when the user says "
            "'validate invoice' / 'đăng invoice' / 'INV/2026/0001 post'."
            "SENSITIVE — once posted, the journal entry is permanent."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def register_payment_schema():
    return {"type": "function", "function": {
        "name": "register_payment",
        "description": (
            "Open the payment-registration wizard for a posted invoice. "
            "Returns a wizard payload for the LLM to fill in (journal, "
            "amount, date) in a follow-up call. Use when the user says "
            "'ghi nhận thanh toán' / 'register payment for INV/2026/0001'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def send_invoice_schema():
    return {"type": "function", "function": {
        "name": "send_invoice",
        "description": (
            "Send an invoice to the customer (open the send & print "
            "wizard). Returns a wizard payload for the LLM. Use when "
            "the user says 'gửi invoice' / 'email invoice to customer'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def reverse_invoice_schema():
    return {"type": "function", "function": {
        "name": "reverse_invoice",
        "description": (
            "Open the credit-note reversal wizard for a posted invoice. "
            "Returns a wizard payload for the LLM. Use when the user "
            "says 'đảo ngược invoice' / 'reverse INV/2026/0001' / "
            "'credit note for INV'."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def post_payment_schema():
    return {"type": "function", "function": {
        "name": "post_payment",
        "description": (
            "Confirm a draft payment. Use when the user says 'xác nhận "
            "payment' / 'post payment'. SENSITIVE — once posted the "
            "payment is reconciled."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def validate_payment_schema():
    return {"type": "function", "function": {
        "name": "validate_payment",
        "description": (
            "Validate an in-process payment (mark as paid). Use when "
            "the user says 'validate payment' / 'mark payment as paid'. "
            "Odoo 17 has no such step (a posted payment is paid once "
            "reconciled with the bank statement): the tool explains that."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}


def reject_payment_schema():
    return {"type": "function", "function": {
        "name": "reject_payment",
        "description": (
            "Reject a payment (mark as rejected — used when the bank "
            "refused the transaction). Use when the user says 'reject "
            "payment' / 'bank refused the transfer'. Odoo 17 has no "
            "rejected state: the tool explains how to undo the payment."
        ),
        "parameters": {"type": "object", "properties": {
            "record_id": {"type": "integer"},
            "record_name": {"type": "string"},
        }}}}
