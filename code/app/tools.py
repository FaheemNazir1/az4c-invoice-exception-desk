"""Tools: every fact and every sum an agent sees comes from a function here.

The thresholds are the ones in docs/rules_found.md (taken from docs/ap_policy.md).
"""
import re
from datetime import date, datetime

from .data import query, read_doc

PRICE_TOLERANCE = 0.02       # AP-POL 3.3: plus or minus 2%
GST_ROUNDING = 1.0           # AP-POL 3.5: header GST within Rs 1
DUPLICATE_DAYS = 7           # AP-POL 4.1
BANK_CHANGE_DAYS = 30        # AP-POL 5.1
LARGE_AMOUNT = 500_000       # AP-POL 5.1 and 8.2: "more than Rs 5,00,000"


# ---------- plain lookups ----------

def get_invoice(invoice_id: str) -> dict:
    rows = query("SELECT * FROM invoices WHERE invoice_id = ?", invoice_id)
    if not rows:
        raise ValueError(f"invoice {invoice_id} is not in the database")
    return rows[0]


def get_invoice_lines(invoice_id: str) -> list[dict]:
    return query("SELECT * FROM invoice_lines WHERE invoice_id = ? ORDER BY line_no", invoice_id)


def get_po(po_id: str) -> dict | None:
    rows = query("SELECT * FROM purchase_orders WHERE po_id = ?", po_id)
    return rows[0] if rows else None


def get_po_lines(po_id: str) -> list[dict]:
    return query("SELECT * FROM po_lines WHERE po_id = ? ORDER BY line_no", po_id)


def get_grn_lines(po_id: str) -> list[dict]:
    """All goods-receipt lines recorded for a PO (empty list = no GRN yet)."""
    return query("SELECT g.grn_id, g.received_date, l.po_line_no, l.item_code, l.qty_received "
                 "FROM goods_receipts g JOIN grn_lines l ON l.grn_id = g.grn_id WHERE g.po_id = ?", po_id)


def get_vendor(vendor_id: str) -> dict:
    return query("SELECT * FROM vendors WHERE vendor_id = ?", vendor_id)[0]


def get_item_gst_rates(item_codes: list[str]) -> dict:
    marks = ",".join("?" * len(item_codes))
    rows = query(f"SELECT item_code, gst_rate FROM items WHERE item_code IN ({marks})", *item_codes)
    return {r["item_code"]: r["gst_rate"] for r in rows}


def read_vendor_email(invoice_id: str) -> str | None:
    return read_doc("vendor_emails", f"{invoice_id}.md")


def get_price_agreements(vendor_id: str) -> list[dict]:
    """Signed price revisions for a vendor, read from docs/vendor_agreements/<vendor>.md."""
    text = read_doc("vendor_agreements", f"{vendor_id}.md")
    if not text or "Signed by both parties" not in text:
        return []  # only signed agreements count (AP-POL 3.4)
    agreement_id = re.search(r"AGR-\d+", text).group(0)
    rows = re.findall(r"\|\s*(IT-\d+)\s*\|[^|]*\|\s*₹([\d,]+\.?\d*)\s*\|\s*(\d{1,2} \w+ \d{4})\s*\|", text)
    return [{"agreement_id": agreement_id, "item_code": item, "price": float(price.replace(",", "")),
             "effective_from": datetime.strptime(day, "%d %B %Y").date().isoformat()}
            for item, price, day in rows]


# ---------- checks (all arithmetic happens here) ----------

def check_prices(invoice_id: str) -> list[dict]:
    """Compare each billed unit price with the PO price, or the signed revised price."""
    inv = get_invoice(invoice_id)
    po_lines = {p["line_no"]: p for p in get_po_lines(inv["po_id"])}
    agreements = get_price_agreements(inv["vendor_id"])
    result = []
    for line in get_invoice_lines(invoice_id):
        po_line = po_lines.get(line["po_line_no"])
        row = {"line_id": line["line_id"], "item_code": line["item_code"], "description": line["description"],
               "billed_price": line["unit_price"], "po_price": po_line["unit_price"] if po_line else None,
               "expected_price": None, "price_source": None, "diff_pct": None, "ok": True}
        if po_line:
            row["expected_price"], row["price_source"] = po_line["unit_price"], inv["po_id"]
            for a in agreements:
                # ISO dates compare correctly as strings
                if a["item_code"] == line["item_code"] and inv["invoice_date"] >= a["effective_from"]:
                    row["expected_price"], row["price_source"] = a["price"], a["agreement_id"]
            diff = (line["unit_price"] - row["expected_price"]) / row["expected_price"]
            row["diff_pct"] = round(diff * 100, 2)
            row["ok"] = abs(diff) <= PRICE_TOLERANCE + 1e-9
        result.append(row)
    return result


def check_quantities(invoice_id: str) -> list[dict]:
    """Compare invoiced quantity with received quantity, per PO line."""
    inv = get_invoice(invoice_id)
    received: dict[int, float] = {}
    for g in get_grn_lines(inv["po_id"]):
        received[g["po_line_no"]] = received.get(g["po_line_no"], 0) + g["qty_received"]
    lines = get_invoice_lines(invoice_id)
    billed: dict[int, float] = {}
    for line in lines:
        billed[line["po_line_no"]] = billed.get(line["po_line_no"], 0) + line["qty"]
    return [{"line_id": line["line_id"], "item_code": line["item_code"], "billed_qty": line["qty"],
             "received_qty": received.get(line["po_line_no"], 0),
             "short_by": max(0, billed[line["po_line_no"]] - received.get(line["po_line_no"], 0)),
             "ok": billed[line["po_line_no"]] <= received.get(line["po_line_no"], 0)}
            for line in lines]


def check_gst(invoice_id: str) -> dict:
    """Line GST rate against the item master, and the header GST against the sum of the lines."""
    inv = get_invoice(invoice_id)
    lines = get_invoice_lines(invoice_id)
    rates = get_item_gst_rates([line["item_code"] for line in lines])
    rows = [{"line_id": line["line_id"], "item_code": line["item_code"], "billed_rate": line["gst_rate"],
             "master_rate": rates.get(line["item_code"]), "ok": line["gst_rate"] == rates.get(line["item_code"])}
            for line in lines]
    line_sum = round(sum(line["gst_amount"] for line in lines), 2)
    return {"lines": rows, "header_gst": inv["gst_amount"], "sum_of_line_gst": line_sum,
            "header_ok": abs(inv["gst_amount"] - line_sum) <= GST_ROUNDING}


def check_bank_change(invoice_id: str) -> dict:
    inv = get_invoice(invoice_id)
    changed = get_vendor(inv["vendor_id"])["bank_account_changed_on"]
    days = (date.fromisoformat(inv["invoice_date"]) - date.fromisoformat(changed)).days if changed else None
    risk = days is not None and 0 <= days <= BANK_CHANGE_DAYS and inv["total"] > LARGE_AMOUNT
    return {"bank_changed_on": changed, "days_before_invoice": days, "total": inv["total"], "risk": risk}


def _normalise(number: str) -> str:
    return re.sub(r"[^a-z0-9]", "", number.lower())


def search_duplicates(invoice_id: str) -> list[dict]:
    """Earlier or already-paid invoices from the same vendor for the same total (AP-POL 4.1)."""
    inv = get_invoice(invoice_id)
    same_total = query("SELECT * FROM invoices WHERE vendor_id = ? AND invoice_id != ? AND ABS(total - ?) < 0.005",
                       inv["vendor_id"], invoice_id, inv["total"])

    def payment(i: str) -> str | None:
        rows = query("SELECT payment_id FROM payments WHERE invoice_id = ? AND status = 'paid'", i)
        return rows[0]["payment_id"] if rows else None

    this_paid = payment(invoice_id) is not None
    matches = []
    for other in same_total:
        other_payment = payment(other["invoice_id"])
        # Is the other one the "original"? Paid beats unpaid; otherwise the earlier one is the original.
        if (other_payment is not None) != this_paid:
            original = other_payment is not None
        else:
            original = (other["invoice_date"], other["invoice_id"]) < (inv["invoice_date"], inv["invoice_id"])
        same_number = _normalise(other["vendor_invoice_no"]) == _normalise(inv["vendor_invoice_no"])
        days = abs((date.fromisoformat(inv["invoice_date"]) - date.fromisoformat(other["invoice_date"])).days)
        if original and (same_number or days <= DUPLICATE_DAYS):
            matches.append({"invoice_id": other["invoice_id"], "vendor_invoice_no": other["vendor_invoice_no"],
                            "invoice_date": other["invoice_date"], "total": other["total"],
                            "same_number": same_number, "days_apart": days, "payment_id": other_payment})
    return matches


def same_total_invoices(invoice_id: str) -> int:
    """How many other invoices share vendor and total. A cheap signal for triage."""
    inv = get_invoice(invoice_id)
    return query("SELECT COUNT(*) AS n FROM invoices WHERE vendor_id = ? AND invoice_id != ? "
                 "AND ABS(total - ?) < 0.005", inv["vendor_id"], invoice_id, inv["total"])[0]["n"]
