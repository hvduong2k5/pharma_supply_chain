# Demo implementation decisions

The project owner authorized implementation of all phases and delegated remaining choices on 2026-12-01. These are design decisions, not evidence of completed features.

- Dosage forms: Tablet, Capsule, Syrup, Injection, Cream, Ointment, Drops, Other.
- Storage conditions: Ambient, Cool (15-25 C), Refrigerated (2-8 C), Frozen, Protect from Light. Product-specific storage instructions still apply.
- Prescription uses patient name and a private attachment. Use fictional demo data only.
- Manufacturer is a text field for the demo; no independent manufacturer master initially.
- The approved selling path is Sales Invoice with Update Stock. Expiry alerts default to 90 days.

Implementation and testing are outstanding. ERPNext v16 stores batch selections in Serial and Batch Bundle entries; controls must cover both bundle and direct batch selection paths. Warehouse-based quarantine alone does not prove a batch was approved for release.
