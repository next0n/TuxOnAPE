#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise generated-document navigation across Doxygen index shards."""

import contextlib
import io
import json
import html
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "docs"))

from render_html import (  # noqa: E402
	COMPONENT_REFERENCES,
	COMPONENT_REFERENCE_CHILDREN,
	FLAT_COMPONENT_REFERENCES,
	MERMAID_LOADER,
	MERMAID_SCALE_JS,
	FRAGMENT,
	SHARED_ABI_CONTRACTS,
	TRACE_BLOCK,
	add_architecture_traceability,
	add_data_architecture_traceability,
	add_explicit_source_anchors,
	add_heading_ids,
	add_api_navigation_aliases,
	convert_traceability,
	convert_fragment,
	diagram_reference_links,
	process_page,
	curate_component_references,
	curate_source_navigation,
	force_navigation_sync,
	label_pages,
	validate_generated_links,
	rewrite_source_citations,
	validate_reference_traceability,
)
from generate_traceability import (  # noqa: E402
	load_graph,
	render_document,
	required_interface_ids,
	requirement_link,
	provider_section_shortcuts,
	provider_section_users,
	is_feature_requirement,
	resolve_requirement,
	validate_implementation_links,
)


def write_index(path, number, entries):
	"""Write a minimal Doxygen navigation-index shard."""
	lines = [f"var NAVTREEINDEX{number} =", "{"]
	lines.extend(
		f'"{page}":{coordinates}' + ("," if index + 1 < len(entries) else "")
		for index, (page, coordinates) in enumerate(entries)
	)
	lines.extend(["};", ""])
	path.write_text("\n".join(lines), encoding="utf-8")


def main():
	graph = load_graph()
	interfaces, fragments = graph[1], graph[5]
	for document in ('system.md', 'ape-service.md'):
		rendered = render_document(ROOT / 'docs/architecture' / document, *graph)
		if ('**Realizes interfaces**' not in rendered or
				'**Provided interfaces**' in rendered or '**System interfaces**' in rendered):
			raise RuntimeError('Inconsistent feature-to-interface labels in ' + document)
	for document, labels in (
		('system.md', ('Verified by',)),
		('ape-kmd.md', ('Constrained by', 'Constrains features')),
		('linux-kernel.md', ('Required by',)),
	):
		rendered = render_document(ROOT / 'docs/architecture' / document, *graph)
		for label in labels:
			if '**' + label + '**' not in rendered:
				raise RuntimeError('Missing directional traceability label: ' + label)
	for identifier, fragment in fragments.items():
		for requirement in fragment.get('requires', []):
			if is_feature_requirement(requirement):
				continue
			interface = requirement if isinstance(requirement, str) else requirement['interface']
			if interfaces[interface]['kind'] != 'project':
				continue
			if (not isinstance(requirement, dict) or not requirement.get('sections')
					or requirement.get('definitions')):
				raise RuntimeError(identifier + ': project dependency must select provider architecture')
	abi = render_document(ROOT / 'docs/architecture/shared-abi.md', *graph)
	if ('## Feature map' in abi or '## Contract map' in abi or
			'<a id="feature-map"></a>' not in abi or
			'<a id="contract-map"></a>' not in abi):
		raise RuntimeError('Removed maps returned or lost their compatibility anchors')
	for heading, consumer in (
		('Shared-memory map', 'Host APE Service — Boot and Image Handoff'),
		('Ownership model', 'Guest Linux Drivers — Ethernet Endpoint'),
	):
		section = abi.split('### ' + heading + '\n', 1)[1].split('\n### ', 1)[0]
		if ('**Required by**' not in section or consumer not in section
				or '**Downstream — decomposed into**' not in section):
			raise RuntimeError('Static ABI contract lost its users or downstream links')
	for heading, symbol in (
		('Host control, boot, and early diagnostics', 'ape_linux_state'),
		('Boot and early diagnostics structures', 'ape_linux_boot_desc'),
		('Notification structures', 'ape_linux_event'),
	):
		section = abi.split('#### ' + heading + '\n', 1)[1].split('\n#### ', 1)[0]
		if ('@ref ' + symbol not in section or
				'**Required by**' not in section or
				'**Downstream — implemented by**' not in section):
			raise RuntimeError('ABI contract lost its exact definitions or consumer backlink')
	runtime = shutil.which("node") or shutil.which("gjs")
	if runtime:
		script = (ROOT / "docs/navigation-tree.js").read_text(encoding="utf-8")
		script += "\n" + MERMAID_SCALE_JS
		script += "\n" + (ROOT / "tests/navigation_tree_test.js").read_text(encoding="utf-8")
		option = "-e" if Path(runtime).name == "node" else "-c"
		if subprocess.run([runtime, option, script]).returncode:
			raise RuntimeError("navigation JavaScript runtime test failed")
		print("Remembered branches, minimal scrolling, and 80% diagram scaling: OK")
	else:
		print("JavaScript runtime check skipped (node or gjs not installed)")
	# Renaming a page must not discard an explicit legacy heading anchor.
	renamed = add_heading_ids('<h1 id="legacy-title">New Title</h1>')
	if 'id="legacy-title"' not in renamed or 'id="new-title"' not in renamed:
		raise RuntimeError("heading canonicalization discarded the old page anchor")
	legacy_source = '<a id="legacy-title"></a>\n# New Title\n'
	legacy_page = add_explicit_source_anchors(
		'<title>New Title</title><h1>New Title</h1>', legacy_source, "renamed.md")
	if '<title>New Title</title><h1><a id="legacy-title"></a>' not in legacy_page:
		raise RuntimeError("legacy anchor was inserted into metadata instead of its heading")
	# Consumer code implements its own behavior, not the provider's data types.
	consumer = {"consumer": {
		"location": {"document": "docs/architecture/ape-kmd.md"},
		"implemented_by": ["foreign-type"],
	}}
	for link in (
		"shared-abi.md#host-control-boot-and-early-diagnostics",
		"group__shared__abi__host__control__contract.html#structape__linux__boot",
	):
		try:
			with contextlib.redirect_stderr(io.StringIO()) as diagnostic:
				validate_implementation_links(consumer, {"foreign-type": {
					"name": f"[`ape_linux_boot`]({link})",
				}})
		except SystemExit:
			if "use a project dependency" not in diagnostic.getvalue():
				raise RuntimeError("ownership validation failed for an unrelated reason")
		else:
			raise RuntimeError("consumer claimed implementation of a Shared ABI definition")
	definition = {
		"doxygen_ref": "ape_linux_boot", "source": "include/uapi/ape_linux.h",
		"label": "Reset-release request (struct ape_linux_boot)",
	}
	interfaces = {"interface.boot": {
		"name": "Boot ABI", "provider": "abi", "kind": "project",
		"anchor": "interface-boot", "defined_by": [definition],
	}}
	elements = {"abi": {
		"name": "Shared ABI", "document": "docs/architecture/shared-abi.md",
	}}
	requirement = {"interface": "interface.boot", "definitions": ["ape_linux_boot"]}
	identifier, selected = resolve_requirement(requirement, interfaces)
	if identifier != "interface.boot" or selected != [definition]:
		raise RuntimeError("dependency shortcut did not resolve provider definition")
	if required_interface_ids({"requires": [requirement]}) != ["interface.boot"]:
		raise RuntimeError("definition selector changed dependency identity")
	for doxygen, target in ((True, '@ref ape_linux_boot'),
			(False, '../../include/uapi/ape_linux.h')):
		link = requirement_link(
			"docs/architecture/ape-kmd.md", requirement, interfaces, elements, doxygen)
		if ('shared-abi.md#interface-boot' not in link or target not in link or
				'<em>Defined by:</em>' not in link):
			raise RuntimeError("dependency lost interface or definition shortcut")
		if definition["label"] in link:
			raise RuntimeError("dependency shortcut repeats descriptive provider label")
		caption = '"ape_linux_boot"' if doxygen else '[ape_linux_boot]'
		if caption not in link:
			raise RuntimeError("dependency shortcut does not display the target name")
	if '<em>Defined by:</em>' in requirement_link(
			"docs/architecture/ape-kmd.md", "interface.boot", interfaces, elements):
		raise RuntimeError("unselected definitions were added to a dependency")
	provider_interfaces = {'interface.driver': {
		'name': 'Control ABI', 'provider': 'driver', 'kind': 'project',
		'anchor': 'driver-control', 'realized_by': ['driver.boot'],
		'defined_by': [{'document': 'docs/architecture/ape-kmd.md',
			'anchor': 'state-contract', 'label': 'State Contract'}]}}
	provider_elements = {'driver': {'name': 'Driver', 'document': 'docs/architecture/ape-kmd.md'}}
	provider_fragments = {'driver.boot': {
		'name': 'Driver — Boot',
		'location': {'document': 'docs/architecture/ape-kmd.md', 'anchor': 'boot'}}}
	shortcut = {'interface': 'interface.driver', 'sections': ['driver.boot']}
	for doxygen in (False, True):
		link = requirement_link('docs/architecture/ape-service.md', shortcut,
			provider_interfaces, provider_elements, doxygen, provider_fragments)
		if ('ape-kmd.md#driver-control' not in link or '<em>Provider sections:</em>' not in link or
				'ape-kmd.md#boot' not in link or 'group__' in link):
			raise RuntimeError('dependency shortcut lost its provider or crossed into implementation')
	if required_interface_ids({'requires': [shortcut]}) != ['interface.driver']:
		raise RuntimeError('section shortcut changed dependency ownership')
	static_shortcut = dict(shortcut, sections=['state-contract'])
	static_link = requirement_link('docs/architecture/ape-service.md', static_shortcut,
		provider_interfaces, provider_elements, fragments=provider_fragments)
	if 'ape-kmd.md#state-contract' not in static_link or 'Driver — State Contract' not in static_link:
		raise RuntimeError('static provider contract section was not resolved')
	usage_fragments = dict(provider_fragments, consumer={
		'location': {'document': 'docs/architecture/ape-service.md', 'anchor': 'boot'},
		'requires': [dict(shortcut, sections=['driver.boot', 'state-contract'])]})
	users = provider_section_users(usage_fragments, provider_interfaces, provider_elements)
	for anchor in ('boot', 'state-contract'):
		if users.get(('docs/architecture/ape-kmd.md', anchor)) != ['consumer']:
			raise RuntimeError('provider section lost its derived reverse dependency')
	for selectors in ([], ['missing'], ['driver.boot', 'driver.boot'], 'driver.boot', ['ape_ioctl_boot']):
		try:
			provider_section_shortcuts(dict(shortcut, sections=selectors),
				provider_interfaces, provider_elements, provider_fragments)
		except ValueError:
			pass
		else:
			raise RuntimeError('invalid provider section shortcut was accepted')
	foreign = {'driver.boot': dict(provider_fragments['driver.boot'],
		location={'document': 'docs/architecture/ape-service.md'})}
	try:
		provider_section_shortcuts(shortcut, provider_interfaces, provider_elements, foreign)
	except ValueError:
		pass
	else:
		raise RuntimeError('consumer section was accepted as a provider section')
	for selectors in (["missing"], ["ape_linux_boot", "ape_linux_boot"], [], "ape_linux_boot"):
		try:
			resolve_requirement({"interface": "interface.boot", "definitions": selectors}, interfaces)
		except ValueError:
			pass
		else:
			raise RuntimeError("invalid dependency definition selector was accepted")
	ambiguous = {"interface.boot": dict(interfaces["interface.boot"],
		defined_by=[definition, dict(definition, label="Another label")])}
	try:
		resolve_requirement(requirement, ambiguous)
	except ValueError:
		pass
	else:
		raise RuntimeError("ambiguous provider definition was accepted")
	if "https://" in MERMAID_LOADER or 'src="mermaid.min.js"' not in MERMAID_LOADER:
		raise RuntimeError("generated Mermaid loader is not self-contained")
	if "interface-label" not in MERMAID_LOADER or \
			"label.style.fontStyle = 'italic'" not in MERMAID_LOADER:
		raise RuntimeError("Mermaid interface-label styling is missing")
	if "messageAlign: 'left'" not in MERMAID_LOADER:
		raise RuntimeError("Mermaid sequence messages are not left-aligned")
	if "diagram.classList.add('mermaid-sequence')" not in MERMAID_LOADER:
		raise RuntimeError("Mermaid sequences do not retain their natural width")
	note = 'sequenceDiagram\nparticipant A\nNote over A: Ref: Architecture — NFS-root Boot'
	links = diagram_reference_links(note)
	if links != {'Ref: Architecture — NFS-root Boot': 'architecture_system.html#nfs-root-boot'}:
		raise RuntimeError('diagram reference did not resolve to the canonical page and anchor')
	fragment = '<div class="fragment">' + ''.join(
		'<div class="line">' + html.escape(line) + '</div>' for line in note.splitlines()
	) + '</div><!-- fragment -->'
	rendered_note = convert_fragment(FRAGMENT.search(fragment))
	if 'data-note-links=' not in rendered_note or 'architecture_system.html#nfs-root-boot' not in rendered_note:
		raise RuntimeError('diagram lost its link metadata')
	if 'linkMermaidNotes(diagram);' not in MERMAID_LOADER or "securityLevel: 'strict'" not in MERMAID_LOADER:
		raise RuntimeError('note links bypassed the strict Mermaid rendering path')
	with tempfile.TemporaryDirectory(prefix='ape-diagram-loader-') as directory:
		source = Path(directory) / 'source.md'
		source.write_text('# Diagram\n')
		page = Path(directory) / 'diagram.html'
		page.write_text('<html><head></head><body><h1>Diagram</h1>' + fragment + '</body></html>')
		if process_page(page, str(source)) != 1 or MERMAID_LOADER not in page.read_text():
			raise RuntimeError('diagram metadata prevented Mermaid loader injection')
		first = page.read_text()
		if process_page(page, str(source)) != 1 or page.read_text() != first:
			raise RuntimeError('diagram page processing is not repeatable')
	layout = (ROOT / "docs/DoxygenLayout.xml").read_text(encoding="utf-8")
	if '<tab type="modules" visible="no"' not in layout:
		raise RuntimeError("automatic Source Modules navigation is not disabled")

	hardware_trace = TRACE_BLOCK.search(
		'<blockquote class="doxtable"><p><b>Constrains features</b></p>'
		'<ul><li>Feature</li></ul><p><b>Hardware references</b></p>'
		'<ul><li>Register specification</li></ul></blockquote>')
	rendered_trace = convert_traceability(hardware_trace) if hardware_trace else ""
	if ('<details class="traceability">' not in rendered_trace or
			"Register specification" not in rendered_trace):
		raise RuntimeError("hardware-contract traceability is not collapsible")
	interface_trace = TRACE_BLOCK.search(
		'<blockquote class="doxtable"><p><b>Required by</b></p>'
		'<ul><li>Feature</li></ul></blockquote>')
	rendered_trace = convert_traceability(interface_trace) if interface_trace else ""
	if '<details class="traceability">' not in rendered_trace:
		raise RuntimeError("external-interface traceability is not collapsible")

	for relation in ('Requires', 'Verified by', 'Upstream — result of'):
		quote = (f'<blockquote class="doxtable"><p><b>{relation}</b></p>'
		         '<ul><li>Target</li></ul></blockquote>')
		rendered = convert_traceability(TRACE_BLOCK.search(quote))
		if ('<details class="traceability"><summary>Traceability</summary>' not in rendered or
				f'<b>{relation}</b>' not in rendered):
			raise RuntimeError(f'{relation} did not use the standard disclosure')
	note = '<blockquote class="doxtable"><p><b>Example</b></p></blockquote>'
	if convert_traceability(TRACE_BLOCK.search(note)) != note:
		raise RuntimeError('an ordinary quote became a traceability disclosure')

	explicit_source = '<a id="parse_start"></a>\n### `parse_start()`\n'
	external_heading = (
		'<h3 class="doxsection" id="autotoc_md42">'
		'<span class="permalink">&#9670;</span><code>parse_start()</code></h3>'
	)
	anchored = add_explicit_source_anchors(
		external_heading, explicit_source, "implementation.md")
	if '<a id="parse_start"></a><code>parse_start()</code>' not in anchored:
		raise RuntimeError("source-owned anchor was not materialized")

	alias_source = (
		'<a id="ape_ioctl_stop"></a>\n'
		'<a id="ape_stop_locked"></a>\n'
		'### `ape_ioctl_stop()` and `ape_stop_locked()`\n')
	alias_heading = (
		'<h3 class="doxsection" id="autotoc_md43">'
		'<code>ape_ioctl_stop()</code> and '
		'<code>ape_stop_locked()</code></h3>')
	anchored = add_explicit_source_anchors(
		alias_heading, alias_source, "implementation.md")
	if ('<a id="ape_ioctl_stop"></a><a id="ape_stop_locked"></a>'
			not in anchored):
		raise RuntimeError("source-owned alias anchors were not materialized")

	new_doxygen_heading = (
		'<h3 class="doxsection"><a class="anchor" id="autotoc_md42"></a>'
		'<code>parse_start()</code></h3>'
	)
	stable_heading = add_heading_ids(new_doxygen_heading)
	if '<h3 class="doxsection" id="parse_start">' not in stable_heading:
		raise RuntimeError("newer-Doxygen heading did not receive a stable ID")

	with tempfile.TemporaryDirectory(
			prefix="tuxonape-traceability-test.") as directory:
		html_dir = Path(directory)
		function_page = "group__ape__kmd__functions.html"
		(html_dir / function_page).write_text(
			'<a class="function-alias" id="ape_configure_clocks"></a>'
			'<h2 class="memtitle">ape_configure_clocks()</h2>'
			'<div class="memitem"><div class="memdoc"><p>description</p>'
			'<dl class="params"><dt>Parameters</dt><dd>input</dd></dl>'
			'<dl class="section return"><dt>Returns</dt><dd>0</dd></dl>'
			'</div></div>',
			encoding="utf-8")
		count = add_architecture_traceability(
			html_dir,
			{(function_page, "ape_configure_clocks"): [
				("architecture_ape_kmd.html#clock-and-reset-contract",
				 "Host APE Kernel Driver — Clock and Reset Contract"),
			]},

		)
		if count != 1:
			raise RuntimeError("generated architecture link count is incorrect")
		function_document = (html_dir / function_page).read_text(
			encoding="utf-8")
		if ("<dt>Implements</dt>" not in function_document or
				"#clock-and-reset-contract" not in function_document or
				'<details class="traceability">' in function_document):
			raise RuntimeError("function architecture link was not generated")
		if not (function_document.index('description') <
				function_document.index('<dt>Implements</dt>') <
				function_document.index('<dt>Parameters</dt>')):
			raise RuntimeError("function traceability precedes its description")
		(html_dir / function_page).unlink()
		implementation = html_dir / 'implementation_ape_linux.html'
		implementation.write_text(
			'<div class="textblock"><h3><a id="parse_start"></a>parse_start()</h3>'
			'<p>Policy description and inputs.</p><h3 id="next">Next function</h3>'
			'<p>Other description.</p></div>', encoding='utf-8')
		add_architecture_traceability(html_dir, {
			('implementation_ape_linux.html', 'parse_start'): [
				('architecture_ape_service.html#clock-policy', 'Clock policy')]})
		document = implementation.read_text(encoding='utf-8')
		if not (document.index('</h3>') < document.index('<details class="traceability">') <
				document.index('<p><b>Implements</b></p>') < document.index('Policy description') <
				document.index('id="next"')):
			raise RuntimeError('script traceability must precede the section description')
		(html_dir / function_page).write_text(
			'<a class="function-alias" id="untraced_helper"></a>'
			'<h2 class="memtitle">untraced_helper()</h2>'
			'<div class="memitem"><div class="memdoc">description</div></div>',
			encoding="utf-8")
		try:
			add_architecture_traceability(html_dir, {})
		except RuntimeError as error:
			if "documented functions lack traceability" not in str(error):
				raise
		else:
			raise RuntimeError("untraced documented function was accepted")

	with tempfile.TemporaryDirectory(prefix="tuxonape-data-links.") as directory:
		html_dir = Path(directory)
		page = "group__shared__abi__ethernet__contract.html"
		(html_dir / "architecture_test.html").write_text(
			'<h1 id="component">Component</h1><h3 id="allocation">Allocation</h3>'
			f'<a href="{page}#structape__net__shared">shared</a>'
			'<h3 id="queue">Queue</h3>'
			f'<a href="{page}#structape__net__desc">descriptor</a>'
			'<h3 id="interfaces">Interfaces</h3><a id="interface-abi-ethernet"></a>'
			f'<a href="{page}#gaenum">enum</a>'
			'<h3 id="alias">Alias</h3>'
			f'<a href="{page}#gatypedef">typedef</a>',
			encoding="utf-8")
		(html_dir / "architecture_consumer.html").write_text(
			'<h1 id="consumer">Consumer</h1><h3 id="boot">Boot</h3>'
			f'<a href="{page}#structape__net__shared">required layout</a>',
			encoding="utf-8")
		(html_dir / page).write_text(
			'<a id="structape__net__shared"></a><h2 class="memtitle">shared</h2>'
			'<div class="memdoc"><div class="textblock"><p>Shared description.</p>'
			'</div><table><tr><td>Fields</td></tr></table></div>'
			'<a id="structape__net__desc"></a><h2 class="memtitle">desc</h2>'
			'<div class="memdoc"><p>Descriptor description.</p></div>'
			'<a id="gaenum"></a><h2 class="memtitle">enum kind</h2>'
			'<div class="memdoc"><p>Enum description.</p><table></table></div>'
			'<a id="gatypedef"></a><h2 class="memtitle">typedef kind_t</h2>'
			'<div class="memdoc"><p>Typedef description.</p></div>',
			encoding="utf-8")
		count = add_data_architecture_traceability(
			html_dir, {
				"architecture_test.html": "docs/architecture/shared-abi.md",
				"architecture_consumer.html": "docs/architecture/ape-kmd.md",
			})
		result = (html_dir / page).read_text(encoding="utf-8")
		shared, rest = result.split('<a id="structape__net__desc">')
		descriptor, rest = rest.split('<a id="gaenum">')
		enumeration, typedef = rest.split('<a id="gatypedef">')
		if (count != 4 or '#allocation' not in shared or '#queue' in shared or
				'#queue' not in descriptor or '#allocation' in descriptor):
			raise RuntimeError("data-type reverse links are not section-specific")
		if ('#interface-abi-ethernet' not in enumeration or '#alias' in enumeration or
				'#alias' not in typedef or '#interface-abi-ethernet' in typedef or
				'architecture_test.html#interfaces' in enumeration):
			raise RuntimeError("enum/typedef reverse links are not section-specific")
		if not (shared.index('Shared description.') <
				shared.index('<dt>Implements</dt>') < shared.index('<table>')):
			raise RuntimeError("data-type reverse links precede the description")
		owned, consumed = shared.split('<dt>Required by</dt>')
		if ('<details class="traceability">' in shared or
				'#boot' in owned or '#boot' not in consumed or '#allocation' in consumed):
			raise RuntimeError("consumer dependency was classified as implementation")

	with tempfile.TemporaryDirectory(prefix="tuxonape-render-test.") as directory:
		html_dir = Path(directory)
		# Real 1.9-style heading whitespace must not leak into JS literals.
		(html_dir / "index.html").write_text(
			'<h1 id="tuxonape"><a class="anchor" id="autotoc_md0"></a>\n'
			'TuxOnAPE &quot;Guide&quot; &amp; API</h1>', encoding="utf-8")
		(html_dir / "verification_documentation.html").write_text(
			'<h1 id="verification">Verification</h1>',
			encoding="utf-8")
		nav_data = html_dir / "navtreedata.js"
		nav_data.write_text(
			'[ "Old title", "index.html", null ]', encoding="utf-8")
		verification_data = html_dir / "curated_page.js"
		verification_data.write_text(
			'[ "Old verification label", "verification_documentation.html", null ]',
			encoding="utf-8")
		label_pages(html_dir)
		label = json.loads(nav_data.read_text(encoding="utf-8"))[0]
		if label != 'TuxOnAPE "Guide" & API':
			raise RuntimeError("navigation label whitespace or escaping is incorrect")
		if '"Verification"' not in verification_data.read_text(
				encoding="utf-8"):
			raise RuntimeError("verification page label was not applied")

		modern_navtree = """function cachedLink()
{
  if (localStorageSupported()) {
    return window.localStorage.getItem('navpath');
  } else {
    return false;
  }
}

function initNavTree(toroot,relpath)
{
  if (loadTriggered) { // load before ready
    navTo(o,toroot,hashUrl(),relpath);
    showRoot();
  } else { // ready before load
    loadObject  = o;
    loadToRoot  = toroot;
    loadUrl     = hashUrl();
    loadRelPath = relpath;
    readyTriggered=true;
  }
}
function showRoot()
{
  centerTheTree();
}
"""
		(html_dir / "navtree.js").write_text(
			modern_navtree, encoding="utf-8")
		force_navigation_sync(html_dir)
		modern_navtree = (html_dir / "navtree.js").read_text(encoding="utf-8")
		if "return false;" in modern_navtree:
			raise RuntimeError("nested cachedLink implementation was not replaced")
		if "if (loadTriggered)" in modern_navtree:
			raise RuntimeError("navigation remains coupled to window load")
		if "navTo(o,toroot,hashUrl(),relpath);" not in modern_navtree:
			raise RuntimeError("navigation initialization was removed")
		if 'restoreDocumentationTree(o, o.node, function ()' not in modern_navtree:
			raise RuntimeError("branch preferences are not restored before selection")
		if 'centerTheTree' in modern_navtree or 'showDocumentationSelection();' not in modern_navtree:
			raise RuntimeError("sidebar selection still recenters the tree")

		write_index(html_dir / "navtreeindex0.js", 0, (
			("source_ape_service.html", "[5,0]"),
			("source_a9_software.html", "[5,1]"),
			("ape_service_api.html", "[4,0]"),
			("ape_kmd_api.html", "[4,1]"),
			("a9_boot_monitor_api.html", "[4,2]"),
			("a9_linux_api.html", "[4,3]"),
			("a9_userspace_api.html", "[4,4]"),
			("ubuntu_userspace_api.html", "[4,5]"),
		))
		write_index(html_dir / "navtreeindex1.js", 1, (
			("shared_abi_api.html", "[4,6]"),
		))

		pages = set()
		pages.update(('source_ape_service.html', 'source_a9_software.html',
		              'developer_reference.html'))
		(html_dir / 'source_a9_linux.html').write_text('<h2 id="patches">Patches</h2>')
		nav_data.write_text('var NAVTREE = ' + json.dumps([
			['Project', 'index.html', [
				['Development Reference', 'developer_reference.html', 'developer_reference'],
				['Guest Linux source', 'source_a9_linux.html', None],
			]]]) + ';\nvar NAVTREEINDEX = [];')
		curate_source_navigation(html_dir)
		curate_source_navigation(html_dir)
		if 'source_a9_linux.html' in nav_data.read_text():
			raise RuntimeError('unparented source page leaked into top-level navigation')
		for parent, (function_page, _label) in \
				COMPONENT_REFERENCES.items():
			pages.update((parent, function_page))
		for children in COMPONENT_REFERENCE_CHILDREN.values():
			pages.update(page for page, _label in children)
		for legacy, (page, _label) in FLAT_COMPONENT_REFERENCES.items():
			pages.update((legacy, page))
		pages.update(parent for parent, _label in SHARED_ABI_CONTRACTS)
		pages.add("shared_abi_api.html")
		for page in pages:
			(html_dir / page).write_text("<html></html>\n", encoding="utf-8")
		function_page = 'group__ape__service__functions.html'
		(html_dir / function_page).write_text(
			'<h2 class="memtitle">ExampleStruct</h2><div class="memdoc">Type</div>'
			'<h2 class="memtitle">ape_device_open()</h2><div class="memdoc">Function</div>',
			encoding='utf-8')
		(html_dir / "implementation_ape_linux.html").write_text(
			'<html><h2 id="parse_start">parse_start</h2></html>\n',
			encoding="utf-8")
		(html_dir / "api_reference.js").write_text(
			'var api_reference = [\n' + ',\n'.join(
				f'[ "Component", "{parent}", null ]'
				for parent in dict.fromkeys(
					list(COMPONENT_REFERENCES) + list(FLAT_COMPONENT_REFERENCES) +
					['shared_abi_api.html'])) + '\n];\n',
			encoding="utf-8")
		curate_component_references(html_dir)
		document = (html_dir / function_page).read_text(encoding='utf-8')
		if not (document.index('ExampleStruct') < document.index('class="function-alias"') <
				document.index('<h2 class="memtitle">ape_device_open()')):
			raise RuntimeError('function alias crossed a preceding struct heading')
		try:
			validate_reference_traceability(html_dir, [function_page])
		except RuntimeError as error:
			if 'lacks upstream traceability' not in str(error):
				raise
		else:
			raise RuntimeError('untraced published definitions passed coverage validation')
		orphan = html_dir / 'structprivate__helper.html'
		orphan.write_text('<html>Private helper</html>', encoding='utf-8')
		try:
			validate_reference_traceability(html_dir)
		except RuntimeError as error:
			if 'standalone types escaped' not in str(error):
				raise
		else:
			raise RuntimeError('orphaned private type escaped reference curation')
		orphan.unlink()
		service_tree = (html_dir / "ape_service_api.js").read_text(encoding="utf-8")
		children = json.loads(service_tree.split('=', 1)[1].strip().rstrip(';'))
		if children != [
			["apectl C Functions", "group__ape__service__functions.html", None],
			["ape-linux Commands and Functions", "implementation_ape_linux.html", None],
			["APE Diagnostic Commands and Guest Init", "implementation_diagnostics.html", None],
		]:
			raise RuntimeError("service navigation lost or renamed an owned reference")
		root_tree = (html_dir / "api_reference.js").read_text(encoding="utf-8")
		if '"shared_abi_api.html", "shared_abi_api"' not in root_tree:
			raise RuntimeError("Shared ABI navigation is still a leaf")
		for legacy, (page, _label) in FLAT_COMPONENT_REFERENCES.items():
			if legacy in root_tree or page not in root_tree:
				raise RuntimeError("single-child wrapper remains in the sidebar")
			if 'location.replace' not in (html_dir / legacy).read_text(encoding="utf-8"):
				raise RuntimeError("legacy wrapper URL lost its redirect")

		count = add_api_navigation_aliases(html_dir)
		second = (html_dir / "navtreeindex1.js").read_text(encoding="utf-8")
		first = (html_dir / "navtreeindex0.js").read_text(encoding="utf-8")
		combined = first + second
		for target in ('source_a9_linux.html', 'source_a9_linux.html#patches'):
			if f'"{target}":[5, 1]' not in combined:
				raise RuntimeError('focused source page does not select its source-guide parent')
		for target in ("implementation_ape_linux.html", "implementation_ape_linux.html#parse_start"):
			if f'"{target}":[4, 0, 1]' not in combined:
				raise RuntimeError("ape-linux page/anchor does not select its sidebar entry")
		if '"group__shared__abi__host__control__contract.html":[4, 6, 0]' not in first:
			raise RuntimeError("shared-ABI alias was not added to its index shard")
		if '"group__ape__kmd__functions.html":[4, 1]' not in combined:
			raise RuntimeError("flattened KMD reference still selects its removed child")
		(html_dir / "link-target.html").write_text(
			'<a id="valid-anchor"></a>\n', encoding="utf-8")
		(html_dir / "link-source.html").write_text(
			'<a href="link-target.html#valid-anchor">valid</a>\n',
			encoding="utf-8")
		validate_generated_links(html_dir, required_pages=())
		dts_citation = '<a href="../../guest/dtb/tegra210-ape.dts">DTS</a>'
		source_page = rewrite_source_citations(
			dts_citation, "docs/architecture/a9-linux.md", "architecture_a9_linux.html")
		if source_page != '<a href="implementation_a9_linux.html#device-tree-input">DTS</a>':
			raise RuntimeError("DTS citation did not resolve to its Code Reference")
		test_citation = '<a href="../../tests/check_abi.py"><code>check_abi.py</code></a>'
		if rewrite_source_citations(test_citation, "docs/verification/components.md",
					   "verification_component_design.html") != '<code>check_abi.py</code>':
			raise RuntimeError("test source citation did not preserve the file identifier")
		obsolete_child = html_dir / "obsolete_child.js"
		(html_dir / 'note-links.html').write_text(
			'<pre data-note-links="' + html.escape(json.dumps({
				'Ref: target': 'link-target.html#valid-anchor'}), quote=True) + '"></pre>')
		validate_generated_links(html_dir, required_pages=())
		(html_dir / 'note-links.html').write_text(
			'<pre data-note-links="' + html.escape(json.dumps({
				'Ref: target': 'link-target.html#missing-anchor'}), quote=True) + '"></pre>')
		try:
			validate_generated_links(html_dir, required_pages=())
		except RuntimeError as error:
			if 'missing generated anchor' not in str(error):
				raise
		else:
			raise RuntimeError('broken diagram-note link was not rejected')
		(html_dir / 'note-links.html').unlink()
		obsolete_child.write_text(
			'var obsolete_child = [["Engineering Records", "index.html", null]];',
			encoding="utf-8")
		try:
			validate_generated_links(html_dir, required_pages=())
		except RuntimeError as error:
			if "obsolete navigation entry" not in str(error):
				raise
		else:
			raise RuntimeError("obsolete child navigation was not rejected")
		obsolete_child.unlink()
		(html_dir / "link-source.html").write_text(
			'<a href="link-target.html#missing-anchor">broken</a>\n',
			encoding="utf-8")
		try:
			validate_generated_links(html_dir, required_pages=())
		except RuntimeError as error:
			if "missing generated anchor" not in str(error):
				raise
		else:
			raise RuntimeError("broken generated link was not rejected")
		(html_dir / "link-source.html").write_text(
			'<a href="link-target.html#valid-anchor">valid</a>\n',
			encoding="utf-8")
		(html_dir / "broken_navigation.js").write_text(
			'var broken_navigation =\n[["Broken", "missing.html", null]];\n',
			encoding="utf-8")
		try:
			validate_generated_links(html_dir, required_pages=())
		except RuntimeError as error:
			if "broken_navigation.js: missing target page" not in str(error):
				raise
		else:
			raise RuntimeError("broken navigation target was not rejected")
		print(f"Multi-shard API navigation: {count} aliases: OK")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
