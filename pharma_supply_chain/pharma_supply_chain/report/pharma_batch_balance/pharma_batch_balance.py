import frappe
from frappe import _
from frappe.utils import add_days, getdate
from erpnext.stock.doctype.batch.batch import get_batch_qty


def execute(filters=None):
    filters = frappe._dict(filters or {})
    criteria = {}
    if filters.status:
        criteria["pharma_quality_status"] = filters.status
    if filters.near_expiry:
        days = frappe.db.get_single_value("Pharmacy Settings", "expiry_alert_days")
        criteria["expiry_date"] = ["between", [getdate(), add_days(getdate(), 90 if days is None else days)]]
    columns = [dict(fieldname=k, label=_(l), fieldtype=t, options=o, width=160) for k,l,t,o in [
        ("item","Item","Link","Item"), ("batch","Batch","Link","Batch"), ("warehouse","Warehouse","Link","Warehouse"),
        ("expiry","Expiry Date","Date",None), ("status","Quality Status","Data",None), ("qty","Stock Qty","Float",None)]]
    rows = []
    warehouses = frappe.get_list("Warehouse", filters={"is_group":0}, pluck="name", limit_page_length=0)
    for batch in frappe.get_list("Batch", filters=criteria, fields=["name","item","expiry_date","pharma_quality_status"], limit_page_length=0):
        for warehouse in warehouses:
            qty = get_batch_qty(batch_no=batch.name, item_code=batch.item, warehouse=warehouse, for_stock_levels=True, ignore_reserved_stock=True)
            if qty and qty > 0:
                rows.append(dict(item=batch.item,batch=batch.name,warehouse=warehouse,expiry=batch.expiry_date,status=_(batch.pharma_quality_status or ""),qty=qty))
    return columns, rows
