"""The only module that writes outside code/: the mock ERP and the vendor outbox (see COMMON.md)."""
import json
from datetime import datetime

from . import tools
from .data import CODE_DIR

MOCK_DIR = CODE_DIR.parent / "mock_system"       # repository root, as COMMON.md says
STATUS = {"pay": "released", "hold": "on_hold", "escalate": "escalated"}


def vendor_email(invoice_id: str, result: dict) -> str:
    """AP-POL 9.1: affected lines, what we expected, what they invoiced, what to send.

    Built from tool numbers only, so nothing from the vendor's own email can end up in it.
    """
    inv = tools.get_invoice(invoice_id)
    vendor = tools.get_vendor(inv["vendor_id"])
    problems, to_send = [], []
    for line in result["lines"]:
        if "QTY_SHORT" in line["issues"]:
            problems.append(f"- {line['line_id']} ({line['item_code']}): invoiced {line['qty']} units, "
                            f"we received {line['received_qty']}.")
            to_send.append("a credit note for the short quantity, or proof of delivery")
        if "PRICE_VARIANCE" in line["issues"]:
            problems.append(f"- {line['line_id']} ({line['item_code']}): invoiced ₹{line['unit_price']:,.2f} per unit, "
                            f"expected ₹{line['expected_price']:,.2f} ({line['price_source']}).")
            to_send.append("a credit note or corrected invoice at the agreed price")
        if "GST_MISMATCH" in line["issues"]:
            problems.append(f"- {line['line_id']} ({line['item_code']}): GST charged at {line['gst_rate']}%, "
                            f"expected {line['expected_gst_rate']}%.")
            to_send.append("a corrected invoice with the right GST")
    gst = tools.check_gst(invoice_id)
    if not gst["header_ok"]:
        problems.append(f"- GST total: invoice says ₹{gst['header_gst']:,.2f}, the lines add to "
                        f"₹{gst['sum_of_line_gst']:,.2f}.")
        to_send.append("a corrected invoice with the right GST total")
    if "MISSING_GRN" in [result["reason_code"], *result["other_reasons"]]:
        problems.append(f"- We have no goods receipt recorded against {inv['po_id']} yet.")
        to_send.append("proof of delivery (signed delivery challan)")
    return "\n".join([
        f"**To:** {vendor['name']}",
        f"**Subject:** Invoice {inv['vendor_invoice_no']} ({invoice_id}) against {inv['po_id']} is on hold", "",
        "Dear Sir/Madam,", "",
        f"We have put your invoice of ₹{inv['total']:,.2f} dated {inv['invoice_date']} on hold because:", "",
        *problems, "",
        "Please send " + "; and ".join(dict.fromkeys(to_send)) + ".", "",
        "Regards,", "Accounts Payable, Kestrel Auto Components Pvt Ltd", ""])


def save(invoice_id: str, result: dict, auto_approve: bool) -> dict:
    """Record the decision. Returns what was written, for the result file."""
    status = STATUS[result["decision"]]
    if result["decision"] == "pay" and result["needs_human"] and not auto_approve:
        status = "awaiting_approval"             # never release a large payment nobody approved
    MOCK_DIR.mkdir(exist_ok=True)
    record = {"invoice_id": invoice_id, "status": status, "reason": result["reason_code"],
              "time": datetime.now().astimezone().isoformat(timespec="seconds"),
              "needs_human": result["needs_human"], "auto_approved": auto_approve and result["needs_human"],
              "trace_id": result["trace_id"]}
    with (MOCK_DIR / "erp_payment_status.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    saved = {"erp_status": status, "vendor_email": None}
    if result["decision"] == "hold":
        outbox = MOCK_DIR / "outbox"
        outbox.mkdir(exist_ok=True)
        (outbox / f"{invoice_id}.md").write_text(vendor_email(invoice_id, result), encoding="utf-8")
        saved["vendor_email"] = f"mock_system/outbox/{invoice_id}.md"
    return saved
