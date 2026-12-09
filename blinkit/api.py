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


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])
def blinkit_po_webhook_v2(**kwargs):
	# ---- Api-Key: header only (header lookup is case-insensitive) ----
	api_key = (frappe.get_request_header("Api-Key") or "").strip()

	if not api_key:
		return _respond(False, "Api-Key header is missing", {"po_status": "rejected"}, 401)

	expected = _expected_key()
	if not expected or not hmac.compare_digest(api_key.encode(), expected.encode()):
		return _respond(False, "Invalid Api-Key", {"po_status": "rejected"}, 401)

	# ---- key ok: save the request body exactly as it came in ----
	raw_body = frappe.request.get_data(as_text=True) or ""
	if not raw_body.strip():
		# form-encoded / query-string request: keep the fields as sent
		raw_body = json.dumps({k: v for k, v in (frappe.form_dict or {}).items() if k != "cmd"}, default=str)

	# save only these headers (values exactly as received; Api-Key not masked)
	headers = {
		"Content-Type": frappe.get_request_header("Content-Type") or "",
		"Api-Key": api_key,
	}

	reply = {"success": True, "message": "PO received successfully", "data": {"po_status": "accepted"}}
	try:
		doc = frappe.get_doc(
			{
				"doctype": "Blinkit PO Creation",
				"received_at": frappe.utils.now_datetime(),
				"http_method": frappe.request.method,
				"json_header": json.dumps(headers, indent=1, default=str),
				"json_body": raw_body,
				"response": json.dumps(reply, indent=1, default=str),
			}
		)
		doc.insert(ignore_permissions=True)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="blinkit.api.blinkit_po_webhook_v2 save failed", message=frappe.get_traceback())
		return _respond(False, "Could not save", {"po_status": "error"}, 500)

	return _respond(reply["success"], reply["message"], reply["data"])
