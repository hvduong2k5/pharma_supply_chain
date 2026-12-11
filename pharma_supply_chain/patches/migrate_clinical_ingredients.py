def execute():
	from pharma_supply_chain.clinical_data import migrate_legacy_ingredients

	migrate_legacy_ingredients()
