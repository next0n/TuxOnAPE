#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Validate and render architecture traceability from one fragment graph."""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote

from page_ids import PAGE_IDS


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "docs/traceability.json"
FRAGMENT_RELATIONS = ("allocated_to", "decomposed_to", "verified_by", "exercised_by")
RELATIONS = FRAGMENT_RELATIONS + ("implemented_by", "requires", "constrained_by")
DEPENDENCY_CLASSIFICATIONS = {
	"external-framework",
	"external-interface",
	"external-subsystem",
}
ARCHITECTURE = ROOT / "docs/architecture"
EXTERNAL_DEPENDENCY_MARKER = "<!-- external-dependency-index -->"
PROJECT_DEPENDENCY_MARKER = "<!-- project-dependency-index -->"
PROJECT_DEPENDENCY_START = "<!-- project-dependency-index:start -->"
PROJECT_DEPENDENCY_END = "<!-- project-dependency-index:end -->"
INTERFACE_MARKER = "<!-- interface-index -->"
INTERFACE_START = "<!-- interface-index:start -->"
INTERFACE_END = "<!-- interface-index:end -->"
SYSTEM_INTERFACE_MARKER = "<!-- system-interface-index -->"
SYSTEM_INTERFACE_START = "<!-- system-interface-index:start -->"
SYSTEM_INTERFACE_END = "<!-- system-interface-index:end -->"
INTERACTION_INDEX_MARKER = "<!-- interaction-interface-index -->"
HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^]]+\]\(([^)]+)\)")
GENERATED_FUNCTION_REFERENCES = {
	"group__ape__service__functions.html": "ape_service_functions",
	"group__ape__kmd__functions.html": "ape_kmd_functions",
	"group__guest__boot__monitor__functions.html":
		"guest_boot_monitor_functions",
}
DYNAMIC_CONTRACT = re.compile(
	r"<!--\s*dynamic-contract:\s*(table|policy|invariants)\s*-->")
SEQUENCE_INTERACTION = re.compile(r"<i>([^<]+) — ([^<]+)</i>")
DIAGRAM_REFERENCE = re.compile(
	r"(Ref): ([^<\n]+)")


def fail(message):
	print(f"traceability: {message}", file=sys.stderr)
	raise SystemExit(1)


def anchor_for(title):
	"""Return the GitHub-style base anchor for a Markdown heading."""
	anchor = re.sub(r"<[^>]+>", "", title.strip().lower())
	anchor = re.sub(r"[^\w\- ]", "", anchor, flags=re.UNICODE)
	return anchor.replace(" ", "-")


def headings(path):
	"""Return heading anchors and their levels, including duplicate suffixes."""
	result = []
	counts = defaultdict(int)
	for number, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
		match = HEADING.match(line)
		if not match:
			continue
		base = anchor_for(match.group(2))
		index = counts[base]
		counts[base] += 1
		result.append((base if index == 0 else f"{base}-{index}",
		               len(match.group(1)), number))
	return result


def interface_document(interface, elements):
	"""Return the document that owns an interface's stable anchor."""
	if interface["kind"] == "system":
		return "docs/architecture/system.md"
	return elements[interface["provider"]]["document"]


def required_interface_ids(fragment):
	"""Read interface identities without treating definition shortcuts as edges."""
	return [item if isinstance(item, str) else item["interface"]
		for item in fragment.get("requires", []) if not is_feature_requirement(item)]


def is_feature_requirement(requirement):
	"""Distinguish explicit feature dependencies from interface consumption."""
	return isinstance(requirement, dict) and "feature" in requirement


def required_feature_ids(fragment):
	"""Return feature dependencies without turning them into decomposition."""
	return [item["feature"] for item in fragment.get("requires", [])
		if is_feature_requirement(item)]


def resolve_feature_requirement(requirement, fragments):
	"""Validate one unambiguous dependency on an architectural feature."""
	if not isinstance(requirement, dict) or set(requirement) != {"feature"}:
		raise ValueError('feature dependencies must contain only a feature ID')
	identifier = requirement['feature']
	if not isinstance(identifier, str) or identifier not in fragments:
		raise ValueError(f'unknown required feature {identifier!r}')
	if not fragments[identifier].get('location', {}).get('document', '').startswith('docs/architecture/'):
		raise ValueError('feature dependencies must target architectural features')
	return identifier


def resolve_requirement(requirement, interfaces):
	"""Resolve optional selectors against provider-owned definitions."""
	if isinstance(requirement, str):
		identifier, selectors = requirement, []
	elif isinstance(requirement, dict) and not set(requirement) - {"interface", "definitions", "sections"}:
		identifier = requirement.get("interface")
		if not ({'definitions', 'sections'} & set(requirement)):
			raise ValueError('dependency shortcuts require definitions or sections')
		for field in ('definitions', 'sections'):
			if field not in requirement:
				continue
			values = requirement[field]
			if (not isinstance(values, list) or not values or
					any(not isinstance(item, str) for item in values) or
					len(values) != len(set(values))):
				raise ValueError(f'{field} selectors must be a nonempty unique string list')
		selectors = requirement.get("definitions", [])
	else:
		raise ValueError("requires entries must be interface IDs or dependency-shortcut objects")
	if not isinstance(identifier, str) or identifier not in interfaces:
		raise ValueError(f"unknown required interface {identifier!r}")
	definitions = []
	for selector in selectors:
		matches = [definition for definition in interfaces[identifier].get("defined_by", [])
			if definition.get("doxygen_ref", definition.get("anchor")) == selector]
		if len(matches) != 1:
			raise ValueError(f"{identifier} has no unique definition {selector!r}")
		definitions.append(matches[0])
	return identifier, definitions


def provider_section_shortcuts(requirement, interfaces, elements, fragments):
	"""Select provider behavior or contract sections, never internal functions."""
	if isinstance(requirement, str) or is_feature_requirement(requirement):
		return []
	identifier, _definitions = resolve_requirement(requirement, interfaces)
	if not requirement.get('sections'):
		return []
	interface = interfaces[identifier]
	if interface['kind'] != 'project':
		raise ValueError('section shortcuts require a project interface')
	provider = interface_document(interface, elements)
	available = {}
	for feature in interface.get('realized_by', []):
		if feature not in fragments:
			raise ValueError(f'missing provider realization {feature!r}')
		fragment = fragments[feature]
		if fragment['location']['document'] != provider:
			continue
		location = fragment['location']
		available.setdefault(feature, set()).add((provider, location['anchor'], fragment['name']))
	for definition in interface.get('defined_by', []):
		if definition.get('document') == provider and definition.get('anchor'):
			label = elements[interface['provider']]['name'] + ' — ' + definition['label']
			available.setdefault(definition['anchor'], set()).add(
				(provider, definition['anchor'], label))
	result = []
	for section in requirement['sections']:
		matches = available.get(section, set())
		if len(matches) != 1:
			raise ValueError(f'{identifier} has no unique provider section {section!r}')
		document, anchor, label = next(iter(matches))
		result.append(({'document': document, 'anchor': anchor}, label))
	return result


def provider_section_users(fragments, interfaces, elements):
	"""Derive section-level reverse dependencies from the same selections."""
	users = defaultdict(list)
	for identifier, fragment in fragments.items():
		for requirement in fragment.get('requires', []):
			for location, _label in provider_section_shortcuts(
					requirement, interfaces, elements, fragments):
				users[(location['document'], location['anchor'])].append(identifier)
	return {key: list(dict.fromkeys(value)) for key, value in users.items()}


def load_graph():
	"""Load and validate the normalized fragment graph."""
	data = json.loads(MANIFEST.read_text(encoding="utf-8"))
	if data.get("schema_version") != 12:
		fail("unsupported schema_version")
	fragments = data.get("fragments")
	targets = data.get("implementation_targets", {})
	elements = data.get("elements", {})
	interfaces = data.get("interfaces", {})
	hardware_references = data.get("hardware_references", {})
	hardware_contracts = data.get("hardware_contracts", {})
	interaction_mechanisms = data.get("interaction_mechanisms", {})
	if not isinstance(fragments, dict) or not fragments:
		fail("fragments must be a non-empty object")
	if not isinstance(elements, dict) or not elements:
		fail("elements must be a non-empty object")
	if not isinstance(interfaces, dict) or not interfaces:
		fail("interfaces must be a non-empty object")
	if not isinstance(hardware_references, dict) or not hardware_references:
		fail("hardware_references must be a non-empty object")
	if not isinstance(hardware_contracts, dict) or not hardware_contracts:
		fail("hardware_contracts must be a non-empty object")
	if not isinstance(interaction_mechanisms, dict) or not interaction_mechanisms:
		fail("interaction_mechanisms must be a non-empty object")
	for identifier, label in hardware_references.items():
		if (not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", identifier) or
		    not isinstance(label, str) or not label):
			fail(f"invalid hardware reference {identifier!r}")

	for identifier, element in elements.items():
		if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", identifier):
			fail(f"invalid element id {identifier!r}")
		for field in ("name", "kind", "document", "anchor"):
			if not isinstance(element.get(field), str) or not element[field]:
				fail(f"element {identifier} lacks {field}")
		if element["kind"] not in {"project", "external"}:
			fail(f"element {identifier} has invalid kind")
		path = ROOT / element["document"]
		if not path.is_file() or element["anchor"] not in {
				item[0] for item in headings(path)}:
			fail(f"element {identifier} has an invalid location")
		for requirement in element.get("requires", []):
			if (not isinstance(requirement, dict) or
			    not isinstance(requirement.get("purpose"), str) or
			    not requirement.get("purpose") or
			    not isinstance(requirement.get("interfaces"), list) or
			    not requirement["interfaces"]):
				fail(f"element {identifier} has invalid requirements")
			if len(requirement["interfaces"]) != len(set(requirement["interfaces"])):
				fail(f"element {identifier} has duplicate required interfaces")

	interface_anchors = set()
	for identifier, interface in interfaces.items():
		if not re.fullmatch(r"interface\.[a-z0-9][a-z0-9.-]*", identifier):
			fail(f"invalid interface id {identifier!r}")
		for field in ("name", "kind", "anchor", "purpose"):
			if not isinstance(interface.get(field), str) or not interface[field]:
				fail(f"interface {identifier} lacks {field}")
		if interface["kind"] not in {"project", "external", "system"}:
			fail(f"interface {identifier} has invalid kind")
		if "decomposed_to" in interface:
			fail(f"interface {identifier} must use realized_by, not decomposition")
		if (interface["kind"] != "external" and
		    not re.fullmatch(r"interface-[a-z0-9][a-z0-9-]*", interface["anchor"])):
			fail(f"interface {identifier} has an invalid generated anchor")
		if interface["kind"] == "system":
			if interface.get("provider") is not None or not interface.get("endpoints"):
				fail(f"system interface {identifier} has invalid ownership")
		else:
			provider = interface.get("provider")
			if provider not in elements:
				fail(f"interface {identifier} has unknown provider {provider}")
			if interface["kind"] != elements[provider]["kind"]:
				fail(f"interface {identifier} kind differs from its provider")
		key = (interface_document(interface, elements), interface["anchor"])
		if key in interface_anchors:
			fail(f"interface {identifier} reuses {key[0]}#{key[1]}")
		interface_anchors.add(key)
		for relation in ("realized_by", "defined_by"):
			values = interface.get(relation, [])
			if not isinstance(values, list) or len(values) != len(set(
				json.dumps(value, sort_keys=True) for value in values)):
				fail(f"interface {identifier} has invalid {relation}")
		if interface.get("classification") not in DEPENDENCY_CLASSIFICATIONS | {None}:
			fail(f"interface {identifier} has invalid classification")
		if ("diagram_term" in interface and
		    (not isinstance(interface["diagram_term"], str) or
		     not interface["diagram_term"])):
			fail(f"interface {identifier} has invalid diagram_term")
		diagram_terms = interface.get("diagram_terms")
		if diagram_terms is not None and (not isinstance(diagram_terms, list) or
		    not diagram_terms or any(not isinstance(term, str) or not term
		                             for term in diagram_terms)):
			fail(f"interface {identifier} has invalid diagram_terms")
		if interface["kind"] == "system":
			if not interface.get("realized_by"):
				fail(f"system interface {identifier} lacks traceability")
		elif interface.get("consumers") and not (
				interface.get("realized_by") or interface.get("defined_by")):
			fail(f"interface {identifier} lacks realization links")
		path = ROOT / interface_document(interface, elements)
		if (interface["kind"] == "external" and not interface.get("consumers") and
		    interface["anchor"] not in {item[0] for item in headings(path)}):
			fail(f"external interface {identifier} names a missing anchor")

	contract_locations = set()
	for identifier, contract in hardware_contracts.items():
		if not re.fullmatch(r"hardware\.[a-z0-9][a-z0-9.-]*", identifier):
			fail(f"invalid hardware contract id {identifier!r}")
		for field in ("name", "owner", "document", "anchor", "view"):
			if not isinstance(contract.get(field), str) or not contract[field]:
				fail(f"hardware contract {identifier} lacks {field}")
		if contract["view"] not in {"contract", "sequence"}:
			fail(f"hardware contract {identifier} has invalid view")
		references = contract.get("references")
		if (not isinstance(references, list) or not references or
		    len(references) != len(set(references))):
			fail(f"hardware contract {identifier} has invalid references")
		for reference in references:
			if reference not in hardware_references:
				fail(f"hardware contract {identifier} has unknown reference "
				     f"{reference}")
		owner = contract["owner"]
		if owner not in elements or elements[owner]["kind"] != "project":
			fail(f"hardware contract {identifier} has invalid owner")
		if contract["document"] != elements[owner]["document"]:
			fail(f"hardware contract {identifier} is outside its owner document")
		path = ROOT / contract["document"]
		if (not path.is_file() or contract["anchor"] not in
				{item[0] for item in headings(path)}):
			fail(f"hardware contract {identifier} has an invalid location")
		key = (contract["document"], contract["anchor"])
		if key in contract_locations:
			fail(f"hardware contract {identifier} reuses {key[0]}#{key[1]}")
		contract_locations.add(key)

	interaction_terms = {}
	for identifier, mechanism in interaction_mechanisms.items():
		if not re.fullmatch(r"mechanism\.[a-z0-9][a-z0-9.-]*", identifier):
			fail(f"invalid interaction mechanism id {identifier!r}")
		terms = mechanism.get("terms")
		if (not isinstance(terms, list) or not terms or
		    any(not isinstance(term, str) or not term for term in terms)):
			fail(f"interaction mechanism {identifier} has invalid terms")
		if not isinstance(mechanism.get("purpose"), str) or not mechanism["purpose"]:
			fail(f"interaction mechanism {identifier} lacks purpose")
		definition = mechanism.get("definition")
		if not isinstance(definition, dict):
			fail(f"interaction mechanism {identifier} lacks definition")
		definition_types = [field for field in
		                    ("interface", "hardware_contract", "document")
		                    if field in definition]
		if len(definition_types) != 1:
			fail(f"interaction mechanism {identifier} has ambiguous definition")
		if "interface" in definition and definition["interface"] not in interfaces:
			fail(f"interaction mechanism {identifier} names unknown interface")
		if ("hardware_contract" in definition and
		    definition["hardware_contract"] not in hardware_contracts):
			fail(f"interaction mechanism {identifier} names unknown hardware contract")
		if "document" in definition:
			for field in ("document", "anchor", "label"):
				if not isinstance(definition.get(field), str) or not definition[field]:
					fail(f"interaction mechanism {identifier} lacks definition {field}")
			path = ROOT / definition["document"]
			if (not path.is_file() or definition["anchor"] not in
			    {item[0] for item in headings(path)}):
				fail(f"interaction mechanism {identifier} has invalid definition")
		for term in terms:
			if term in interaction_terms:
				fail(f"interaction term {term!r} is owned by both {identifier} and "
				     f"{interaction_terms[term]}")
			interaction_terms[term] = identifier

	used_terms = set()
	for path in sorted(ARCHITECTURE.glob("*.md")):
		for match in SEQUENCE_INTERACTION.finditer(
				path.read_text(encoding="utf-8")):
			used_terms.add(match.group(1))
	unknown_terms = sorted(used_terms - set(interaction_terms))
	unused_terms = sorted(set(interaction_terms) - used_terms)
	if unknown_terms:
		fail(f"sequence diagrams use undefined mechanisms: {unknown_terms}")
	if unused_terms:
		fail(f"interaction catalogue has unused terms: {unused_terms}")

	locations = {}
	for identifier, fragment in fragments.items():
		if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", identifier):
			fail(f"invalid fragment id {identifier!r}")
		if not fragment.get("name"):
			fail(f"fragment {identifier} lacks a name")
		location = fragment.get("location", {})
		document = location.get("document")
		anchor = location.get("anchor")
		path = ROOT / document if document else None
		if not document or not anchor or not path.is_file():
			fail(f"fragment {identifier} has an invalid location")
		try:
			path.resolve().relative_to(ROOT)
		except ValueError:
			fail(f"fragment {identifier} location escapes the repository")
		available = {item[0] for item in headings(path)}
		if anchor not in available:
			fail(f"fragment {identifier} names missing anchor {document}#{anchor}")
		key = (document, anchor)
		if key in locations:
			fail(f"fragments {locations[key]} and {identifier} share a location")
		locations[key] = identifier
		for relation in RELATIONS:
			values = fragment.get(relation, [])
			if not isinstance(values, list):
				fail(f"fragment {identifier} has invalid {relation}")
			if relation == "requires":
				try:
					resolved = []
					for value in values:
						if is_feature_requirement(value):
							if not document.startswith('docs/architecture/'):
								raise ValueError('only architectural features may require features')
							resolved.append(resolve_feature_requirement(value, fragments))
						else:
							provider_section_shortcuts(value, interfaces, elements, fragments)
							resolved.append(resolve_requirement(value, interfaces)[0])
					values = resolved
				except ValueError as error:
					fail(f"fragment {identifier}: {error}")
			if any(not isinstance(value, str) for value in values) or len(values) != len(set(values)):
				fail(f"fragment {identifier} has invalid or duplicate {relation}")
			for target in values:
				if relation == "implemented_by":
					known = target in targets
				elif relation == "requires":
					known = target in interfaces or target in fragments
				elif relation == "constrained_by":
					known = target in hardware_contracts
				else:
					known = target in fragments
				if not known:
					fail(f"fragment {identifier} has unknown {relation} target {target}")
				if (relation == "requires" and target in interfaces and
						interfaces[target]["kind"] == "system"):
					fail(f"fragment {identifier} cannot require a system interface")

		if fragment.get("allocated_to") and fragment.get("decomposed_to"):
			fail(f"fragment {identifier} cannot both allocate and decompose downstream")

	for identifier, target in targets.items():
		if not identifier.startswith("implementation.") or not target.get("name"):
			fail(f"invalid implementation target {identifier}")

	for identifier, fragment in fragments.items():
		if identifier.startswith("verification."):
			document = fragment["location"]["document"]
			expected_suite = {
				"docs/verification/components.md": "component",
				"docs/verification/system.md": "system",
			}.get(document)
			if expected_suite is None:
				fail(f"verification fragment {identifier} is outside a verification design")
			if not (fragment.get("implemented_by") or fragment.get("decomposed_to")):
				fail(f"verification fragment {identifier} has no implementation or decomposition")
			validate_verification_execution(identifier, fragment.get("execution"))
			if fragment["execution"]["suite"] != expected_suite:
				fail(f"verification fragment {identifier} must use the "
				     f"{expected_suite} suite")
		for target in fragment.get("verified_by", []):
			target_document = fragments[target]["location"]["document"]
			if identifier.startswith("system."):
				expected = "docs/verification/system.md"
			else:
				expected = "docs/verification/components.md"
			if target_document != expected:
				fail(f"{identifier} verification must be located in {expected}")

		for target in fragment.get("exercised_by", []):
			document = fragment["location"]["document"]
			if (identifier.startswith("system.") or
					not document.startswith("docs/architecture/") or
					not target.startswith("verification.") or
					fragments[target]["location"]["document"] != "docs/verification/system.md"):
				fail(f"{identifier} exercised_by must link component architecture to system verification")

	for element_id, element in elements.items():
		for requirement in element.get("requires", []):
			for target in requirement["interfaces"]:
				if target not in interfaces:
					fail(f"element {element_id} requires unknown interface {target}")

	for identifier, interface in interfaces.items():
		if interface["kind"] == "project" and not interface.get("realized_by"):
			fail(f"project interface {identifier} lacks provider behavior or contract realization")
		for target in interface.get("realized_by", []):
			if target not in fragments:
				fail(f"interface {identifier} has unknown realized_by target {target}")
			if (interface["kind"] != "system" and
			    fragments[target]["location"]["document"] !=
			    elements[interface["provider"]]["document"]):
				fail(f"interface {identifier} is realized outside its provider")
			if (interface["kind"] == "system" and
			    fragments[target]["location"]["document"] != "docs/architecture/system.md"):
				fail(f"system interface {identifier} is realized outside system architecture")
		for target in interface.get("defined_by", []):
			if not isinstance(target, dict):
				fail(f"interface {identifier} has invalid defined_by target")
			if "doxygen_ref" in target or "source" in target:
				doxygen_ref = target.get("doxygen_ref")
				source = target.get("source")
				label = target.get("label")
				path = ROOT / source if source else None
				if (not isinstance(doxygen_ref, str) or
				    not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", doxygen_ref) or
				    not isinstance(source, str) or not path.is_file() or
				    not isinstance(label, str) or not label):
					fail(f"interface {identifier} has invalid Doxygen definition")
				try:
					path.resolve().relative_to(ROOT)
				except ValueError:
					fail(f"interface {identifier} definition escapes the repository")
				if doxygen_ref not in path.read_text(encoding="utf-8"):
					fail(f"interface {identifier} definition lacks {doxygen_ref}")
				continue
			document = target.get("document")
			anchor = target.get("anchor")
			label = target.get("label")
			path = ROOT / document if document else None
			if not document or not anchor or not label or not path.is_file():
				fail(f"interface {identifier} has invalid defined_by target")
			if anchor not in {item[0] for item in headings(path)}:
				fail(f"interface {identifier} names missing definition "
				     f"{document}#{anchor}")
	# Internal system features need not expose an interface at the overall
	# project boundary. Each declared system interface still requires valid
	# realization links, checked above.
	used_contracts = {
		target
		for fragment in fragments.values()
		for target in fragment.get("constrained_by", [])
	}
	for identifier in hardware_contracts:
		if identifier not in used_contracts:
			fail(f"hardware contract {identifier} is not used by a feature")

	check_cycles(fragments)
	check_cycles(fragments, dependencies=True)
	validate_dynamic_coverage(fragments, interfaces)
	validate_hardware_contract_coverage(hardware_contracts)
	contract_implementations = {}
	for identifier, contract in hardware_contracts.items():
		implementation = contract.get("implemented_by", [])
		if (not isinstance(implementation, list)
				or any(not isinstance(target, str) or target not in targets
				       for target in implementation)
				or len(implementation) != len(set(implementation))):
			fail(f"hardware contract {identifier} has invalid implementation targets")
		if implementation:
			contract_implementations[identifier] = {
				"location": contract, "implemented_by": implementation,
			}
	validate_implementation_links({**fragments, **contract_implementations}, targets)
	return (elements, interfaces, hardware_references, hardware_contracts,
	        interaction_mechanisms, fragments, targets)


def validate_verification_execution(identifier, execution):
	"""Validate the executable or manual evidence definition for a test design."""
	if not isinstance(execution, dict):
		fail(f"verification fragment {identifier} lacks execution metadata")
	allowed = {"mode", "suite", "hardware", "default", "command", "build_targets"}
	unknown = set(execution) - allowed
	if unknown:
		fail(f"verification fragment {identifier} has unknown execution fields: "
		     f"{', '.join(sorted(unknown))}")
	mode = execution.get("mode")
	if mode not in {"automated", "manual"}:
		fail(f"verification fragment {identifier} has invalid execution mode")
	if execution.get("suite") not in {"component", "system"}:
		fail(f"verification fragment {identifier} has invalid execution suite")
	if not isinstance(execution.get("hardware"), bool):
		fail(f"verification fragment {identifier} lacks a hardware boolean")
	if not isinstance(execution.get("default", True), bool):
		fail(f"verification fragment {identifier} has an invalid default selector")
	command = execution.get("command")
	build_targets = execution.get('build_targets', [])
	if (not isinstance(build_targets, list) or
			any(not isinstance(target, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', target)
			    for target in build_targets) or len(set(build_targets)) != len(build_targets)):
		fail(f'verification fragment {identifier} has invalid build targets')
	if execution['hardware'] and not build_targets:
		fail(f'hardware verification fragment {identifier} lacks build targets')
	if any(target in {'clean', 'distclean'} or target.startswith('clean-') or
	       target.endswith(('-clean', '-distclean')) for target in build_targets):
		fail(f'verification fragment {identifier} selects destructive preparation')
	if mode == "automated":
		if (not isinstance(command, list) or not command or
		    any(not isinstance(item, str) or not item for item in command)):
			fail(f"automated verification fragment {identifier} has invalid command")
		for item in command:
			if "/" not in item or item.startswith("-"):
				continue
			path = (ROOT / item).resolve()
			try:
				path.relative_to(ROOT)
			except ValueError:
				fail(f"verification fragment {identifier} command escapes the "
				     "repository: {item}")
			if not path.is_file():
				fail(f"verification fragment {identifier} names missing command "
				     f"target: {item}")
	elif command is not None:
		fail(f"manual verification fragment {identifier} must not define a command")


def check_cycles(fragments, dependencies=False):
	"""Check dependencies separately from ownership and decomposition."""
	edges = {key: (required_feature_ids(value) if dependencies else
	              value.get("allocated_to", []) + value.get("decomposed_to", []))
	         for key, value in fragments.items()}
	active = set()
	complete = set()

	def visit(identifier):
		if identifier in active:
			kind = 'feature dependency' if dependencies else 'allocation/decomposition'
			fail(f"{kind} cycle at {identifier}")
		if identifier in complete:
			return
		active.add(identifier)
		for target in edges[identifier]:
			visit(target)
		active.remove(identifier)
		complete.add(identifier)

	for identifier in fragments:
		visit(identifier)


def validate_dynamic_coverage(fragments, interfaces):
	"""Require traceable dynamic features and an appropriate behavioral view."""
	locations = {
		(fragment["location"]["document"], fragment["location"]["anchor"]): identifier
		for identifier, fragment in fragments.items()
	}
	for path in sorted(ARCHITECTURE.glob("*.md")):
		document = path.relative_to(ROOT).as_posix()
		lines = path.read_text(encoding="utf-8").splitlines()
		section = None
		counts = defaultdict(int)
		features = []
		group = None
		seen_groups = set()
		for number, line in enumerate(lines):
			match = HEADING.match(line)
			if not match:
				continue
			level = len(match.group(1))
			if level == 2:
				section = match.group(2)
				group = None
			base = anchor_for(match.group(2))
			count = counts[base]
			counts[base] += 1
			anchor = base if count == 0 else f"{base}-{count}"
			if section != "Dynamic architecture":
				continue
			if level == 3 and match.group(2) in (
					"Interface-realizing features", "Supporting features"):
				group = match.group(2)
				if group in seen_groups or (group == "Interface-realizing features"
				                            and "Supporting features" in seen_groups):
					fail(f"{document} must group interface-realizing features before supporting features")
				seen_groups.add(group)
				continue
			if level == (4 if group else 3):
				features.append((number, anchor, level, group))
		for number, anchor, level, group in features:
			if not group:
				fail(f"dynamic feature {document}#{anchor} lacks a feature-group heading")
			identifier = locations.get((document, anchor))
			if not identifier:
				fail(f"dynamic feature {document}#{anchor} has no fragment")
			if group:
				realizes = any(identifier in interface.get("realized_by", [])
				               for interface in interfaces.values())
				expected = "Interface-realizing features" if realizes else "Supporting features"
				if group != expected:
					fail(f"dynamic feature {identifier} belongs under {expected}")
			end = len(lines)
			for candidate in range(number + 1, len(lines)):
				match = HEADING.match(lines[candidate])
				if match and len(match.group(1)) <= level:
					end = candidate
					break
			body = "\n".join(lines[number + 1:end])
			diagram_references(identifier, body, fragments)
			if "```mermaid" not in body and not DYNAMIC_CONTRACT.search(body):
				fail(f"dynamic feature {document}#{anchor} lacks a Mermaid view "
				     "or explicit non-temporal contract marker")
			for target in required_interface_ids(fragments[identifier]):
				interface = interfaces[target]
				if interface["kind"] != "external":
					continue
				terms = interface.get("diagram_terms", [
					interface.get("diagram_term", interface["name"])])
				if not any(term in body for term in terms):
					fail(f"dynamic feature {document}#{anchor} does not name "
					     f"an external interface term from {terms!r}")
			if identifier.startswith("system."):
				fragment = fragments[identifier]
				if not (fragment.get("allocated_to") or fragment.get("decomposed_to")):
					fail(f"system fragment {identifier} lacks a downstream relation")
				if not fragment.get("verified_by"):
					fail(f"system fragment {identifier} lacks verification")


def validate_hardware_contract_coverage(hardware_contracts):
	"""Require temporal HSI contracts to include a hardware sequence view."""
	for identifier, contract in hardware_contracts.items():
		if contract["view"] != "sequence":
			continue
		path = ROOT / contract["document"]
		lines = path.read_text(encoding="utf-8").splitlines()
		matches = {
			anchor: (number, level)
			for anchor, level, number in headings(path)
		}
		if contract["anchor"] not in matches:
			fail(f"hardware contract {identifier} lacks its heading")
		number, level = matches[contract["anchor"]]
		end = len(lines)
		for candidate in range(number + 1, len(lines)):
			match = HEADING.match(lines[candidate])
			if match and len(match.group(1)) <= level:
				end = candidate
				break
		body = "\n".join(lines[number + 1:end])
		if "```mermaid\nsequenceDiagram" not in body:
			fail(f"hardware contract {identifier} lacks a sequence diagram")


def validate_implementation_links(fragments, targets):
	"""Validate local Markdown links moved from documents into the manifest."""
	owners = {}
	for identifier, fragment in fragments.items():
		for target in fragment.get("implemented_by", []):
			owners.setdefault(target, identifier)
	for target_id, target in targets.items():
		owner = owners.get(target_id)
		if not owner:
			fail(f"unreferenced implementation target {target_id}")
		document = ROOT / fragments[owner]["location"]["document"]
		if target.get("doxygen_ref"):
			source = ROOT / target.get("source", "")
			symbol = target["doxygen_ref"]
			if (target.get("source", "").startswith("include/") and
					document.name != "shared-abi.md"):
				fail(f"{target_id} treats a Shared ABI definition as a consumer "
				     "implementation; use a project dependency")
			if (not source.is_file() or ROOT.resolve() not in source.resolve().parents
					or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", symbol)
					or not re.search(r"\b" + re.escape(symbol) + r"\b", source.read_text(encoding="utf-8"))):
				fail(f"{target_id} names an invalid source definition")
			continue
		links = list(MARKDOWN_LINK.finditer(target["name"]))
		if not links:
			fail(f"implementation target {target_id} is not navigable")
		for match in links:
			link = match.group(1).strip()
			if link.startswith(("http://", "https://", "mailto:")):
				fail(f"implementation target {target_id} uses an unverifiable "
				     "external link; external hardware sources belong in "
				     "hardware_references")
			file_part, separator, fragment = link.partition("#")
			if (document.name != "shared-abi.md" and
					(file_part == "shared-abi.md" or
					 file_part.startswith("group__shared__abi__"))):
				fail(f"{target_id} treats a Shared ABI definition as a consumer "
				     "implementation; use a project dependency with definition selectors")
			if (file_part.startswith("group__shared__abi__") and
					file_part.endswith("__contract.html")):
				group = file_part[len("group__"):-len(".html")].replace("__", "_")
				symbol = fragment[len("struct"):].replace("__", "_")
				declarations = "\n".join(
					path.read_text(encoding="utf-8")
					for path in (ROOT / "include").rglob("*.h"))
				if (not fragment.startswith("struct") or
						not re.search(rf'\bstruct\s+{re.escape(symbol)}\s*\{{', declarations) or
						not re.search(rf'@defgroup\s+{re.escape(group)}\b',
							(ROOT / "docs/navigation.dox").read_text(encoding="utf-8"))):
					fail(f"{target_id} names an undefined data contract: {link}")
				# The HTML build additionally validates the exact group/anchor pair.
				continue
			if file_part in GENERATED_FUNCTION_REFERENCES:
				if not separator or not fragment:
					fail(f"{target_id} lacks a generated function anchor: {link}")
				group = GENERATED_FUNCTION_REFERENCES[file_part]
				sources = "\n".join(
					path.read_text(encoding="utf-8")
					for path in list((ROOT / "host").rglob("*.[ch]")) +
						list((ROOT / "guest/monitor").glob("*.[cS]")))
				if fragment.startswith('struct'):
					symbol = fragment[6:].replace('__', '_')
					pattern = (rf'@ingroup\s+{re.escape(group)}.*?\*/\s*'
						       rf'struct\s+{re.escape(symbol)}\s*\{{')
					if not re.search(pattern, sources, re.DOTALL):
						fail(f"{target_id} names ungrouped type {link}")
					continue
				pattern = (rf'@ingroup\s+{re.escape(group)}.*?\*/\s*'
					   rf'(?:extern\s+)?(?:static\s+)?[^;{{}}]*\b'
					   rf'{re.escape(fragment)}\s*\(')
				if not re.search(pattern, sources, re.DOTALL):
					fail(f"{target_id} names ungrouped function {link}")
				continue
			path = document if not file_part else document.parent / unquote(file_part)
			path = path.resolve()
			if not path.exists():
				fail(f"{target_id} names missing link target {link}")
			if (path.suffix.lower() == ".md" and
					(ROOT / "docs/implementation").resolve() not in path.parents):
				fail(f"{target_id} must point to Code Reference or source, not {link}")
			if separator and fragment and path.suffix.lower() == ".md":
				anchors = {item[0] for item in headings(path)}
				anchors.update(re.findall(
					r'<a\s+(?:[^>]*?\s)?(?:id|name)=["\']([^"\']+)["\']',
					path.read_text(encoding="utf-8"), flags=re.IGNORECASE))
				if unquote(fragment).lower() not in anchors:
					fail(f"{target_id} names missing anchor {link}")


def reverse_edges(fragments):
	"""Derive every incoming relationship from the authored outgoing graph."""
	reverse = {identifier: defaultdict(list) for identifier in fragments}
	for source, fragment in fragments.items():
		for relation in FRAGMENT_RELATIONS:
			for target in fragment.get(relation, []):
				reverse[target][relation].append(source)
		for target in required_feature_ids(fragment):
			reverse[target]['requires'].append(source)
	return reverse


def relative_location_link(source_document, target, label):
	"""Create a Markdown link from one document to a located target."""
	source_path = ROOT / source_document
	target_path = ROOT / target["document"]
	if source_path == target_path:
		href = f"#{target['anchor']}"
	else:
		href = os.path.relpath(target_path, source_path.parent)
		href += f"#{target['anchor']}"
	return f"[{label}]({href})"


def relative_link(source, target, fragments):
	"""Create a Markdown link between two fragment locations."""
	target_location = fragments[target]["location"]
	label = fragments[target]["name"]
	if target.startswith("system."):
		label = f"Architecture — {label}"
	return relative_location_link(
		fragments[source]["location"]["document"], target_location, label)


def diagram_references(identifier, diagram, fragments):
	"""Validate note references against authored edges and derive their links."""
	result = []
	for line in diagram.splitlines():
		if not re.match(r'\s*Note (?:over|left of|right of) ', line):
			continue
		for match in DIAGRAM_REFERENCE.finditer(line):
			label, name = match.groups()
			matches = [key for key, f in fragments.items()
			           if ('Architecture — ' if key.startswith('system.') else '') + f['name'] == name]
			if len(matches) != 1:
				fail(f'{identifier} diagram references unknown or ambiguous feature {name}')
			target = matches[0]
			edges = required_feature_ids(fragments[identifier])
			if target not in edges:
				fail(f'{identifier} diagram reference lacks requires edge to {target}')
			result.append((label, name, relative_link(identifier, target, fragments)))
	return result


def interface_location(interface, elements):
	"""Return the generated or authored location of one interface."""
	return {
		"document": interface_document(interface, elements),
		"anchor": interface["anchor"],
	}


def interface_label(interface, elements, qualify=False):
	"""Return an interface label, optionally qualified by its provider."""
	if qualify and interface["kind"] != "system":
		return f"{elements[interface['provider']]['name']} — {interface['name']}"
	return interface["name"]


def interface_link(source_document, target, interfaces, elements, qualify=False):
	"""Create a Markdown link to an interface catalogue entry."""
	interface = interfaces[target]
	return relative_location_link(source_document,
		interface_location(interface, elements),
		interface_label(interface, elements, qualify))


def requirement_link(document, requirement, interfaces, elements, doxygen=False,
		     fragments=None):
	"""Keep the interface as the dependency, with optional definition shortcuts."""
	identifier, definitions = resolve_requirement(requirement, interfaces)
	link = interface_link(document, identifier, interfaces, elements, True)
	if definitions:
		links = [definition_link(document, definition, doxygen,
			label=definition.get("doxygen_ref", definition.get("anchor")))
			for definition in definitions]
		link += f"<br/><em>Defined by:</em> {', '.join(links)}"
	sections = provider_section_shortcuts(requirement, interfaces, elements, fragments or {})
	if sections:
		links = [relative_location_link(document, location, label) for location, label in sections]
		link += f"<br/><em>Provider sections:</em> {', '.join(links)}"
	return link


def hardware_contract_link(source_document, target, hardware_contracts,
				   elements, qualify=False):
	"""Create a Markdown link to one project-owned hardware contract."""
	contract = hardware_contracts[target]
	label = contract["name"]
	if qualify:
		label = f"{elements[contract['owner']]['name']} — {label}"
	return relative_location_link(source_document, contract, label)


def render_interaction_index(source_document, mechanisms, interfaces,
				     hardware_contracts, elements):
	"""Render the canonical mechanism terms used by sequence diagrams."""
	lines = [
		"| Mechanism terms | Purpose | Defined by |",
		"|---|---|---|",
	]
	for identifier, mechanism in mechanisms.items():
		definition = mechanism["definition"]
		if "interface" in definition:
			target = interface_link(
				source_document, definition["interface"], interfaces, elements,
				True)
		elif "hardware_contract" in definition:
			target = hardware_contract_link(
				source_document, definition["hardware_contract"],
				hardware_contracts, elements, True)
		else:
			target = relative_location_link(source_document, definition,
				definition["label"])
		terms = "<br/>".join(f"`{term}`" for term in mechanism["terms"])
		lines.append(f"| <a id=\"{identifier.replace('.', '-')}\"></a>{terms} | "
		             f"{mechanism['purpose']} | {target} |")
	return "\n".join(lines)


def quote_section(title, items):
	"""Render one subsection inside a single collapsible trace disclosure."""
	if not items:
		return []
	lines = [f"> **{title}**", ">"]
	lines.extend(f"> - {item}" for item in items)
	lines.append(">")
	return lines


def result_anchor(identifier):
	"""Return the stable generated-document anchor for verification evidence."""
	return "result_" + re.sub(r"[^a-z0-9]+", "_", identifier.lower()).strip("_")


def render_fragment(identifier, elements, interfaces, hardware_contracts,
			fragments, targets, reverse, doxygen=False):
	"""Render all derived and authored relationships for one fragment."""
	fragment = fragments[identifier]
	incoming = reverse[identifier]
	source_document = fragment["location"]["document"]
	lines = []
	lines += quote_section("Upstream — allocated from", [
		relative_link(identifier, source, fragments)
		for source in incoming.get("allocated_to", [])])
	lines += quote_section("Upstream — decomposed from", [
		relative_link(identifier, source, fragments)
		for source in incoming.get("decomposed_to", [])])
	lines += quote_section("Realizes interfaces", [
		interface_link(source_document, interface_id, interfaces, elements)
		for interface_id, interface in interfaces.items()
		if identifier in interface.get("realized_by", [])])
	users = provider_section_users(fragments, interfaces, elements)
	location = fragment['location']
	lines += quote_section('Required by', [
		relative_link(identifier, source, fragments)
		for source in dict.fromkeys(
			users.get((location['document'], location['anchor']), []) +
			incoming.get('requires', []))])
	lines += quote_section("Upstream — verifies", [
		relative_link(identifier, source, fragments)
		for source in incoming.get("verified_by", [])])
	lines += quote_section("Upstream — exercises", [
		relative_link(identifier, source, fragments)
		for source in incoming.get("exercised_by", [])])
	lines += quote_section("Downstream — allocated to", [
		relative_link(identifier, target, fragments)
		for target in fragment.get("allocated_to", [])])
	lines += quote_section("Downstream — decomposed into", [
		relative_link(identifier, target, fragments)
		for target in fragment.get("decomposed_to", [])])
	lines += quote_section("Requires", [
		relative_link(identifier, target, fragments)
		for target in required_feature_ids(fragment)])
	lines += quote_section("Project dependencies", [
		requirement_link(source_document, requirement, interfaces, elements, doxygen, fragments)
		for requirement in fragment.get("requires", [])
		if not is_feature_requirement(requirement) and
		interfaces[resolve_requirement(requirement, interfaces)[0]]["kind"] == "project"])
	lines += quote_section("External dependencies", [
		requirement_link(source_document, requirement, interfaces, elements, doxygen, fragments)
		for requirement in fragment.get("requires", [])
		if not is_feature_requirement(requirement) and
		interfaces[resolve_requirement(requirement, interfaces)[0]]["kind"] == "external"])
	lines += quote_section("Constrained by", [
		hardware_contract_link(source_document, target, hardware_contracts,
		                       elements, True)
		for target in fragment.get("constrained_by", [])])
	lines += quote_section("Downstream — implemented by", [
		definition_link(source_document, targets[target], doxygen,
		                label=targets[target]["name"])
		if targets[target].get("doxygen_ref") else targets[target]["name"]
		for target in fragment.get("implemented_by", [])])
	lines += quote_section("Verified by", [
		relative_link(identifier, target, fragments)
		for target in fragment.get("verified_by", [])])
	lines += quote_section("Exercised by", [
		relative_link(identifier, target, fragments)
		for target in fragment.get("exercised_by", [])])
	if identifier.startswith("verification."):
		lines += quote_section("Result evidence", [
			'@ref {} "Latest recorded execution"'.format(result_anchor(identifier))])
	while lines and lines[-1] == ">":
		lines.pop()
	return "\n".join(lines)


def render_interface_usage(identifier, elements, interfaces, fragments):
	"""Render the reverse list of fragments that require one interface."""
	interface = interfaces[identifier]
	items = []
	for fragment_id, fragment in fragments.items():
		if identifier not in required_interface_ids(fragment):
			continue
		items.append(relative_location_link(
			interface_document(interface, elements), fragment["location"],
			fragment["name"]))
	return "\n".join(quote_section("Required by", items)).rstrip()


def render_hardware_contract_trace(identifier, hardware_references,
				   hardware_contracts, fragments, targets):
	"""Render the reverse feature relationships for one HSI contract."""
	contract = hardware_contracts[identifier]
	items = [
		relative_location_link(
			contract["document"], fragment["location"], fragment["name"])
		for fragment in fragments.values()
		if identifier in fragment.get("constrained_by", [])
	]
	lines = quote_section("Constrains features", items)
	lines += quote_section("Hardware references", [
		hardware_references[reference]
		for reference in contract["references"]
	])
	lines += quote_section("Downstream — implemented by", [
		definition_link(contract["document"], targets[target], True,
		                label=targets[target]["name"])
		if targets[target].get("doxygen_ref") else targets[target]["name"]
		for target in contract.get("implemented_by", [])
	])
	while lines and lines[-1] == ">":
		lines.pop()
	return "\n".join(lines)


def traceable_heading_lines(text):
	"""Map Markdown anchors to line indexes and enclosing level-two sections."""
	result = {}
	counts = defaultdict(int)
	section = None
	for index, line in enumerate(text.splitlines()):
		match = HEADING.match(line)
		if not match:
			continue
		level = len(match.group(1))
		if level == 2:
			section = match.group(2)
		base = anchor_for(match.group(2))
		count = counts[base]
		counts[base] += 1
		anchor = base if count == 0 else f"{base}-{count}"
		result[anchor] = (index, level, section)
	return result


def required_interfaces(document, kind, elements, interfaces, fragments):
	"""Collect fragment and component-wide interface requirements."""
	uses = defaultdict(lambda: {"features": [], "purposes": []})
	for identifier, fragment in fragments.items():
		if fragment["location"]["document"] != document:
			continue
		for interface_id in required_interface_ids(fragment):
			if interfaces[interface_id]["kind"] == kind:
				uses[interface_id]["features"].append(identifier)
	for element in elements.values():
		if element["document"] != document:
			continue
		for requirement in element.get("requires", []):
			for interface_id in requirement["interfaces"]:
				if interfaces[interface_id]["kind"] == kind:
					uses[interface_id]["purposes"].append(requirement["purpose"])
	return uses


def render_dependency_index(document, kind, elements, interfaces, fragments):
	"""Render project or external interfaces required by one component."""
	uses = required_interfaces(document, kind, elements, interfaces, fragments)
	groups = defaultdict(list)
	for interface_id, usage in uses.items():
		interface = interfaces[interface_id]
		groups[interface["provider"]].append((interface_id, usage))
	lines = ["| Provider | Required interfaces |", "|---|---|"]
	for provider_id, items in groups.items():
		provider = elements[provider_id]
		provider_link = relative_location_link(document, provider, provider["name"])
		interface_items = []
		for interface_id, usage in items:
			interface = interfaces[interface_id]
			name = interface_link(document, interface_id, interfaces, elements)
			details = usage["purposes"] or [interface["purpose"]]
			entry = f"• {name} — {' '.join(dict.fromkeys(details))}"
			if usage["features"]:
				feature_links = []
				for fragment_id in usage["features"]:
					fragment = fragments[fragment_id]
					feature_links.append(relative_location_link(
						document, fragment["location"],
						fragment["name"].split(" — ", 1)[-1]))
				entry += f"<br/><em>Required by:</em> {', '.join(feature_links)}"
			interface_items.append(entry)
		lines.append(f"| {provider_link} | {'<br/><br/>'.join(interface_items)} |")
	return "\n".join(lines)


def render_external_dependency_index(document, elements, interfaces, fragments):
	"""Render the external dependencies used by features in one document."""
	return render_dependency_index(
		document, "external", elements, interfaces, fragments)


def definition_link(document, target, doxygen=False, label=None):
	"""Link a contract definition in repository or generated documentation."""
	if label is None:
		label = target["label"]
	if target.get("doxygen_ref"):
		if doxygen:
			return '@ref {} "{}"'.format(target["doxygen_ref"], label)
		source = ROOT / target["source"]
		href = os.path.relpath(source, (ROOT / document).parent)
		return f'[{label}]({href})'
	return relative_location_link(document, target, label)


def render_interface_index(document, elements, interfaces, fragments,
			doxygen=False):
	"""Render provider-owned interfaces with forward realization links."""
	lines = [
		"| Exposed interface | Consumers | Purpose and traceability |",
		"|---|---|---|",
	]
	for interface_id, interface in interfaces.items():
		if (interface["kind"] == "system" or
		    interface_document(interface, elements) != document or
		    not interface.get("consumers")):
			continue
		realizations = []
		for target in interface.get("realized_by", []):
			fragment = fragments[target]
			realizations.append(relative_location_link(
				document, fragment["location"],
				fragment["name"].split(" — ", 1)[-1]))
		definitions = [definition_link(document, target, doxygen)
		               for target in interface.get("defined_by", [])]
		if doxygen:
			name = f'@anchor {interface["anchor"]} {interface["name"]}'
		else:
			name = f'<a id="{interface["anchor"]}"></a>{interface["name"]}'
		purpose = interface["purpose"]
		users = [
			relative_location_link(document, fragment["location"], fragment["name"])
			for fragment in fragments.values()
			if interface["kind"] == "project" and
			interface_id in required_interface_ids(fragment)]
		if users:
			purpose += f"<br/><em>Required by:</em> {', '.join(users)}"
		if realizations:
			purpose += f"<br/><em>Realized by:</em> {', '.join(realizations)}"
		if definitions:
			purpose += f"<br/><em>Defined by:</em> {', '.join(definitions)}"
		lines.append(f"| {name} | {interface['consumers']} | {purpose} |")
	return "\n".join(lines)


def render_interface_region(document, elements, interfaces, fragments,
			doxygen=False):
	"""Render the checked-in exposed-interface table and ownership markers."""
	return "\n".join((
		INTERFACE_START,
		render_interface_index(
			document, elements, interfaces, fragments, doxygen),
		INTERFACE_END,
	))


def render_project_dependency_index(document, elements, interfaces, fragments):
	"""Render linked project interfaces required by one component."""
	return render_dependency_index(
		document, "project", elements, interfaces, fragments)


def render_project_dependency_region(document, elements, interfaces, fragments):
	"""Render the checked-in project-dependency table and its ownership markers."""
	return "\n".join((
		PROJECT_DEPENDENCY_START,
		render_project_dependency_index(
			document, elements, interfaces, fragments),
		PROJECT_DEPENDENCY_END,
	))


def render_system_interface_index(document, interfaces, fragments):
	"""Render externally accessible system interfaces and realizing features."""
	lines = [
		"| System interface | Endpoints | Purpose and realization |",
		"|---|---|---|",
	]
	for interface_id, interface in interfaces.items():
		if interface["kind"] != "system":
			continue
		realizations = [relative_location_link(
			document, fragments[target]["location"], fragments[target]["name"])
			for target in interface.get("realized_by", [])]
		details = interface["purpose"]
		if realizations:
			details += f"<br/><em>Realized by:</em> {', '.join(realizations)}"
		name = f'<a id="{interface["anchor"]}"></a>{interface["name"]}'
		lines.append(f"| {name} | {interface['endpoints']} | {details} |")
	return "\n".join(lines)


def render_system_interface_region(document, interfaces, fragments):
	"""Render the checked-in system-interface catalogue."""
	return "\n".join((
		SYSTEM_INTERFACE_START,
		render_system_interface_index(document, interfaces, fragments),
		SYSTEM_INTERFACE_END,
	))


def strip_authored_traceability(text):
	"""Remove legacy generated regions and hand-authored disclosure blocks."""
	text = re.sub(
		r"<!-- traceability:(?:system|component)-feature-map:start -->.*?"
		r"<!-- traceability:(?:system|component)-feature-map:end -->",
		"", text, flags=re.DOTALL)
	text = re.sub(
		r"<!-- traceability:feature:[^:]+:start -->.*?"
		r"<!-- traceability:feature:[^:]+:end -->\n?",
		"", text, flags=re.DOTALL)
	lines = text.splitlines()
	result = []
	index = 0
	while index < len(lines):
		if lines[index].startswith(">"):
			end = index
			while end < len(lines) and lines[end].startswith(">"):
				end += 1
			block = "\n".join(lines[index:end])
			if re.search(r"^> (?:<!-- traceability:|\*\*(?:Upstream|Downstream|Verification|Verified by|Exercised by|Constrained by|Constrains features|Requires|Required by|Project dependencies|External dependencies|Hardware contracts|Realizes interfaces|Provided interfaces|System interfaces|Dependencies|Used by))",
			             block, flags=re.MULTILINE):
				index = end
				while index < len(lines) and not lines[index].strip():
					index += 1
				continue
		result.append(lines[index])
		index += 1
	cleaned = "\n".join(result).rstrip() + "\n"
	return re.sub(r"^(### .+)\n{3,}", r"\1\n\n", cleaned,
	              flags=re.MULTILINE)


def render_document(path, elements, interfaces, hardware_references,
			hardware_contracts, interaction_mechanisms, fragments, targets):
	"""Return a Markdown document with generated traceability injected."""
	document = path.resolve().relative_to(ROOT).as_posix()
	text = strip_authored_traceability(path.read_text(encoding="utf-8"))
	# GitHub preserves explicit HTML anchors in generated interface tables,
	# whereas Doxygen strips anchors embedded in table cells. Its input filter
	# substitutes the equivalent native command before Markdown parsing.
	text = re.sub(
		r'<a id="(interface-[a-z0-9-]+)"></a>', r'@anchor \1 ', text)
	page_id = PAGE_IDS.get(document)
	if page_id:
		heading = re.search(r"^#\s+(.+?)\s*$", text, flags=re.MULTILINE)
		if not heading:
			fail(f"{document} has no level-one heading for page id {page_id}")
		text = f"@page {page_id} {heading.group(1)}\n\n{text}"
	reverse = reverse_edges(fragments)
	if EXTERNAL_DEPENDENCY_MARKER in text:
		text = text.replace(
			EXTERNAL_DEPENDENCY_MARKER,
			render_external_dependency_index(
				document, elements, interfaces, fragments), 1)
	if INTERACTION_INDEX_MARKER in text:
		text = text.replace(
			INTERACTION_INDEX_MARKER,
			render_interaction_index(
				document, interaction_mechanisms, interfaces,
				hardware_contracts, elements), 1)
	interface_region = re.compile(
		re.escape(INTERFACE_START) + r".*?" + re.escape(INTERFACE_END),
		re.DOTALL)
	if interface_region.search(text):
		text = interface_region.sub(
			render_interface_region(
				document, elements, interfaces, fragments, doxygen=True),
			text, count=1)
	locations = {
		fragment["location"]["anchor"]: identifier
		for identifier, fragment in fragments.items()
		if fragment["location"]["document"] == document
	}
	lines = text.splitlines()
	heading_lines = traceable_heading_lines(text)
	interface_locations = {
		interface["anchor"]: identifier
		for identifier, interface in interfaces.items()
		if interface["kind"] == "external" and
		interface_document(interface, elements) == document and
		interface["anchor"] in heading_lines
	}
	hardware_contract_locations = {
		contract["anchor"]: identifier
		for identifier, contract in hardware_contracts.items()
		if contract["document"] == document and
		contract["anchor"] in heading_lines
	}
	insertions = {}
	section_users = provider_section_users(fragments, interfaces, elements)
	for (provider_document, anchor), users in section_users.items():
		if provider_document != document or anchor in locations:
			continue
		if anchor not in heading_lines:
			fail(f'missing provider contract section {document}#{anchor}')
		line, _level, _section = heading_lines[anchor]
		insertions[line] = '\n'.join(quote_section('Required by', [
			relative_location_link(document, fragments[user]['location'], fragments[user]['name'])
			for user in users])).rstrip()
	for anchor, identifier in locations.items():
		line, _level, section = heading_lines[anchor]
		# Context views carry structure. Static ABI contracts also have
		# explicit consumers and implementations, so retain their disclosures.
		if (document.startswith("docs/architecture/") and section != "Dynamic architecture"
				and document != "docs/architecture/shared-abi.md"):
			continue
		content = render_fragment(
			identifier, elements, interfaces, hardware_contracts, fragments,
			targets, reverse, doxygen=True)
		if content:
			insertions[line] = content
	for anchor, identifier in interface_locations.items():
		line, _level, _section = heading_lines[anchor]
		content = render_interface_usage(identifier, elements, interfaces, fragments)
		if content:
			insertions[line] = content
	for anchor, identifier in hardware_contract_locations.items():
		line, _level, _section = heading_lines[anchor]
		content = render_hardware_contract_trace(
			identifier, hardware_references, hardware_contracts, fragments, targets)
		if content:
			insertions[line] = content
	result = []
	for index, line in enumerate(lines):
		result.append(line)
		if index in insertions:
			result.extend(["", insertions[index]])
	return "\n".join(result).rstrip() + "\n"


def normalize_sources(elements, interfaces, hardware_contracts, fragments,
			targets):
	"""Remove materialized traceability and refresh generated interface summaries."""
	documents = {ROOT / fragment["location"]["document"]
	             for fragment in fragments.values()}
	documents.update(ROOT / element["document"] for element in elements.values())
	changed = []
	for path in sorted(documents):
		original = path.read_text(encoding="utf-8")
		cleaned = strip_authored_traceability(original)
		document = path.relative_to(ROOT).as_posix()
		has_project_dependencies = path.parent == ARCHITECTURE and bool(
			required_interfaces(document, "project", elements, interfaces, fragments))
		if has_project_dependencies:
			region = render_project_dependency_region(
				document, elements, interfaces, fragments)
			pattern = (re.escape(PROJECT_DEPENDENCY_START) + r".*?" +
			           re.escape(PROJECT_DEPENDENCY_END))
			cleaned, count = re.subn(pattern, region, cleaned, count=1,
			                          flags=re.DOTALL)
			if count == 0:
				cleaned, count = re.subn(
					re.escape(PROJECT_DEPENDENCY_MARKER), region, cleaned, count=1)
			if count != 1:
				fail(f"{document} lacks project dependency generation point")
		has_interfaces = any(
			interface["kind"] != "system" and interface.get("consumers") and
			interface_document(interface, elements) == document
			for interface in interfaces.values())
		if has_interfaces:
			region = render_interface_region(
				document, elements, interfaces, fragments)
			pattern = (re.escape(INTERFACE_START) + r".*?" +
			           re.escape(INTERFACE_END))
			cleaned, count = re.subn(pattern, region, cleaned, count=1,
			                          flags=re.DOTALL)
			if count == 0:
				cleaned, count = re.subn(
					re.escape(INTERFACE_MARKER), region, cleaned, count=1)
			if count != 1:
				fail(f"{document} lacks interface generation point")
		if document == "docs/architecture/system.md":
			region = render_system_interface_region(
				document, interfaces, fragments)
			pattern = (re.escape(SYSTEM_INTERFACE_START) + r".*?" +
			           re.escape(SYSTEM_INTERFACE_END))
			cleaned, count = re.subn(pattern, region, cleaned, count=1,
			                          flags=re.DOTALL)
			if count == 0:
				cleaned, count = re.subn(
					re.escape(SYSTEM_INTERFACE_MARKER), region, cleaned, count=1)
			if count != 1:
				fail(f"{document} lacks system interface generation point")
		if cleaned != original:
			path.write_text(cleaned, encoding="utf-8")
			changed.append(path.relative_to(ROOT))
	return changed


def check_sources(elements, interfaces, hardware_contracts, fragments):
	"""Reject materialized traceability and missing interface generation points."""
	errors = []
	documents = {ROOT / fragment["location"]["document"]
	             for fragment in fragments.values()}
	documents.update(ROOT / element["document"] for element in elements.values())
	for path in sorted(documents):
		text = path.read_text(encoding="utf-8")
		if re.search(r"traceability:(?!index)|^> \*\*(?:Upstream|Downstream|Verification|Verified by|Exercised by|Constrained by|Constrains features|Requires|Required by|Project dependencies|External dependencies|Hardware contracts|Realizes interfaces|Provided interfaces|System interfaces|Dependencies|Used by)",
		             text, flags=re.MULTILINE):
			errors.append(f"materialized traceability in {path.relative_to(ROOT)}")
		is_fragment_document = any(
			ROOT / fragment["location"]["document"] == path
			for fragment in fragments.values())
		document = path.relative_to(ROOT).as_posix()
		has_dependencies = any(
			fragment["location"]["document"] == document and
			any(interfaces[item]["kind"] == "external"
			    for item in required_interface_ids(fragment))
			for fragment in fragments.values())
		expected_dependency_markers = int(
			path.parent == ARCHITECTURE and is_fragment_document and
			document != "docs/architecture/system.md" and has_dependencies)
		if text.count(EXTERNAL_DEPENDENCY_MARKER) != expected_dependency_markers:
			errors.append(
				f"{path.relative_to(ROOT)} must contain "
				f"{expected_dependency_markers} {EXTERNAL_DEPENDENCY_MARKER} marker(s)")
		has_project_dependencies = path.parent == ARCHITECTURE and bool(
			required_interfaces(document, "project", elements, interfaces, fragments))
		if has_project_dependencies:
			expected = render_project_dependency_region(
				document, elements, interfaces, fragments)
			match = re.search(
				re.escape(PROJECT_DEPENDENCY_START) + r".*?" +
				re.escape(PROJECT_DEPENDENCY_END), text, flags=re.DOTALL)
			if not match or match.group(0) != expected:
				errors.append(f"{document} has a stale project dependency index")
		elif (PROJECT_DEPENDENCY_MARKER in text or
		      PROJECT_DEPENDENCY_START in text or PROJECT_DEPENDENCY_END in text):
			errors.append(f"{document} has an unexpected project dependency index")
		has_interfaces = any(
			interface["kind"] != "system" and interface.get("consumers") and
			interface_document(interface, elements) == document
			for interface in interfaces.values())
		if has_interfaces:
			expected = render_interface_region(
				document, elements, interfaces, fragments)
			match = re.search(
				re.escape(INTERFACE_START) + r".*?" +
				re.escape(INTERFACE_END), text, flags=re.DOTALL)
			if not match or match.group(0) != expected:
				errors.append(f"{document} has a stale interface index")
		elif (INTERFACE_MARKER in text or
		      INTERFACE_START in text or INTERFACE_END in text):
			errors.append(f"{document} has an unexpected interface index")
		if document == "docs/architecture/system.md":
			expected = render_system_interface_region(
				document, interfaces, fragments)
			match = re.search(
				re.escape(SYSTEM_INTERFACE_START) + r".*?" +
				re.escape(SYSTEM_INTERFACE_END), text, flags=re.DOTALL)
			if not match or match.group(0) != expected:
				errors.append(f"{document} has a stale system interface index")
	if errors:
		for error in errors:
			print(f"traceability: {error}", file=sys.stderr)
		return 1
	return 0


def main():
	parser = argparse.ArgumentParser()
	mode = parser.add_mutually_exclusive_group(required=True)
	mode.add_argument("--write", action="store_true",
	                  help="remove materialized traceability from Markdown")
	mode.add_argument("--check", action="store_true",
	                  help="validate the graph and source generation points")
	mode.add_argument("--filter", metavar="MARKDOWN",
	                  help="render one Markdown file for Doxygen")
	args = parser.parse_args()
	(elements, interfaces, hardware_references, hardware_contracts,
	 interaction_mechanisms, fragments, targets) = load_graph()
	if args.filter:
		path = Path(args.filter)
		if not path.is_absolute():
			path = ROOT / path
		sys.stdout.write(render_document(
			path, elements, interfaces, hardware_references, hardware_contracts,
			interaction_mechanisms, fragments, targets))
		return 0
	if args.write:
		changed = normalize_sources(
			elements, interfaces, hardware_contracts, fragments, targets)
		print(f"Normalized traceability in {len(changed)} document(s)")
		return 0
	if check_sources(elements, interfaces, hardware_contracts, fragments):
		print("run 'make traceability'", file=sys.stderr)
		return 1
	print(f"Traceability graph: {len(fragments)} fragments, "
	      f"{len(targets)} implementation targets, "
	      f"{len(elements)} elements, {len(interfaces)} interfaces, "
	      f"{len(hardware_contracts)} hardware contracts, "
	      f"{len(interaction_mechanisms)} interaction mechanisms: OK")
	return 0


if __name__ == "__main__":
	sys.exit(main())
