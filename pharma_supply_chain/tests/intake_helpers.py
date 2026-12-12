"""Reusable test helpers for creating valid private JPG/PNG/PDF prescription Files (#53, #54)."""

import io

import frappe
from PIL import Image


def make_png_bytes(width: int = 8, height: int = 8) -> bytes:
	buf = io.BytesIO()
	Image.new("RGB", (width, height), color=(240, 245, 242)).save(buf, format="PNG")
	return buf.getvalue()


def make_jpeg_bytes(width: int = 8, height: int = 8) -> bytes:
	buf = io.BytesIO()
	Image.new("RGB", (width, height), color=(245, 240, 235)).save(buf, format="JPEG")
	return buf.getvalue()


def make_pdf_bytes(note: str = "") -> bytes:
	try:
		from pypdf import PdfWriter

		writer = PdfWriter()
		writer.add_blank_page(width=200, height=200)
		if note:
			writer.add_metadata({"/Subject": note})
		buf = io.BytesIO()
		writer.write(buf)
		return buf.getvalue()
	except Exception:
		return (
			b"%PDF-1.4\n"
			b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
			b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
			b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >> endobj\n"
			b"xref\n0 4\n0000000000 65535 f \n"
			b"trailer << /Size 4 /Root 1 0 R >>\n"
			b"startxref\n190\n%%EOF\n"
		)


def create_test_file(
	*,
	filename: str | None = None,
	content: bytes | None = None,
	is_private: int = 1,
	attached_to_doctype: str | None = None,
	attached_to_name: str | None = None,
	attached_to_field: str | None = None,
	owner: str | None = None,
):
	"""Insert a real File record on disk for the active site and return the File doc."""
	tag = frappe.generate_hash(length=8)
	fname = filename or f"rx_{tag}.png"
	raw = content if content is not None else make_png_bytes()
	prev_user = frappe.session.user
	if owner and owner != prev_user:
		frappe.set_user(owner)
	try:
		doc = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": fname,
				"is_private": is_private,
				"content": raw,
				"attached_to_doctype": attached_to_doctype,
				"attached_to_name": attached_to_name,
				"attached_to_field": attached_to_field,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc
	finally:
		if owner and owner != prev_user:
			frappe.set_user(prev_user)
