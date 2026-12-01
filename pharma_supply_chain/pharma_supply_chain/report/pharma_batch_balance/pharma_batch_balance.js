frappe.query_reports["Pharma Batch Balance"] = {
    filters: [
        {fieldname: "near_expiry", label: __("Near expiry only"), fieldtype: "Check"},
        {fieldname: "status", label: __("Quality Status"), fieldtype: "Select", options: "\nQuarantine\nReleased\nHold\nRecalled"}
    ]
};
