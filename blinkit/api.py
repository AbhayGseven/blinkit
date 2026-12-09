# Copyright (c) 2026, gseven.in and contributors
# For license information, please see license.txt
#
# Blinkit PO Creation webhook.
# URL: https://<site>/api/method/blinkit_po_webhook_v2   (alias via hooks.py)
#
# The only check is the Api-Key HEADER, compared with "Blinkit Settings" > Api-Key.
#   - header missing         -> HTTP 401, nothing saved
#   - header does not match  -> HTTP 401, nothing saved
#   - header matches         -> body saved exactly as received, HTTP 200
#
# Every call (accepted, rejected or failed) is also recorded in "Blinkit PO Creation Logs".

import hmac
import json

import frappe


def _expected_key():
	"""Api-Key stored in the Blinkit Settings single doctype."""
	return (frappe.db.get_single_value("Blinkit Settings", "api_key") or "").strip()


def _respond(success, message, data, http_status=200):
	frappe.local.response["http_status_code"] = http_status
	frappe.local.response["success"] = success
	frappe.local.response["message"] = message
	frappe.local.response["data"] = data


def _request_headers(api_key):
	"""Headers kept on records and logs (values exactly as received; Api-Key not masked)."""
	return {
		"Content-Type": frappe.get_request_header("Content-Type") or "",
		"Api-Key": api_key,
	}


def _request_body():
	raw_body = frappe.request.get_data(as_text=True) or ""
	if not raw_body.strip():
		# form-encoded / query-string request: keep the fields as sent
		raw_body = json.dumps({k: v for k, v in (frappe.form_dict or {}).items() if k != "cmd"}, default=str)
	return raw_body


def _write_log(status, http_status, reply, api_key, raw_body, po_creation=None, error=None):
	"""Insert one Blinkit PO Creation Logs row. Never raises: logging must not break the webhook."""
	try:
		frappe.get_doc(
			{
				"doctype": "Blinkit PO Creation Logs",
				"received_at": frappe.utils.now_datetime(),
				"status": status,
				"http_status_code": http_status,
				"http_method": frappe.request.method,
				"remote_ip": frappe.local.request_ip,
				"po_creation": po_creation,
				"message": reply["message"],
				"json_header": json.dumps(_request_headers(api_key), indent=1, default=str),
				"json_body": raw_body,
				"response": json.dumps(reply, indent=1, default=str),
				"error": error,
			}
		).insert(ignore_permissions=True)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="blinkit.api: could not write PO Creation log", message=frappe.get_traceback())


def _finish(status, http_status, success, message, data, api_key, raw_body, po_creation=None, error=None):
	reply = {"success": success, "message": message, "data": data}
	_write_log(status, http_status, reply, api_key, raw_body, po_creation, error)
	return _respond(success, message, data, http_status)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def blinkit_po_webhook_v2(**kwargs):
	# ---- Api-Key: header only (header lookup is case-insensitive) ----
	api_key = (frappe.get_request_header("Api-Key") or "").strip()
	raw_body = _request_body()

	if not api_key:
		return _finish("Rejected", 401, False, "Api-Key header is missing", {"po_status": "rejected"}, api_key, raw_body)

	expected = _expected_key()
	if not expected or not hmac.compare_digest(api_key.encode(), expected.encode()):
		return _finish("Rejected", 401, False, "Invalid Api-Key", {"po_status": "rejected"}, api_key, raw_body)

	# ---- key ok: save the request body exactly as it came in ----
	reply = {"success": True, "message": "PO received successfully", "data": {"po_status": "accepted"}}
	try:
		doc = frappe.get_doc(
			{
				"doctype": "Blinkit PO Creation",
				"received_at": frappe.utils.now_datetime(),
				"http_method": frappe.request.method,
				"json_header": json.dumps(_request_headers(api_key), indent=1, default=str),
				"json_body": raw_body,
				"response": json.dumps(reply, indent=1, default=str),
			}
		)
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		tb = frappe.get_traceback()
		frappe.log_error(title="blinkit.api.blinkit_po_webhook_v2 save failed", message=tb)
		return _finish("Error", 500, False, "Could not save", {"po_status": "error"}, api_key, raw_body, error=tb)

	return _finish(
		"Accepted", 200, reply["success"], reply["message"], reply["data"], api_key, raw_body, po_creation=doc.name
	)
