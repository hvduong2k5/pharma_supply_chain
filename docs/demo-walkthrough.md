# Pharma Supply Chain Desk demo

Open http://pharma.localhost:8100/desk and select Pharma Supply Chain. The Pharma Overview workspace links to stock, procurement, prescriptions, sales, quality and reports. Desk applies the signed-in user's permissions.

## Walkthrough

1. Open Purchase Order PUR-ORD-2026-00002 and Purchase Receipt MAT-PRE-2026-00002. The receipt brings 24 units of PHARMA-FLOW-01 into Demo Quarantine - DPV.
2. Open Purchase Invoice ACC-PINV-2026-00002 for the supplier liability.
3. Open Pharma Batch Release REL-00001. Its transfer MAT-STE-2026-00001 moves the inspected quantity into Stores - DPV.
4. Open Prescription RX-2026-00002 and the linked invoice ACC-SINV-2026-00002. Three stock units were sold. A prescription-linked sale uses matching item quantities and units.
5. Open credit note ACC-SINV-2026-00003. One unit returned to the quarantine warehouse.
6. Open Drug Recall RECALL-00002. Its submitted batch remains recalled across both warehouses. Pharma Batch Balance shows 21 units in Stores and one in quarantine. Use the near-expiry filter for lots with positive stock within the Pharmacy Settings threshold.
7. For a separate sale example use the released lot PHARMA-DEMO-LOT-02. Its starting balance after the original sale is 98 units. The fictional RX-2026-00001 remains available for verification.

## Operational notes

The example lives on the MariaDB demo site only. The release and recall documents use Stock Manager approval. The daily near-expiry job creates an open ToDo per stock manager and batch. The demo uses Sales Invoice with Update Stock. POS closing and OCR are outside scope. Automated acceptance and backup restore exercises were deferred.
