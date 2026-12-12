"""Seed the complete example as a single transaction on the isolated demo site."""

import frappe
from erpnext.buying.doctype.purchase_order.purchase_order import make_purchase_receipt
from erpnext.controllers.sales_and_purchase_return import make_return_doc
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import make_purchase_invoice
from frappe import _
from frappe.utils import add_days, today


def run():
	if frappe.local.site != "pharma.localhost":
		frappe.throw(_("Use the isolated demo site."))
	company, sale_wh = "Demo Pharma VN", "Stores - DPV"
	batch, item = "PHARMA-FLOW-01", "PHARMA-DEMO-01"
	if frappe.db.exists("Batch", batch):
		frappe.throw(_("This sample batch already exists. Existing transactions were preserved."))
	warehouse = (
		frappe.get_doc(
			doctype="Warehouse",
			warehouse_name="Demo Quarantine",
			company=company,
			parent_warehouse="All Warehouses - DPV",
		)
		.insert()
		.name
		if not frappe.db.exists("Warehouse", "Demo Quarantine - DPV")
		else "Demo Quarantine - DPV"
	)
	settings = frappe.get_single("Pharmacy Settings")
	settings.update(dict(quarantine_warehouse=warehouse, sales_warehouse=sale_wh, expiry_alert_days=90))
	settings.save()
	frappe.db.set_single_value("Stock Settings", "pick_serial_and_batch_based_on", "Expiry")
	frappe.get_doc(doctype="Batch", batch_id=batch, item=item, expiry_date=add_days(today(), 21)).insert()
	po = frappe.get_doc(
		doctype="Purchase Order",
		company=company,
		supplier="Demo Pharma Supplier",
		schedule_date=today(),
		items=[dict(item_code=item, qty=24, rate=1000, warehouse=warehouse, schedule_date=today())],
	).insert()
	po.submit()
	receipt = make_purchase_receipt(po.name)
	receipt.items[0].update(dict(batch_no=batch, use_serial_batch_fields=1, warehouse=warehouse))
	receipt.insert()
	receipt.submit()
	payable = make_purchase_invoice(receipt.name)
	payable.update_stock = 0
	payable.insert()
	payable.submit()
	release = frappe.get_doc(
		doctype="Pharma Batch Release",
		batch_no=batch,
		qty=24,
		inspection_notes="Demo package, batch label and expiry inspected.",
	).insert()
	release.submit()
	from pharma_supply_chain.tests.intake_helpers import create_test_file

	rx_file = create_test_file(filename="demo_rx_flow.png", is_private=1)
	rx = frappe.get_doc(
		doctype="Prescription",
		naming_series="RX-.YYYY.-.#####",
		patient_name="Demo Patient B",
		prescription_date=today(),
		attachment=rx_file.file_url,
		consent_given=1,
		status="Pending Verification",
		items=[dict(item_code=item, uom="Nos", prescribed_qty=3)],
	).insert()
	rx.status = "Verified"
	rx.save()
	sale = frappe.get_doc(
		doctype="Sales Invoice",
		company=company,
		customer="Demo Pharmacy Customer",
		due_date=today(),
		update_stock=1,
		pharma_prescription=rx.name,
		items=[
			dict(
				item_code=item,
				qty=3,
				rate=1500,
				warehouse=sale_wh,
				batch_no=batch,
				use_serial_batch_fields=1,
			)
		],
	).insert()
	sale.submit()
	credit = make_return_doc("Sales Invoice", sale.name)
	credit.update_stock = 1
	credit.items[0].update(
		dict(
			qty=-1,
			warehouse=warehouse,
			batch_no=batch,
			serial_and_batch_bundle=None,
			use_serial_batch_fields=1,
		)
	)
	credit.insert()
	credit.submit()
	recall = frappe.get_doc(
		doctype="Drug Recall",
		reason="Fictional supplier notice for the demonstration",
		batches=[dict(item_code=item, batch_no=batch)],
	).insert()
	recall.submit()
	return dict(
		purchase=po.name,
		receipt=receipt.name,
		payable=payable.name,
		release=release.name,
		transfer=release.transfer,
		prescription=rx.name,
		sale=sale.name,
		credit=credit.name,
		recall=recall.name,
	)
