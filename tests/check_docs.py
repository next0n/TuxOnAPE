#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check local Markdown links, section anchors, and sequence-diagram labels."""

import json
import os
import re
import sys
from pathlib import Path
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[1]
MARKDOWN_LINK = re.compile(r"(?<!!)\[[^]]+\]\(([^)]+)\)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
EXPLICIT_ANCHOR = re.compile(
	r'<a\s+(?:[^>]*?\s)?(?:id|name)=["\']([^"\']+)["\'][^>]*>',
	re.IGNORECASE,
)
TRACE_MARKER = re.compile(r"^> \*\*(Upstream|Downstream)(?: — ([^*]+))?\*\*$")
AUTOMATIC_DOXYGEN_PAGE = re.compile(r"@(subpage|ref)\s+md_[A-Za-z0-9_-]+")
UNQUOTED_COMPLEX_MERMAID_LABEL = re.compile(
	r'(?:^|\s)(?:subgraph\s+)?[A-Za-z_][A-Za-z0-9_]*\[(?!")[^]]*[()]'
)
STALE_ARCH_MERMAID_LABEL = re.compile(
	r'(?:\bas\s+|\["?)'
	r'(?:APE Service|APE KMD|A9 Boot Monitor|A9 Linux|A9 Userspace|'
	r'Buildroot Userspace|Ubuntu Userspace|NFS Server)'
	r'(?:\s*$|<br\s*/?>|"?\])'
)
LINUX_FACILITY_PARTICIPANT = re.compile(
	r"^\s*participant\s+\w+\s+as\s+.*(?:"
	r"Linux (?:DMA API|dma-buf subsystem|Common clk framework|"
	r"Reset controller API|eventfd|TUN/TAP device driver|TTY layer|"
	r"generic IRQ handling|networking subsystem|Restart and Poweroff Core)|"
	r"NVIDIA Tegra bandwidth manager|Guest Kernel Timekeeping)\s*$"
)
SEQUENCE_INTERACTION = re.compile(
	r"^\s*[A-Za-z_][A-Za-z0-9_]*\s*(?:--?>>?|--?x)\s*[+-]?"
	r"[A-Za-z_][A-Za-z0-9_]*\s*:\s*(.+)$"
)
SEQUENCE_CONTRACT = re.compile(r"^.+<br/><i>[^<]+ — [^<]+</i>$")
TRACE_RELATIONS = {
	"Upstream": {"allocated from", "decomposed from", "verifies"},
	"Downstream": {"allocated to", "decomposed into", "implemented by"},
}
COMPONENT_ABI_TYPES = {
	"shared-abi.md": {
		"ape_linux_info", "ape_linux_reg_read", "ape_linux_alloc_ram",
		"ape_linux_boot", "ape_linux_eventfd", "ape_linux_event",
		"ape_linux_kick", "ape_linux_boot_desc", "ape_linux_crash_record",
		"ape_linux_console_shared", "ape_net_shared", "ape_net_desc",
		"ape_net_index", "ape_net_status", "ape_control_shared",
		"ape_services_shared", "ape_crash_shared",
	},
	"ape-service.md": {
		"ape_linux_alloc_ram", "ape_linux_boot", "ape_linux_boot_desc",
		"ape_linux_info", "ape_linux_reg_read", "ape_linux_eventfd", "ape_linux_event",
		"ape_linux_kick", "ape_linux_console_shared", "ape_net_shared",
		"ape_control_shared", "ape_services_shared", "ape_crash_shared",
	},
	"ape-kmd.md": {
		"ape_linux_info", "ape_linux_reg_read", "ape_linux_alloc_ram", "ape_linux_boot",
		"ape_linux_eventfd", "ape_linux_event", "ape_linux_kick",
	},
	"a9-boot-monitor.md": {
		"ape_linux_boot_desc", "ape_linux_console_shared",
		"ape_linux_crash_record",
	},
	"a9-linux.md": {
		"ape_linux_console_shared", "ape_net_shared", "ape_net_desc",
		"ape_net_index", "ape_net_status", "ape_control_shared",
		"ape_services_shared", "ape_crash_shared",
	},
}
HARDWARE_INTERFACE_COMPONENTS = {
	"ape-kmd.md",
	"a9-boot-monitor.md",
	"a9-linux.md",
}
PROJECT_COMPONENT_REFERENCE_PAGES = {
	"service": "ape_service_api",
	"kmd": "ape_kmd_api",
	"monitor": "a9_boot_monitor_api",
	"linux-drivers": "a9_linux_api",
	"buildroot": "a9_userspace_api",
	"ubuntu": "ubuntu_userspace_api",
	"shared-abi": "shared_abi_api",
}


def anchor_for(heading):
	"""Return the GitHub-style base anchor for a Markdown heading."""
	anchor = heading.strip().lower()
	anchor = re.sub(r"<[^>]+>", "", anchor)
	anchor = re.sub(r"[^\w\- ]", "", anchor, flags=re.UNICODE)
	return anchor.replace(" ", "-")


def anchors(path):
	"""Collect explicit IDs and GitHub-style Markdown heading anchors."""
	result = set()
	counts = {}
	for line in path.read_text(encoding="utf-8").splitlines():
		for explicit in EXPLICIT_ANCHOR.finditer(line):
			result.add(explicit.group(1).lower())
		match = HEADING.match(line)
		if not match:
			continue
		base = anchor_for(match.group(1))
		index = counts.get(base, 0)
		counts[base] = index + 1
		result.add(base if index == 0 else f"{base}-{index}")
	return result


def check_file(path):
	"""Return human-readable documentation errors for one Markdown file."""
	errors = []
	text = path.read_text(encoding="utf-8")
	lines = text.splitlines()
	in_sequence = False
	in_mermaid = False

	for number, line in enumerate(lines, 1):
		trace = TRACE_MARKER.match(line)
		if trace:
			direction, relation = trace.groups()
			if relation not in TRACE_RELATIONS[direction]:
				expected = ", ".join(sorted(TRACE_RELATIONS[direction]))
				errors.append(f"{path.relative_to(ROOT)}:{number}: "
				              f"{direction} relation must be one of: {expected}")
		if line.strip() == "```mermaid":
			in_mermaid = True
			in_sequence = False
			continue
		if in_mermaid and line.strip() == "```":
			in_mermaid = False
			in_sequence = False
			continue
		if in_mermaid and line.strip() == "sequenceDiagram":
			in_sequence = True
			continue
		if in_mermaid and UNQUOTED_COMPLEX_MERMAID_LABEL.search(line):
			errors.append(f"{path.relative_to(ROOT)}:{number}: "
			              "quote Mermaid labels containing parentheses")
		if (in_mermaid and path.parent == ROOT / "docs/architecture" and
				STALE_ARCH_MERMAID_LABEL.search(line)):
			errors.append(f"{path.relative_to(ROOT)}:{number}: "
			              "use the canonical architectural component name in Mermaid")
		if in_sequence and ":" in line and ";" in line:
			errors.append(f"{path.relative_to(ROOT)}:{number}: "
			              "semicolon in Mermaid sequence message")
		if in_sequence:
			interaction = SEQUENCE_INTERACTION.match(line)
			endpoints = re.match(
				r'^\s*(\w+)\s*(?:--?>>?|--?x)\s*[+-]?(\w+)\s*:', line)
			self_action = endpoints and endpoints[1] == endpoints[2]
			if interaction and not self_action and not SEQUENCE_CONTRACT.match(
					interaction.group(1).strip()):
				errors.append(
					f"{path.relative_to(ROOT)}:{number}: sequence interaction "
					"must use 'Action<br/><i>Mechanism — Identifier</i>'")
			if (endpoints and endpoints[1] != endpoints[2] and
					'Host APE Service C API —' in line):
				errors.append(
					f"{path.relative_to(ROOT)}:{number}: internal service C calls "
					"must be self-interactions; boundary arrows name the actual operation")
		if in_sequence and LINUX_FACILITY_PARTICIPANT.match(line):
			errors.append(f"{path.relative_to(ROOT)}:{number}: "
			              "represent Linux facilities with a Host or Guest Linux "
			              "Kernel participant and name the interface on the arrow")

	for match in MARKDOWN_LINK.finditer(text):
		target = match.group(1).strip()
		if target.startswith(("http://", "https://", "mailto:")):
			continue
		if target.startswith("<") and target.endswith(">"):
			target = target[1:-1]
		file_part, separator, fragment = target.partition("#")
		if file_part == "group__shared__abi__host__control__contract.html" and fragment.startswith("ioctl-"):
			navigation = (ROOT / "docs/navigation.dox").read_text(encoding="utf-8")
			symbol = "APE_LINUX_IOC_" + fragment[len("ioctl-"):].replace("-", "_").upper()
			if f"| `{symbol}` |" not in navigation:
				errors.append(f"{path.relative_to(ROOT)}: missing ioctl anchor: {target}")
			continue
		target_path = path if not file_part else path.parent / unquote(file_part)
		target_path = target_path.resolve()
		try:
			target_path.relative_to(ROOT)
		except ValueError:
			errors.append(f"{path.relative_to(ROOT)}: link escapes repository: {target}")
			continue
		if not target_path.exists():
			errors.append(f"{path.relative_to(ROOT)}: missing link target: {target}")
			continue
		if separator and fragment and target_path.suffix.lower() == ".md":
			if unquote(fragment).lower() not in anchors(target_path):
				errors.append(f"{path.relative_to(ROOT)}: missing anchor: {target}")
	return errors


def check_architecture_views(path):
	"""Enforce common static/dynamic architecture and trace placement."""
	errors = []
	lines = path.read_text(encoding="utf-8").splitlines()
	is_reference = "<!-- architecture-reference -->" in lines
	second_level = None
	headings = set()
	heading_positions = {}
	for number, line in enumerate(lines, 1):
		if line.startswith("## "):
			second_level = line[3:].strip()
			headings.add(second_level)
			heading_positions[second_level] = number
		trace = TRACE_MARKER.match(line)
		if second_level == "Static architecture" and trace:
			errors.append(
				f"{path.relative_to(ROOT)}:{number}: "
				"feature traceability belongs in the dynamic architecture")
		if path.name != "system.md" and trace and trace.group(1) == "Upstream":
			errors.append(
				f"{path.relative_to(ROOT)}:{number}: "
				"component upstream relation belongs beside its dynamic feature")
	order = (("Static architecture",) if is_reference else
	         ("Static architecture", "Dynamic architecture"))
	if headings & {"Feature map", "Contract map"}:
		errors.append(f"{path.relative_to(ROOT)}: redundant architecture map section")
	for required in order:
		if required not in headings:
			errors.append(
			f"{path.relative_to(ROOT)}: missing ## {required}")
	if all(required in heading_positions for required in order):
		positions = [heading_positions[required] for required in order]
		if positions != sorted(positions):
			errors.append(
				f"{path.relative_to(ROOT)}: architecture sections must be ordered "
				"Static architecture, Dynamic architecture")
	if path.name != "system.md" and "### Component context" not in lines:
		errors.append(
			f"{path.relative_to(ROOT)}: static architecture lacks Component context")
	if path.name in HARDWARE_INTERFACE_COMPONENTS:
		if "### Hardware boundary" not in lines:
			errors.append(
				f"{path.relative_to(ROOT)}: hardware-facing component lacks "
				"static Hardware boundary summary")
		hsi = "Hardware–software interface"
		if hsi not in headings:
			errors.append(
				f"{path.relative_to(ROOT)}: hardware-facing component lacks "
				"top-level Hardware–software interface")
		elif ("Dynamic architecture" in heading_positions and
				heading_positions[hsi] < heading_positions["Dynamic architecture"]):
			errors.append(
				f"{path.relative_to(ROOT)}: Hardware–software interface must "
				"follow Dynamic architecture")
	return errors


def check_component_abi_types(path):
	"""Require each ABI-consuming component to name its exact contracts."""
	errors = []
	required = COMPONENT_ABI_TYPES.get(path.name, set())
	text = path.read_text(encoding="utf-8")
	graph = json.loads((ROOT / "docs/traceability.json").read_text(encoding="utf-8"))
	document = path.relative_to(ROOT).as_posix()
	for fragment in graph["fragments"].values():
		if fragment["location"]["document"] != document:
			continue
		for target in fragment.get("implemented_by", []):
			text += "\n" + graph["implementation_targets"][target]["name"]
		for requirement in fragment.get("requires", []):
			if isinstance(requirement, dict):
				text += "\n" + " ".join(
				f"`{name}`" for name in requirement.get("definitions", []))
				# Follow selected provider contracts, rather than requiring a
				# duplicate list of their C types in every consumer document.
				for section in requirement.get("sections", []):
					provider = graph["fragments"].get(section)
					if not provider:
						continue
					for target in provider.get("implemented_by", []):
						definition = graph["implementation_targets"][target]
						if definition.get("doxygen_ref"):
							text += "\n`" + definition["doxygen_ref"] + "`"
	for name in sorted(required):
		if f"`{name}`" not in text:
			errors.append(
				f"{path.relative_to(ROOT)}: missing Shared ABI type reference: "
				f"{name}")
	return errors


def check_navigation_lists(path):
	"""Prevent Doxygen subpage landing links from collapsing into one line."""
	errors = []
	for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
		if re.match(r"^\s*\*\s+@subpage\b", line):
			errors.append(
				f"{path.relative_to(ROOT)}:{number}: "
				"landing-page @subpage must be a Markdown list item")
	return errors


def check_stable_page_references(path):
	"""Reject links to Doxygen's version-dependent automatic Markdown IDs."""
	return [
		f"{path.relative_to(ROOT)}:{number}: use a stable docs/page_ids.py ID"
		for number, line in enumerate(
			path.read_text(encoding="utf-8").splitlines(), 1)
		if AUTOMATIC_DOXYGEN_PAGE.search(line)
	]


def check_documented_source_pins():
	"""Keep the human-readable source table aligned with authoritative pins."""
	building = (ROOT / "docs/guides/building.md").read_text(encoding="utf-8")
	errors = []
	for relative in ("guest/versions.env", "guest/ubuntu/version.env",
	                 "host/unfs3/version.env"):
		for number, line in enumerate(
				(ROOT / relative).read_text(encoding="utf-8").splitlines(), 1):
			line = line.strip()
			if not line or line.startswith("#") or "=" not in line:
				continue
			name, value = line.split("=", 1)
			if value not in building:
				errors.append(
					"docs/guides/building.md: missing {} from {}:{}".format(
						name, relative, number))
	return errors


def check_documented_layout():
	"""Check each published region against its named ABI or DT binding."""
	from check_abi import shared_layout

	base, offsets, regions = shared_layout()
	architecture = ROOT / "docs/architecture"
	guest = (architecture / "a9-linux.md").read_text(encoding="utf-8")
	abi = (architecture / "shared-abi.md").read_text(encoding="utf-8")
	service = (architecture / "ape-service.md").read_text(encoding="utf-8")
	errors = []
	for name, (offset, size) in regions.items():
		binding = f"`tuxonape,ape-{name}`"
		row = next((line for line in guest.splitlines() if binding in line), "")
		values = [int(value, 16) for value in re.findall(r"`(0x[0-9a-fA-F]+)`", row)]
		if values != [base + offset, size]:
			errors.append(f"a9-linux.md: check address and size for {binding}")
	expected = [regions["console"][0], offsets["BOOT_DESC"], offsets["CRASH"],
	            regions["control"][0], regions["services"][0], regions["crash"][0],
	            regions["net"][0], offsets["GUEST_RAM"]]
	table = abi.split("### Shared-memory map")[-1].split("### ")[0]
	actual = [int(value, 16) for value in re.findall(r"^\| `(0x[0-9a-fA-F]+)`", table, re.M)]
	if actual != expected or f"`{base:#x}`" not in table:
		errors.append("shared-abi.md: check shared-memory map against headers")
	for name in ("control", "services", "crash", "net"):
		offset, size = regions[name]
		row = re.search(rf"^\| `{offset:#010x}` \| (\d+) (KiB|MiB) \|", table, re.M)
		if not row or int(row[1]) * {"KiB": 1024, "MiB": 1048576}[row[2]] != size:
			errors.append(f"shared-abi.md: check {name} region size")
	for key, label in (("KERNEL", "ARM zImage"), ("DTB", "Writable DTB")):
		if f"| `{offsets[key]:#010x}` | {label}" not in service:
			errors.append(f"ape-service.md: check {key} image offset")
	return errors


def check_documented_hardware_constants():
	"""Check numerical constants repeated in the driver hardware contract."""
	document = "docs/architecture/ape-kmd.md"
	architecture = (ROOT / document).read_text(encoding="utf-8")
	contracts = (
		("include/uapi/ape_linux.h", "APE_LINUX_A9_TIMER_DIVIDER",
		 r"`APE_LINUX_A9_TIMER_DIVIDER` is ([0-9]+)"),
		("host/module/ape_linux_host.c", "APE_AMISC_MAILBOX0",
		 r"\| Mailbox 0 \| `(0x[0-9a-fA-F]+)`"),
		("host/module/ape_linux_host.c", "APE_AMISC_MAILBOX1",
		 r"\| Mailbox 1 \| `(0x[0-9a-fA-F]+)`"),
	)
	errors = []
	for relative, symbol, pattern in contracts:
		source = (ROOT / relative).read_text(encoding="utf-8")
		defined = re.search(
			rf"^#define\s+{symbol}\s+(0x[0-9a-fA-F]+|[0-9]+)[uU]?\b",
			source, re.MULTILINE)
		documented = re.search(pattern, architecture)
		if (not defined or not documented
				or int(defined[1], 0) != int(documented[1], 0)):
			errors.append(f"{document}: {symbol} must match {relative}")
	return errors


def check_component_reference_coverage():
	"""Require a curated interface-reference entry for every project element."""
	graph = json.loads((ROOT / "docs/traceability.json").read_text(
		encoding="utf-8"))
	navigation = (ROOT / "docs/navigation.dox").read_text(encoding="utf-8")
	errors = []
	project_elements = {
		name for name, element in graph["elements"].items()
		if element["kind"] == "project"
	}
	if project_elements != set(PROJECT_COMPONENT_REFERENCE_PAGES):
		missing = sorted(project_elements - set(PROJECT_COMPONENT_REFERENCE_PAGES))
		stale = sorted(set(PROJECT_COMPONENT_REFERENCE_PAGES) - project_elements)
		errors.append(
			"tests/check_docs.py: component-reference map mismatch; "
			f"missing={missing}, stale={stale}")
	for element, page in PROJECT_COMPONENT_REFERENCE_PAGES.items():
		if f"@page {page} " not in navigation:
			errors.append(
				f"docs/navigation.dox: missing Code Reference page for {element}: "
				f"{page}")
		if f'@subpage {page} "' not in navigation:
			errors.append(
				f"docs/navigation.dox: Code Reference does not index {element}: "
				f"{page}")
	return errors


def check_curated_doxygen_layout():
	"""Keep automatic Doxygen indexes out of the curated page hierarchy."""
	layout = (ROOT / "docs/DoxygenLayout.xml").read_text(encoding="utf-8")
	errors = []
	for tab in ("modules", "classes", "files"):
		pattern = rf'<tab\s+type="{tab}"\s+visible="no"'
		if not re.search(pattern, layout):
			errors.append(
				f"docs/DoxygenLayout.xml: explicitly hide the {tab} index")
	return errors


def check_curated_component_references():
	"""Keep generated function groups equal to traceable implementation entry points."""
	errors = []
	graph = json.loads((ROOT / "docs/traceability.json").read_text(
		encoding="utf-8"))
	target_text = "\n".join(
		target["name"] for target in graph["implementation_targets"].values())
	groups = {
		"ape_service_functions": (
			"group__ape__service__functions.html",
			sorted((ROOT / "host/tools").glob("*.[ch]"))),
		"ape_kmd_functions": (
			"group__ape__kmd__functions.html",
			[ROOT / "host/module/ape_linux_host.c"]),
		"guest_boot_monitor_functions": (
			"group__guest__boot__monitor__functions.html",
			[ROOT / "guest/monitor/console.c"]),
	}
	for group, (page, sources) in groups.items():
		referenced = set(re.findall(
			rf'{re.escape(page)}#([A-Za-z_][A-Za-z0-9_]*)', target_text))
		exposed = set()
		doc_prefix = (rf'/\*\*(?P<doc>(?:(?!\*/).)*?@ingroup\s+'
			      rf'{re.escape(group)}(?:(?!\*/).)*?)\*/\s*')
		pattern = re.compile(
			doc_prefix +
			r'(?P<decl>(?:extern\s+)?(?:static\s+)?[^;{{}}]*?\b'
			r'(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*\((?P<args>.*?)\))',
			re.DOTALL)
		for path in sources:
			source = path.read_text(encoding="utf-8")
			for match in re.finditer(doc_prefix + r'struct\s+(\w+)\s*\{', source, re.DOTALL):
				exposed.add('struct' + match.group(2).replace('_', '__'))
			for match in pattern.finditer(source):
				name = match.group("name")
				doc = match.group("doc")
				declaration = match.group("decl")
				exposed.add(name)
				parameters = [
					parameter for parameter in re.findall(
						r'\b([A-Za-z_][A-Za-z0-9_]*)\s*'
						r'(?:\[[^]]*\])?\s*(?:,|$)', match.group("args"))
					if parameter != "void"
				]
				documented = set(re.findall(
					r'@param(?:\[[^]]+\])?\s+([A-Za-z_][A-Za-z0-9_]*)',
					doc))
				missing = sorted(set(parameters) - documented)
				if missing:
					errors.append(
						f"{path.relative_to(ROOT)}: {name} lacks parameter "
						f"documentation for {missing}")
				returns_void = bool(re.search(
					rf'\bvoid\s+(?:\*\s*)?{re.escape(name)}\s*\(',
					declaration))
				if (not returns_void and "@return" not in doc and
						"__attribute__((noreturn))" not in declaration):
					errors.append(
						f"{path.relative_to(ROOT)}: {name} lacks return-value "
						"documentation")
		if exposed != referenced:
			errors.append(
				f"{group} mismatch; undocumented={sorted(referenced - exposed)}, "
				f"untraced={sorted(exposed - referenced)}")
	return errors


def main():
	errors = []
	markdown = []
	for directory, names, files in os.walk(ROOT):
		names[:] = [name for name in names
		            if name not in {".git", "build", "external"}]
		markdown.extend(Path(directory) / name for name in files
		                if name.endswith(".md"))
	for path in sorted(markdown):
		errors.extend(check_file(path))
		errors.extend(check_stable_page_references(path))
	for path in sorted((ROOT / "docs/architecture").glob("*.md")):
		errors.extend(check_architecture_views(path))
		errors.extend(check_component_abi_types(path))
	errors.extend(check_navigation_lists(ROOT / "docs/navigation.dox"))
	errors.extend(check_stable_page_references(ROOT / "docs/navigation.dox"))
	errors.extend(check_documented_source_pins())
	errors.extend(check_documented_hardware_constants())
	errors.extend(check_documented_layout())
	errors.extend(check_component_reference_coverage())
	errors.extend(check_curated_doxygen_layout())
	errors.extend(check_curated_component_references())
	if errors:
		print("\n".join(errors), file=sys.stderr)
		return 1
	print("Documentation links, source pins, architecture and hardware-interface "
	      "views, dynamic navigation, ABI references, and Mermaid labels: OK")
	return 0


if __name__ == "__main__":
	sys.exit(main())
