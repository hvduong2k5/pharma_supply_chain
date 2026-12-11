"""Deterministic interaction engine core (#63): approved rules -> findings.

Scope guardrail: this module only looks up governed rules and builds
findings from already-confirmed ingredients/items. It is deliberately not
wired into prescription scan, inventory availability or sales gating yet;
that wiring waits for #48 (matching/inventory) and #49 (finding workflow
and pharmacist decision gates, #64/#65).

Fail-closed semantics: the absence of a finding never means a combination
is safe. Pairs without an approved rule are reported as coverage gaps, and
items without a complete approved mapping make the assessment incomplete.
Rule lookup is exact-pair only via the approved-rule accessor; group/class
rules have no schema representation yet and are not approximated here.
"""

from collections.abc import Iterable
from itertools import combinations

from pharma_supply_chain.clinical_data import get_item_ingredients
from pharma_supply_chain.interaction_rules import get_effective_rules

SEVERITY_RANK = {"Contraindicated": 0, "Major": 1, "Moderate": 2, "Minor": 3}


def collect_confirmed_ingredients(item_codes: Iterable[str]):
	"""Return ({item: sorted ingredient docnames}, [gap dicts]) for confirmed items.

	An item is confirmed only when its complete approved mapping exists
	(see clinical_data.get_item_ingredients with approved_only=True);
	anything else is reported as a gap, never partially trusted.
	"""
	confirmed = {}
	gaps = []
	seen = set()
	for raw_code in item_codes or []:
		code = str(raw_code or "").strip()
		if not code or code in seen:
			continue
		seen.add(code)
		rows = get_item_ingredients(code, approved_only=True)
		if rows:
			confirmed[code] = sorted({row.ingredient for row in rows})
		else:
			gaps.append({"item": code, "reason": "no_complete_approved_mapping"})
	return confirmed, gaps


def _finding_from_rule(rule):
	pair = sorted((rule["ingredient_a"], rule["ingredient_b"]))
	evidence = [
		{
			"name": doc.get("name"),
			"title": doc.get("title"),
			"citation": doc.get("citation"),
			"source": doc.get("source"),
			"source_version": doc.get("source_version"),
		}
		for doc in rule.get("evidence_details") or []
	]
	return {
		"ingredient_a": pair[0],
		"ingredient_b": pair[1],
		"rule": rule.get("name"),
		"severity": rule.get("severity"),
		"recommendation": rule.get("recommendation"),
		"source": rule.get("source"),
		"source_version": rule.get("source_version"),
		"effective_from": str(rule.get("effective_from") or ""),
		"effective_to": str(rule.get("effective_to") or ""),
		"evidence": evidence,
		# Classification by severity only; the deferred sales-gate wiring
		# (#49) applies Pharmacy Settings before blocking any sale.
		"blocks_sale_by_severity": rule.get("severity") == "Contraindicated",
	}


def evaluate_ingredients(ingredients: Iterable[str], on_date=None) -> dict:
	"""Build deduplicated findings for every pair of confirmed ingredients."""
	unique = sorted({str(i).strip() for i in ingredients or [] if str(i or "").strip()})
	pairs = list(combinations(unique, 2))
	findings_by_key = {}
	if len(unique) >= 2:
		for rule in get_effective_rules(ingredients=set(unique), on_date=on_date):
			finding = _finding_from_rule(rule)
			key = (finding["ingredient_a"], finding["ingredient_b"], finding["rule"])
			findings_by_key.setdefault(key, finding)
	findings = sorted(
		findings_by_key.values(),
		key=lambda f: (
			SEVERITY_RANK.get(f["severity"], 4),
			f["ingredient_a"],
			f["ingredient_b"],
			f["rule"] or "",
		),
	)
	pairs_with_rules = len({(f["ingredient_a"], f["ingredient_b"]) for f in findings})
	if len(unique) < 2:
		conclusion = "insufficient_ingredients"
	elif findings:
		conclusion = "findings_present"
	else:
		conclusion = "no_findings_in_approved_rules"
	return {
		"ingredients": unique,
		"pairs_checked": len(pairs),
		"pairs_with_rules": pairs_with_rules,
		"pairs_without_approved_rule": len(pairs) - pairs_with_rules,
		"findings": findings,
		"has_contraindicated": any(f["severity"] == "Contraindicated" for f in findings),
		"conclusion": conclusion,
	}


def evaluate_items(item_codes: Iterable[str], on_date=None) -> dict:
	"""Evaluate interactions for confirmed Items; unmapped items stay Not Assessed."""
	confirmed, gaps = collect_confirmed_ingredients(list(item_codes or []))
	all_ingredients = {ingredient for ingredients in confirmed.values() for ingredient in ingredients}
	result = evaluate_ingredients(all_ingredients, on_date=on_date)
	result["items"] = confirmed
	result["unmapped_items"] = gaps
	result["complete"] = not gaps and result["conclusion"] != "insufficient_ingredients"
	result["assessment_status"] = "Assessed" if result["complete"] else "Not Assessed"
	return result
