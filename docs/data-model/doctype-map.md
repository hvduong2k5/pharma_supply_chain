# ERPNext Mapping and Proposed Pharma Data Model

## Reused ERPNext records

| Domain | Standard records | Demo use |
| --- | --- | --- |
| Master data | Company, Item Group, Item, UOM, UOM Conversion Detail, Warehouse, Supplier, Customer | Canonical commercial and inventory data; no duplicate Pharma records. |
| Purchase | Purchase Order, Purchase Receipt, Purchase Invoice | PO expresses demand; submitted PR increases stock; PI records liability without adding stock again when linked to PR. |
| Inventory | Batch, Serial No where needed, Stock Entry, Stock Ledger Entry | Batch/expiry tracking and Material Transfer between Quarantine and Sale warehouses. |
| Sales | Sales Invoice with Update Stock, Sales Invoice Item | Sole demo selling flow, with item, warehouse and batch selection. |
| Quality | Quality Inspection | Optional incoming inspection evidence; separate from post-receipt release workflow. |
| Traceability | Batch-Wise Balance History, Stock Ledger, serial/batch traceability reports where applicable | Source reports for stock and transaction tracing. |

## Proposed custom records

No custom DocType has been created. The following is the schema proposal for review.

```text
Item (ERPNext)
  ?? Custom fields: active ingredient, strength, dosage form, registration number,
  ?  storage condition, manufacturer reference
  ?? Batch (ERPNext) ??< Drug Recall Batch (child)

Prescription
  ?? Prescription Item (child) ??> Item
  ?? sales_invoice ??> Sales Invoice

Drug Recall
  ?? Drug Recall Batch (child) ??> Item, Batch

Pharmacy Settings (Single)
  ?? quarantine_warehouse ??> Warehouse
```

## Proposed field dictionary

### Item custom fields

| Fieldname | Label | Type | Required | Validation / purpose |
| --- | --- | --- | --- | --- |
| `pharma_active_ingredient` | Active Ingredient | Data | No | Searchable medicine attribute. |
| `pharma_strength` | Strength | Data | No | Free-text strength, e.g. `500 mg`. |
| `pharma_dosage_form` | Dosage Form | Select | No | Controlled options to be finalized before schema creation. |
| `pharma_registration_number` | Registration Number | Data | No | Unique business registration check only if required by the demo. |
| `pharma_storage_condition` | Storage Condition | Select | No | Controlled storage condition options to be finalized. |
| `pharma_manufacturer_name` | Manufacturer | Data | No | No separate Manufacturer master proposed initially. |

### Pharmacy Settings (Single)

| Fieldname | Type | Required | Default | Validation / purpose |
| --- | --- | --- | --- | --- |
| `expiry_alert_days` | Int | Yes | 90 | Must be zero or greater. |
| `quarantine_warehouse` | Link / Warehouse | Yes | None | Must belong to the configured company. |
| `sales_warehouse` | Link / Warehouse | Yes | None | Release-flow destination. |

### Prescription and child Prescription Item

| Fieldname | Type | Required | Validation / purpose |
| --- | --- | --- | --- |
| `prescription_date` | Date | Yes | Defaults to current date. |
| `patient_name` | Data | Yes | Minimum patient identifier for the demo. |
| `prescriber_name` | Data | No | Manually entered; no external integration. |
| `attachment` | Attach | No | Must remain private when uploaded. |
| `status` | Select | Yes | Draft ? Pending Verification ? Verified / Rejected / Dispensed. |
| `verified_by` | Link / User | Conditional | Required when Verified or Dispensed. |
| `verified_on` | Datetime | Conditional | Required when Verified or Dispensed. |
| `sales_invoice` | Link / Sales Invoice | Conditional | Required to mark Dispensed. |
| `items` | Table / Prescription Item | No | Prescription lines. |
| `item_code` | Link / Item | Yes | Child row; must be a stock Item. |
| `prescribed_qty` | Float | Yes | Child row; greater than zero. |
| `uom` | Link / UOM | Yes | Child row; defaults from Item. |
| `instructions` | Small Text | No | Child row dispensing note. |

### Drug Recall and child Drug Recall Batch

| Fieldname | Type | Required | Validation / purpose |
| --- | --- | --- | --- |
| `recall_reason` | Small Text | Yes | Reason/source of recall. |
| `status` | Select | Yes | Draft ? Active ? Resolved / Cancelled. |
| `approved_by` | Link / User | Conditional | Required when activated. |
| `approved_on` | Datetime | Conditional | Required when activated. |
| `batches` | Table / Drug Recall Batch | Conditional | At least one item/batch to activate. |
| `item_code` | Link / Item | Yes | Child row affected Item. |
| `batch_no` | Link / Batch | Yes | Child row batch must match Item. |

## Server-side control proposal

Sales Invoice validation will reject a submitted stock transaction when its selected Batch is expired, is located in the configured Quarantine Warehouse, or appears in an Active Drug Recall. The implementation must cover Desk and API submission, with automated tests for all three rejections.

## Open choices before schema creation

1. Allowed values for dosage form and storage condition.
2. Whether manufacturer needs a separate managed master later.
3. Whether `patient_name` alone is sufficient for demo privacy.
