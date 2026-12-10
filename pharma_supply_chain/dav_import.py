"""Enrich the local Item catalogue from public DAV drug price declarations.

Source: https://dichvucong.dav.gov.vn/congbogiathuoc/index
API: POST /api/services/app/quanLyGiaThuoc/GetListCongBoPublicPaging

Usage (dry run):
    bench --site pharma.localhost execute "pharma_supply_chain.dav_import.analyze"

Apply updates (only empty fields by default):
    bench --site pharma.localhost execute "pharma_supply_chain.dav_import.run" --kwargs "{'apply': True}"
"""

import json
import re
import time
from pathlib import Path

import frappe
import requests
from frappe.utils import cstr

DAV_API = "https://dichvucong.dav.gov.vn/api/services/app/quanLyGiaThuoc/GetListCongBoPublicPaging"
PAGE_SIZE = 500
SLEEP_BETWEEN_PAGES = 0.2
CACHE_FILE = "dav_records_cache.json"
UPDATES_FILE = Path(__file__).resolve().parent / "data" / "dav_item_updates.json"

DAV_TO_ITEM_FIELD = {
	"pharma_active_ingredient": "hoatChat",
	"pharma_strength": "hamLuong",
	"pharma_manufacturer_name": "doanhNghiepSanXuat",
}
ITEM_FIELDS = (
	"pharma_active_ingredient",
	"pharma_strength",
	"pharma_dosage_form",
	"pharma_manufacturer_name",
)

DOSAGE_FORM_MAP = {
	"viên nén": "Tablet",
	"viên nang": "Capsule",
	"viên": "Tablet",
	"hỗn dịch": "Syrup",
	"dung dịch uống": "Syrup",
	"siro": "Syrup",
	"tiêm": "Injection",
	"truyền": "Injection",
	"kem": "Cream",
	"thuốc mỡ": "Ointment",
	"mỡ": "Ointment",
	"nhỏ mắt": "Drops",
	"nhỏ mũi": "Drops",
	"bột": "Other",
}


def _normalize_registration(value):
	return re.sub(r"[^0-9A-Za-z]", "", cstr(value)).upper()


def _map_dosage_form(value):
	text = cstr(value).lower()
	for key, mapped in DOSAGE_FORM_MAP.items():
		if key in text:
			return mapped
	return "Other"


def _cache_path():
	return frappe.get_site_path("private", CACHE_FILE)


def _load_cache():
	path = Path(_cache_path())
	if path.exists():
		return json.loads(path.read_text(encoding="utf-8"))
	return []


def _save_cache(records):
	Path(_cache_path()).write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")


def fetch_dav_records(limit=None, refresh=False, show_progress=True, page_size=PAGE_SIZE):
	"""Fetch DAV public declarations with a resumable on-disk cache."""
	records = [] if refresh else _load_cache()
	if limit is not None:
		if len(records) >= limit:
			return records[:limit]
		target_limit = limit
	else:
		target_limit = None

	skip = len(records)
	while True:
		size = page_size if target_limit is None else min(page_size, target_limit - len(records))
		if size <= 0:
			break
		response = requests.post(
			DAV_API,
			json={
				"CongBoGiaThuoc": {},
				"KichHoat": True,
				"skipCount": skip,
				"maxResultCount": size,
				"sorting": None,
			},
			timeout=120,
		)
		response.raise_for_status()
		root = response.json().get("result") or {}
		rows = root.get("items") or []
		if not rows:
			break
		records.extend(rows)
		skip += len(rows)
		_save_cache(records)
		if show_progress:
			print(f"DAV fetched: {len(records)}/{root.get('totalCount')}", flush=True)
		if skip >= (root.get("totalCount") or 0):
			break
		time.sleep(SLEEP_BETWEEN_PAGES)
	return records[:target_limit] if target_limit is not None else records


def fetch_only(refresh=False, page_size=PAGE_SIZE):
	records = fetch_dav_records(refresh=refresh, page_size=page_size)
	print(f"Done: {len(records)} DAV records cached at {_cache_path()}")


def _latest_by_registration(records):
	latest = {}
	for row in records:
		key = _normalize_registration(row.get("soDangKy"))
		if not key:
			continue
		current = latest.get(key)
		if current is None or cstr(row.get("ngayTiepNhan")) > cstr(current.get("ngayTiepNhan")):
			latest[key] = row
	return latest


def _load_items():
	items = frappe.get_all(
		"Item",
		filters={"pharma_registration_number": ["!=", ""]},
		fields=["name", "item_name", "pharma_registration_number", *ITEM_FIELDS],
		limit=0,
	)
	by_registration = {}
	for item in items:
		by_registration.setdefault(
			_normalize_registration(item.pharma_registration_number), []
		).append(item)
	return by_registration


def _clip(value, length=140):
	return cstr(value).strip()[:length]


def _proposed_values(dav_row):
	return {
		"pharma_active_ingredient": _clip(dav_row.get("hoatChat")),
		"pharma_strength": _clip(dav_row.get("hamLuong")),
		"pharma_dosage_form": _map_dosage_form(dav_row.get("dangBaoChe")),
		"pharma_manufacturer_name": _clip(dav_row.get("doanhNghiepSanXuat")),
	}


def _collect_updates(records, overwrite=False):
	dav = _latest_by_registration(records)
	db = _load_items()
	updates = {}
	matched_registrations = 0
	matched_items = 0
	for registration, items in db.items():
		dav_row = dav.get(registration)
		if not dav_row:
			continue
		matched_registrations += 1
		matched_items += len(items)
		proposed = _proposed_values(dav_row)
		for item in items:
			changes = {}
			for field in ITEM_FIELDS:
				new_value = proposed.get(field)
				if not new_value or new_value == "Other":
					continue
				current = cstr(item.get(field)).strip()
				if overwrite or not current or (field == "pharma_dosage_form" and current == "Other"):
					if current != new_value:
						changes[field] = new_value
			if changes:
				updates[item.name] = changes
	return {
		"dav_unique": len(dav),
		"matched_registrations": matched_registrations,
		"matched_items": matched_items,
		"items_to_update": len(updates),
		"updates": updates,
	}


def analyze(limit=None):
	"""Dry run: print DAV/Item overlap and how many fields could be filled."""
	records = fetch_dav_records(limit=limit)
	result = _collect_updates(records)
	print(f"DAV rows fetched         : {len(records)}")
	print(f"DAV unique SĐK           : {result['dav_unique']}")
	print(f"SĐK khớp với Item        : {result['matched_registrations']}")
	print(f"Item khớp theo SĐK       : {result['matched_items']}")
	print(f"Item sẽ được cập nhật    : {result['items_to_update']}")
	by_field = {field: 0 for field in ITEM_FIELDS}
	for changes in result["updates"].values():
		for field in changes:
			by_field[field] += 1
	for field, count in by_field.items():
		print(f"  {field:32} {count}")
	return {"items": result["items_to_update"], "fields": by_field}


def run(limit=None, apply=False, overwrite=False):
	"""Enrich matching Item fields; writes only when ``apply`` is true."""
	records = fetch_dav_records(limit=limit)
	result = _collect_updates(records, overwrite=overwrite)
	updates = result["updates"]
	print(
		f"Matched {result['matched_items']} Items by SĐK; "
		f"{len(updates)} Items need updates."
	)
	if not apply:
		print("Dry run only. Pass apply=True to write.")
		return result
	if updates:
		frappe.db.bulk_update("Item", updates)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- long-running DAV import commits per batch
	print(f"Updated {len(updates)} Items.")
	return result


def load_updates_file(file_path=None):
	path = Path(file_path) if file_path else UPDATES_FILE
	if not path.exists():
		frappe.throw(f"Không tìm thấy file cập nhật DAV: {path}")
	return json.loads(path.read_text(encoding="utf-8"))


def _collect_updates_from_map(updates_by_key, overwrite=False):
	db = _load_items()
	by_item_name = {item.name: [item] for items in db.values() for item in items}
	doc_updates = {}
	matched_items = 0
	for key, proposed in updates_by_key.items():
		items = by_item_name.get(key) or db.get(key) or []
		matched_items += len(items)
		for item in items:
			changes = {}
			for field in ITEM_FIELDS:
				new_value = proposed.get(field)
				if not new_value or new_value == "Other":
					continue
				current = cstr(item.get(field)).strip()
				if overwrite or not current or (field == "pharma_dosage_form" and current == "Other"):
					if current != new_value:
						changes[field] = new_value
			if changes:
				doc_updates[item.name] = changes
	return {"matched_items": matched_items, "updates": doc_updates}


def apply_updates_file(file_path=None, apply=False, overwrite=False):
	"""Apply the bundled DAV snapshot instantly, without calling the DAV API."""
	updates_by_key = load_updates_file(file_path)
	result = _collect_updates_from_map(updates_by_key, overwrite=overwrite)
	updates = result["updates"]
	print(
		f"DAV snapshot entries: {len(updates_by_key)} | "
		f"matched Items: {result['matched_items']} | Items to update: {len(updates)}"
	)
	if not apply:
		print("Dry run only. Pass apply=True to write.")
		return result
	if updates:
		frappe.db.bulk_update("Item", updates)
		frappe.db.commit()  # nosemgrep: frappe-manual-commit -- one-off data enrichment from a bundled snapshot
	print(f"Updated {len(updates)} Items from the DAV snapshot.")
	return result
