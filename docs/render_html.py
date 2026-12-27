#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Enhance traceability and Mermaid diagrams in Doxygen's generated HTML.

Doxygen 1.8 renders fenced Mermaid blocks as ordinary source fragments.  Keep
the Markdown useful on repository hosts, then convert only generated fragments
whose first line is a Mermaid diagram declaration.  The generated pages load a
vendored, pinned Mermaid release; if browser execution fails, the readable
diagram source remains visible as the fallback.
"""

import argparse
import bisect
import html
import json
import posixpath
import re
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

from page_ids import PAGE_SOURCES


# Focused READMEs are reached through these source-guide landing pages, not
# independent sidebar entries. Derive the list from the maintained page map.
SOURCE_GUIDE_PARENTS = {
	page: ("source_ape_service.html" if source.startswith("host/")
	       else "source_a9_software.html")
	for page, source in PAGE_SOURCES.items()
	if source not in ("host/README.md", "guest/README.md") and
	(source.startswith(("host/", "guest/")) or source == "diagnostic/README.md")
}


def curate_source_navigation(html_dir):
	"""Hide Doxygen's unparented source-page suffix without moving curated nodes."""
	path = html_dir / "navtreedata.js"
	document = path.read_text(encoding="utf-8")
	match = re.search(r'(var NAVTREE\s*=\s*)(\[.*?\])(\s*;)', document, re.DOTALL)
	if not match:
		raise RuntimeError("unexpected generated NAVTREE format")
	tree = json.loads(match.group(2))
	children = tree[0][2]
	retained = [node for node in children if node[1] not in SOURCE_GUIDE_PARENTS]
	# Doxygen appends unparented pages after explicitly ordered subpages.
	# Fail rather than silently invalidate coordinates if that changes.
	if retained != children[:len(retained)]:
		raise RuntimeError("unparented source pages interrupt the curated navigation order")
	tree[0][2] = retained
	path.write_text(document[:match.start(2)] + json.dumps(tree, indent=2) +
	                document[match.end(2):], encoding="utf-8")


FRAGMENT = re.compile(
	r'<div class="fragment">(?P<body>.*?)</div><!-- fragment -->',
	re.DOTALL,
)
LINE = re.compile(r'<div class="line">(.*?)</div>', re.DOTALL)
TAG = re.compile(r'<[^>]+>')
MERMAID_START = ("flowchart ", "graph ", "sequenceDiagram", "stateDiagram")
TRACE_BLOCK = re.compile(
	r'<blockquote class="doxtable">(?P<body>.*?)</blockquote>',
	re.DOTALL,
)
HEADING = re.compile(
	r'<h(?P<level>[1-6])(?P<attrs>[^>]*)>(?P<body>.*?)</h(?P=level)>',
	re.DOTALL,
)
MARKDOWN_HREF = re.compile(
	r'href="(?P<path>[^"#]+\.md)(?P<fragment>#[^"]*)?"'
)
SOURCE_ANCHOR_HEADING = re.compile(
	r'(?P<anchors>(?:<a id="[A-Za-z][A-Za-z0-9_.:-]*"></a>\s*\n)+)'
	r'#{1,6}\s+(?P<title>[^\n]+)'
)
SOURCE_ANCHOR = re.compile(r'<a id="([A-Za-z][A-Za-z0-9_.:-]*)"></a>')
MERMAID_SCALE_JS = """function scaleMermaidDiagram(diagram) {
  const svg = diagram.querySelector('svg');
  if (!svg || !svg.viewBox) return;
  const box = svg.viewBox.baseVal;
  if (!(box.width > 0 && box.height > 0)) return;
  const scale = 0.8;
  svg.style.width = `${box.width * scale}px`;
  svg.style.height = 'auto';
}
"""
MERMAID_NOTE_LINKS_JS = """function linkMermaidNotes(diagram) {
  const links = JSON.parse(diagram.dataset.noteLinks || '{}');
  for (const label of diagram.querySelectorAll('svg .noteText tspan')) {
    const href = links[label.textContent.trim()];
    if (!href || label.parentNode.localName === 'a') continue;
    const anchor = document.createElementNS('http://www.w3.org/2000/svg', 'a');
    anchor.setAttribute('href', href);
    anchor.setAttribute('tabindex', '0');
    anchor.setAttribute('style', 'fill: #004b93; text-decoration: underline; cursor: pointer');
    label.parentNode.insertBefore(anchor, label);
    anchor.appendChild(label);
  }
}
"""
MERMAID_LOADER = """<script src="mermaid.min.js"></script>
<script>
mermaid.initialize({
  startOnLoad: false,
  securityLevel: 'strict',
  layout: 'elk',
  look: 'classic',
  htmlLabels: true,
  theme: 'base',
  themeVariables: {
    fontFamily: 'Arial, Helvetica, sans-serif',
    fontSize: '16px',
    primaryColor: '#e3f2fd',
    primaryTextColor: '#004b93',
    primaryBorderColor: '#c7d9e8',
    lineColor: '#8b8f94',
    secondaryColor: '#f6faff',
    tertiaryColor: '#ffffff',
    clusterBkg: '#ffffff',
    clusterBorder: '#e5e8eb',
    edgeLabelBackground: '#f6faff'
  },
  themeCSS: `
    .edgeLabel {
      font-weight: 600;
    }
    .nodeLabel, .nodeLabel p, .nodeLabel span {
      font-weight: 600 !important;
    }
    .nodeLabel p {
      line-height: 1.2;
      margin: 0;
    }
    .edgeLabel p {
      background-color: #f6faff;
      border: 1px solid #c7d9e8;
      border-radius: 999px;
      line-height: 1.25;
      margin: 0;
      padding: 4px 10px;
    }
  `,
  flowchart: {
    curve: 'basis',
    wrappingWidth: 180,
    minNodeWidth: 150,
    padding: 15,
    nodeSpacing: 40,
    rankSpacing: 50,
    useMaxWidth: false
  },
  sequence: {
    useMaxWidth: false,
    diagramMarginX: 30,
    diagramMarginY: 20,
    actorMargin: 60,
    messageMargin: 35,
    messageAlign: 'left'
  }
});

""" + MERMAID_SCALE_JS + MERMAID_NOTE_LINKS_JS + """
async function renderMermaidDiagrams() {
  let index = 0;
  for (const diagram of document.querySelectorAll('pre.mermaid')) {
    try {
      if (diagram.textContent.trimStart().startsWith('sequenceDiagram')) {
        diagram.classList.add('mermaid-sequence');
      }
      const result = await mermaid.render(
        `tuxonape-mermaid-${index++}`,
        diagram.textContent
      );
      diagram.innerHTML = result.svg;
      linkMermaidNotes(diagram);
      scaleMermaidDiagram(diagram);
      for (const label of diagram.querySelectorAll('svg text')) {
        const value = label.textContent;
        if (value.startsWith('<i>') && value.endsWith('</i>')) {
          label.textContent = value.slice(3, -4);
          label.classList.add('interface-label');
          label.style.fontStyle = 'italic';
        }
      }
      if (result.bindFunctions) {
        result.bindFunctions(diagram);
      }
    } catch (error) {
      console.error('Unable to render Mermaid diagram', error);
    }
  }
  if (window.location.hash) {
    const target = document.getElementById(window.location.hash.substring(1));
    if (target) {
      requestAnimationFrame(() => target.scrollIntoView());
    }
  }
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', renderMermaidDiagrams);
} else {
  renderMermaidDiagrams();
}
</script>
"""

PAGE_SOURCES = {"index.html": "README.md", **PAGE_SOURCES}
SOURCE_PAGES = {source: output for output, source in PAGE_SOURCES.items()}
TRACEABILITY_MANIFEST = Path(__file__).with_name("traceability.json")
MARKDOWN_TARGET = re.compile(r'\[[^\]]+\]\(([^)]+)\)')

SHARED_ABI_NAVIGATION_TYPES = {
	"group__shared__abi__host__control__contract.html": (
		("ape__linux__info", "Capabilities, state, resources, and clock rates"),
		("ape__linux__reg__read", "Allowlisted register-read request"),
		("ape__linux__alloc__ram", "A9 RAM and DMA-buf allocation"),
		("ape__linux__boot", "Validated reset-release request"),
		("ape__linux__eventfd", "Eventfd registration"),
		("ape__linux__event", "Pending-event snapshot"),
		("ape__linux__kick", "Host-to-A9 doorbell request"),
		("ape__linux__boot__desc", "Monitor Linux handoff descriptor"),
		("ape__linux__crash__record", "Reset-stage exception record"),
	),
	"group__shared__abi__console__contract.html": (
		("ape__linux__console__shared",
		 "Bidirectional byte-ring configuration and indices"),
	),
	"group__shared__abi__ethernet__contract.html": (
		("ape__net__shared", "Versioned Ethernet transport layout"),
		("ape__net__desc", "Fixed-slot frame descriptor"),
		("ape__net__index", "Queue position and traffic counters"),
		("ape__net__status", "Host or guest link status"),
	),
	"group__shared__abi__lifecycle__contract.html": (
		("ape__control__shared", "Sequenced command and guest state channel"),
	),
	"group__shared__abi__services__contract.html": (
		("ape__services__shared", "Stable time snapshot and entropy ring"),
	),
	"group__shared__abi__crash__contract.html": (
		("ape__crash__shared", "Linux oops and panic snapshot"),
	),
}

SHARED_ABI_CONTRACTS = (
	("group__shared__abi__host__control__contract.html", "Host Control and Boot"),
	("group__shared__abi__console__contract.html", "Console Transport"),
	("group__shared__abi__ethernet__contract.html", "Ethernet Transport"),
	("group__shared__abi__lifecycle__contract.html", "Lifecycle Control"),
	("group__shared__abi__services__contract.html", "Time and Entropy"),
	("group__shared__abi__crash__contract.html", "Crash Reporting"),
)

LEGACY_SHARED_ABI_PAGES = (
	"shared_abi_host_control", "shared_abi_console", "shared_abi_ethernet",
	"shared_abi_lifecycle", "shared_abi_services", "shared_abi_crash",
)

COMPONENT_REFERENCES = {
	"ape_service_api.html": (
		"group__ape__service__functions.html",
		"apectl C Functions",
	),
	"ape_kmd_api.html": (
		"group__ape__kmd__functions.html",
		"Function Reference",
	),
	"a9_boot_monitor_api.html": (
		"group__guest__boot__monitor__functions.html",
		"Function Reference",
	),
}

COMPONENT_REFERENCE_CHILDREN = {
	parent: (reference,) for parent, reference in COMPONENT_REFERENCES.items()
}
COMPONENT_REFERENCE_CHILDREN["ape_service_api.html"] += (
	("implementation_ape_linux.html", "ape-linux Commands and Functions"),
	("implementation_diagnostics.html", "APE Diagnostic Commands and Guest Init"),
)

FLAT_COMPONENT_REFERENCES = {
	"ape_kmd_api.html": ("group__ape__kmd__functions.html", "Host APE Kernel Driver"),
	"a9_boot_monitor_api.html": (
		"group__guest__boot__monitor__functions.html", "Guest Boot Monitor"),
	"a9_linux_api.html": ("implementation_a9_linux.html", "Guest Linux Drivers"),
	"a9_userspace_api.html": (
		"implementation_a9_userspace.html", "Guest Buildroot Userspace"),
	"ubuntu_userspace_api.html": (
		"implementation_ubuntu_userspace.html", "Guest Ubuntu Userspace"),
}

IMPLEMENTATION_PAGES = {
	page for page, source in PAGE_SOURCES.items()
	if source.startswith('docs/implementation/')
}

def architecture_target(fragment):
	"""Return the generated link and label for one traceability fragment."""
	location = fragment["location"]
	page = SOURCE_PAGES.get(location["document"])
	if not page:
		raise RuntimeError(
			f"traceability fragment has no generated page: {location['document']}")
	return (f"{page}#{location['anchor']}", fragment["name"])


def load_architecture_traceability():
	"""Derive reverse Code Reference links from the traceability manifest."""
	data = json.loads(TRACEABILITY_MANIFEST.read_text(encoding="utf-8"))
	fragments = data["fragments"]
	targets = data["implementation_targets"]
	function_pages = {
		function_page
		for function_page, _label in COMPONENT_REFERENCES.values()
	}
	function_refs = {}

	for fragment in fragments.values():
		if not fragment.get("implemented_by"):
			continue
		architecture = architecture_target(fragment)
		for target_id in fragment.get("implemented_by", []):
			target = targets.get(target_id)
			if target is None:
				raise RuntimeError(
					f"fragment names missing implementation target: {target_id}")
			for raw_link in MARKDOWN_TARGET.findall(target["name"]):
				page, separator, anchor = raw_link.partition("#")
				source = posixpath.normpath(str(
					PurePosixPath(fragment['location']['document']).parent / page))
				page = SOURCE_PAGES.get(source, page)
				if page not in function_pages | IMPLEMENTATION_PAGES or anchor.startswith('struct'):
					continue
				if not separator or not anchor:
					raise RuntimeError(
						f"implementation target lacks function anchor: {raw_link}")
				function_refs.setdefault((page, anchor), []).append(architecture)

	def deduplicate(mapping):
		for key, references in mapping.items():
			mapping[key] = list(dict.fromkeys(references))

	deduplicate(function_refs)
	return function_refs


def traceability_disclosure(body):
	"""Render section-level and evidence traceability."""
	return (
		'<details class="traceability"><summary>Traceability</summary>'
		f'<div class="traceability-body">{body}</div></details>\n'
	)


def reference_items(references):
	"""Render the linked targets of one relationship."""
	items = "".join(
		f'<li><a class="el" href="{html.escape(target)}">'
		f'{html.escape(label)}</a></li>'
		for target, label in references)
	return f'<ul>{items}</ul>'


def inline_reference_block(title, references):
	"""Keep a generated definition's backlinks beside its contract fields."""
	return (
		'<dl class="section architecture-traceability">'
		f'<dt>{html.escape(title)}</dt><dd>{reference_items(references)}</dd></dl>\n'
	)


def div_content_end(document, start):
	"""Locate a div's closing tag while allowing nested description markup."""
	depth = 1
	for match in re.finditer(r'<div\b[^>]*>|</div\s*>', document[start:]):
		depth += -1 if match.group().startswith('</') else 1
		if depth == 0:
			return start + match.start()
	raise RuntimeError("unterminated generated documentation div")


class ArchitectureDataLinks(HTMLParser):
	"""Collect exact data-contract links with their containing section."""
	def __init__(self, page, interface_names=None):
		super().__init__()
		self.page = page
		self.section = None
		self.heading = None
		self.heading_level = None
		self.title = None
		self.label = []
		self.links = []
		self.interface_names = interface_names or {}

	def handle_starttag(self, tag, attrs):
		attrs = dict(attrs)
		if re.fullmatch(r'h[1-6]', tag):
			self.heading = attrs.get('id')
			self.heading_level = tag
			self.label = []
		if tag == 'a' and self.section and attrs.get('href'):
			self.links.append((attrs['href'], self.section))
		# An interface table row has its own stable anchor; do not attribute
		# all definitions to the enclosing generic "Interfaces" heading.
		if tag == 'a' and attrs.get('id', '').startswith('interface-'):
			self.section = (f"{self.page}#{attrs['id']}",
					f"{self.title} — {self.interface_names.get(attrs['id'], attrs['id'])}")

	def handle_data(self, data):
		if self.heading:
			self.label.append(data)

	def handle_endtag(self, tag):
		if re.fullmatch(r'h[1-6]', tag) and self.heading:
			label = ' '.join(''.join(self.label).split()).lstrip('◆ ').strip()
			if self.heading_level == 'h1':
				self.title = label
			elif self.title:
				label = f'{self.title} — {label}'
			self.section = (f'{self.page}#{self.heading}', label)
			self.heading = None


IOCTL_REFERENCE_PAGE = "group__shared__abi__host__control__contract.html"


def add_ioctl_reference_anchors(html_dir):
	"""Give each ioctl row a stable link derived from its ABI identifier."""
	path = html_dir / IOCTL_REFERENCE_PAGE
	document = path.read_text(encoding="utf-8")

	def anchor(match):
		suffix = match[2].lower().replace("_", "-")
		return f'{match[1]}<a id="ioctl-{suffix}"></a>{match[0][len(match[1]):]}'

	document = re.sub(r'(<td\b[^>]*>\s*)<code>APE_LINUX_IOC_([A-Z0-9_]+)</code>',
			  anchor, document)
	path.write_text(document, encoding="utf-8")


def add_data_architecture_traceability(html_dir, pages=PAGE_SOURCES):
	"""Reverse actual architecture links at each referenced type definition.

	Explicit forward links already express the relationship, including links
	generated from the manifest. Reverse them rather than duplicating ownership
	or assigning every relationship of a contract group to every member.
	The manifest identifies the owning component: links from that component
	mean Implements, while links from consumers mean Required by.
	"""
	contracts = {page for page, _label in SHARED_ABI_CONTRACTS}
	contracts.add('group__ape__service__functions.html')
	graph = json.loads(TRACEABILITY_MANIFEST.read_text(encoding='utf-8'))
	owners = {page: graph['elements']['shared-abi']['document'] for page in contracts}
	owners['group__ape__service__functions.html'] = graph['elements']['service']['document']
	interface_names = {item['anchor']: item['name'] for item in graph['interfaces'].values()}
	references = {}
	for page, source in pages.items():
		if not source.startswith('docs/architecture/'):
			continue
		parser = ArchitectureDataLinks(page, interface_names)
		parser.feed((html_dir / page).read_text(encoding='utf-8'))
		for target, section in parser.links:
			path, separator, anchor = target.partition('#')
			if path in contracts and separator and (path != 'group__ape__service__functions.html' or anchor.startswith('struct')):
				relation = 'Implements' if source == owners[path] else 'Required by'
				references.setdefault((path, anchor), {}).setdefault(
					relation, []).append(section)
	for (page, anchor), relations in references.items():
		path = html_dir / page
		document = path.read_text(encoding='utf-8')
		marker = re.search(
			r'<a\b[^>]*\b(?:id|name)="' + re.escape(anchor) + r'"[^>]*>',
			document)
		if marker is None:
			raise RuntimeError(f'missing data-contract anchor: {page}#{anchor}')
		if page == IOCTL_REFERENCE_PAGE and anchor.startswith("ioctl-"):
			row_end = document.index("</tr>", marker.end())
			position = document.rindex("</td>", marker.end(), row_end)
			block = ''.join(
				inline_reference_block(relation, list(dict.fromkeys(relations[relation])))
				for relation in ('Implements', 'Required by') if relation in relations)
			path.write_text(document[:position] + block + document[position:], encoding="utf-8")
			continue
		body = document.find('<div class="memdoc">', marker.end())
		next_title = document.find('<h2 class="memtitle">', marker.end())
		next_item = document.find('<h2 class="memtitle">', next_title + 1)
		if body < 0 or (next_item >= 0 and next_item < body):
			raise RuntimeError(f'missing data-contract description: {page}#{anchor}')
		start = body + len('<div class="memdoc">')
		end = div_content_end(document, start)
		fields = re.search(r'<table\b|<dl\b', document[start:end])
		position = start + fields.start() if fields else end
		block = ''.join(
			inline_reference_block(relation, list(dict.fromkeys(relations[relation])))
			for relation in ('Implements', 'Required by') if relation in relations)
		document = document[:position] + block + document[position:]
		path.write_text(document, encoding='utf-8')
	return len(references)


def add_architecture_traceability(html_dir, function_refs=None):
	"""Inject exact reverse links owned by ``traceability.json``."""
	if function_refs is None:
		function_refs = load_architecture_traceability()
	inserted = 0
	function_pages = {
		function_page
		for function_page, _label in COMPONENT_REFERENCES.values()
	}
	for page in function_pages:
		path = html_dir / page
		if not path.is_file():
			if any(mapped_page == page for mapped_page, _anchor in function_refs):
				raise RuntimeError(f"missing generated function page: {page}")
			continue
		document = path.read_text(encoding="utf-8")
		documented = set(re.findall(
			r'class="function-alias" id="([A-Za-z_][A-Za-z0-9_]*)"',
			document))
		mapped = {
			anchor for mapped_page, anchor in function_refs
			if mapped_page == page
		}
		untraced = sorted(documented - mapped)
		if untraced:
			raise RuntimeError(
				f"documented functions lack traceability in {page}: "
				+ ", ".join(untraced))

	for (page, anchor), references in function_refs.items():
		path = html_dir / page
		if not path.is_file():
			raise RuntimeError(f"missing generated function page: {page}")
		document = path.read_text(encoding="utf-8")
		if page in IMPLEMENTATION_PAGES:
			marker = re.search(r'<(?:a|h[1-6])\b[^>]*\bid="' + re.escape(anchor) + r'"', document)
			if not marker:
				raise RuntimeError(f'missing implementation section: {page}#{anchor}')
			heading_end = re.search(r'</h[1-6]>', document[marker.end():])
			if not heading_end:
				raise RuntimeError(f'missing implementation heading: {page}#{anchor}')
			position = marker.end() + heading_end.end()
			block = traceability_disclosure(
				"<p><b>Implements</b></p>" + reference_items(references))
			document = document[:position] + "\n" + block + document[position:]
			path.write_text(document, encoding='utf-8')
			inserted += 1
			continue
		marker = f'<a class="function-alias" id="{anchor}"></a>'
		start = document.find(marker)
		if start < 0:
			raise RuntimeError(
				f"missing generated implementation anchor: {page}#{anchor}")
		memdoc = document.find('<div class="memdoc">', start)
		next_function = document.find('<a class="function-alias"', start + 1)
		if memdoc < 0 or (next_function >= 0 and memdoc > next_function):
			raise RuntimeError(
				f"missing function documentation body: {page}#{anchor}")
		body_start = memdoc + len('<div class="memdoc">')
		body_end = div_content_end(document, body_start)
		# Doxygen emits parameter/return/other contract fields as definition
		# lists after the prose. Keep the description first in both layouts.
		fields = re.search(r'<dl\b', document[body_start:body_end])
		position = body_start + fields.start() if fields else body_end
		block = inline_reference_block("Implements", references)
		document = document[:position] + "\n" + block + document[position:]
		path.write_text(document, encoding="utf-8")
		inserted += 1

	return inserted


TRACEABILITY_RELATION = re.compile(
	r'<b>(?:Upstream — [^<]+|Downstream — [^<]+|Realizes interfaces|'
	r'Required by|Requires|Project dependencies|External dependencies|'
	r'Constrained by|Constrains features|Hardware references|Verified by|Exercised by|'
	r'Result evidence)</b>'
)


def convert_traceability(match):
	"""Turn generated relationship lists into traceability disclosures."""
	body = match.group("body")
	if not TRACEABILITY_RELATION.search(body):
		return match.group(0)
	return traceability_disclosure(body)


def convert_fragment(match):
	"""Convert a Doxygen code fragment when it contains Mermaid source."""
	lines = []
	for encoded in LINE.findall(match.group("body")):
		plain = TAG.sub("", encoded)
		lines.append(html.unescape(plain))
	source = "\n".join(lines)
	if not source.startswith(MERMAID_START):
		return match.group(0)
	links = html.escape(json.dumps(diagram_reference_links(source), ensure_ascii=False), quote=True)
	return f'<pre class="mermaid" data-note-links="{links}">{html.escape(source)}</pre>'


@lru_cache(maxsize=1)
def diagram_reference_targets():
	"""Resolve note captions through the graph and stable generated page IDs."""
	graph = json.loads(TRACEABILITY_MANIFEST.read_text(encoding='utf-8'))
	targets = {}
	for identifier, fragment in graph['fragments'].items():
		name = fragment['name']
		if identifier.startswith('system.'):
			name = 'Architecture — ' + name
		location = fragment['location']
		href = SOURCE_PAGES[location['document']] + '#' + location['anchor']
		caption = 'Ref: ' + name
		if caption in targets and targets[caption] != href:
			raise RuntimeError('ambiguous diagram reference: ' + caption)
		targets[caption] = href
	return targets


def diagram_reference_links(source):
	"""Link canonical reference lines without passing URLs into Mermaid."""
	return {caption: href for caption, href in diagram_reference_targets().items()
	        if re.search(re.escape(caption) + r'(?=<br\s*/?>|\n|$)', source)}


def heading_slug(text):
	"""Return the same stable heading slug used by the Markdown link checker."""
	text = html.unescape(TAG.sub("", text)).strip().lower()
	text = re.sub(r"[^\w\- ]", "", text, flags=re.UNICODE)
	return text.replace(" ", "-")


def add_heading_ids(document):
	"""Add GitHub-compatible IDs that Doxygen 1.8 omits from headings."""
	counts = {}
	existing_ids = set(re.findall(r'\bid="([^"]+)"', document))

	def replace(match):
		base = heading_slug(match.group("body"))
		index = counts.get(base, 0)
		counts[base] = index + 1
		identifier = base if index == 0 else f"{base}-{index}"
		if identifier in existing_ids:
			return match.group(0)
		attrs = re.sub(r'\s+id="[^"]*"', "", match.group("attrs"))
		previous = re.search(r'\bid="([^"]*)"', match.group("attrs"))
		alias = f'<a id="{previous.group(1)}"></a>' if previous else ""
		return (alias + f'<h{match.group("level")}{attrs} id="{identifier}">'
			f'{match.group("body")}</h{match.group("level")}>')

	return HEADING.sub(replace, document)


def render_inline_markdown(text):
	"""Render the code spans used by explicit implementation headings."""
	parts = []
	position = 0
	for match in re.finditer(r'`([^`]*)`', text):
		parts.append(html.escape(text[position:match.start()]))
		parts.append(f"<code>{html.escape(match.group(1))}</code>")
		position = match.end()
	parts.append(html.escape(text[position:]))
	return "".join(parts)


def add_explicit_source_anchors(document, source_text, source_name):
	"""Materialize source-owned anchors without relying on Doxygen markup."""
	for match in SOURCE_ANCHOR_HEADING.finditer(source_text):
		anchors = SOURCE_ANCHOR.findall(match.group("anchors"))
		missing = [anchor for anchor in anchors
			   if not re.search(rf'\bid="{re.escape(anchor)}"', document)]
		if not missing:
			continue
		rendered_title = render_inline_markdown(match.group("title"))
		heading = next((heading for heading in re.finditer(
			r'<h([1-6])\b[^>]*>.*?</h\1>', document, re.DOTALL)
			if rendered_title in heading.group(0)), None)
		if heading is None:
			raise RuntimeError(
				f"missing rendered heading for explicit anchor in {source_name}: "
				f"{', '.join(missing)}")
		anchor_markup = "".join(f'<a id="{anchor}"></a>' for anchor in missing)
		updated = heading.group(0).replace(
			rendered_title, f'{anchor_markup}{rendered_title}', 1)
		document = document[:heading.start()] + updated + document[heading.end():]
	return document


def rewrite_markdown_links(document, source):
	"""Point links between source Markdown files at generated HTML pages."""
	base = PurePosixPath(source).parent

	def replace(match):
		target = posixpath.normpath(str(base / unquote(match.group("path"))))
		output = SOURCE_PAGES.get(target)
		if not output:
			return match.group(0)
		return f'href="{output}{match.group("fragment") or ""}"'

	return MARKDOWN_HREF.sub(replace, document)


SOURCE_DESCRIPTIONS = {
	"guest/dtb/tegra210-ape.dts": "implementation_a9_linux.html#device-tree-input",
	"guest/monitor/start.S": "source_a9_boot_monitor.html#source-layout",
	"guest/monitor/linker.ld": "source_a9_boot_monitor.html#source-layout",
	"guest/monitor/exception.S": "source_a9_boot_monitor.html#source-layout",
	"host/unfs3/build.sh": "source_ape_service.html#build-and-focused-checks",
	"host/unfs3/version.env": "source_ape_service.html#unfs3-source-maintenance",
}


def rewrite_source_citations(document, source, output):
	"""Use existing manuals for source citations in the standalone HTML."""
	root = Path(__file__).resolve().parents[1]
	base = PurePosixPath(source).parent

	def replace(match):
		target = posixpath.normpath(str(base / unquote(html.unescape(match[1]))))
		path = root / target
		if not path.is_file() or root not in path.resolve().parents:
			return match[0]  # Link validation reports unresolved targets.
		description = SOURCE_DESCRIPTIONS.get(target)
		if target.startswith("guest/kernel/patches/"):
			description = "source_a9_linux.html#patch-organization"
		if description and description.split("#", 1)[0] != output:
			return f'<a href="{description}">{match[2]}</a>'
		# The surrounding manual already explains these implementation or test
		# details. Preserve the exact file name as a citation.
		return match[2]

	return re.sub(r'<a href="((?:\.\./)+[^"#?]+)"[^>]*>(.*?)</a>',
		      replace, document, flags=re.DOTALL)


def process_page(path, source=None):
	"""Add trace disclosures and rewrite Mermaid fragments in one HTML page."""
	original = path.read_text(encoding="utf-8")
	updated = TRACE_BLOCK.sub(convert_traceability, original)
	updated = updated.replace("<body>", '<body class="markdown-page">', 1)
	if any(marker in updated for marker in MERMAID_START):
		updated = FRAGMENT.sub(convert_fragment, updated)
	if re.search(r'<pre class="mermaid"(?:\s|>)', updated) and MERMAID_LOADER not in updated:
		updated = updated.replace("</head>", f"{MERMAID_LOADER}</head>", 1)
	if source:
		source_path = Path(__file__).resolve().parents[1] / source
		updated = add_explicit_source_anchors(
			updated, source_path.read_text(encoding="utf-8"), source)
		updated = add_heading_ids(updated)
		updated = rewrite_markdown_links(updated, source)
		updated = rewrite_source_citations(updated, source, path.name)
	if updated != original:
		path.write_text(updated, encoding="utf-8")
	return sum(1 for match in re.finditer(r'<pre class="mermaid"(?:\s|>)', updated))


def label_pages(html_dir):
	"""Replace Doxygen's basename-only page labels with each Markdown H1."""
	labels = {}
	for output in PAGE_SOURCES:
		path = html_dir / output
		if not path.is_file():
			continue
		document = path.read_text(encoding="utf-8")
		match = re.search(r'<h1\b[^>]*\bid="[^"]+"[^>]*>(.*?)</h1>', document,
				  re.DOTALL)
		if match:
			# Doxygen 1.9 puts an anchor and a newline inside Markdown H1s.
			# A literal newline in a JavaScript string breaks the whole tree.
			labels[output] = " ".join(
				html.unescape(TAG.sub("", match.group(1))).split())
	for output, label in labels.items():
		path = html_dir / output
		document = path.read_text(encoding="utf-8")
		document = re.sub(r'<title>TuxOnAPE: .*?</title>',
			f'<title>TuxOnAPE: {html.escape(label)}</title>', document, 1)
		document = re.sub(r'<div class="title">.*?</div>',
			f'<div class="title">{html.escape(label)} </div>', document, 1)
		path.write_text(document, encoding="utf-8")

	for path in list(html_dir.glob("*.html")) + list(html_dir.glob("*.js")) + \
		list((html_dir / "search").glob("*.js")):
		document = path.read_text(encoding="utf-8")
		updated = document
		for output, label in labels.items():
			js_label = json.dumps(label)[1:-1]
			updated = re.sub(
				r'(\[ ")[^"]+(?=", "' + re.escape(output) + r'")',
				lambda match: match.group(1) + js_label, updated)
			updated = re.sub(
				(r'(<a[^>]+href="' + re.escape(output) +
				 r'"[^>]*>).*?(</a>)'),
				lambda match: match.group(1) + html.escape(label) +
				match.group(2), updated)
			updated = re.sub(
				r"(\[')[^']+(?='\]\(\.\./" + re.escape(output) + r")",
				lambda match: match.group(1) + js_label.replace("'", r"\'"),
				updated)
		if updated != document:
			path.write_text(updated, encoding="utf-8")


def curate_shared_abi_types(html_dir):
	"""Build protocol navigation and reject stale per-structure artifacts."""
	for stem in LEGACY_SHARED_ABI_PAGES:
		for suffix in (".html", ".js"):
			path = html_dir / f"{stem}{suffix}"
			if path.is_file():
				path.unlink()
	root_path = html_dir / "shared_abi_api.js"
	children = [[label, page, None] for page, label in SHARED_ABI_CONTRACTS]
	lines = ["var shared_abi_api =", "[",
		*(f"    {json.dumps(child)}," for child in children[:-1]),
		f"    {json.dumps(children[-1])}", "];", ""]
	root_path.write_text("\n".join(lines), encoding="utf-8")
	curated = 0

	for parent, types in SHARED_ABI_NAVIGATION_TYPES.items():
		parent_path = html_dir / parent
		if not parent_path.is_file():
			raise RuntimeError(f"missing consolidated contract page: {parent}")
		parent_document = parent_path.read_text(encoding="utf-8")
		for type_name, _title in types:
			symbol = type_name.replace("__", "_")
			anchor = f"struct{type_name}"
			if f'id="{anchor}"' not in parent_document:
				raise RuntimeError(
					f"missing inline contract type in {parent}: struct {symbol}")
			for suffix in (".html", "-members.html"):
				stale = html_dir / f"struct{type_name}{suffix}"
				if stale.is_file():
					stale.unlink()
			curated += 1
	return curated


def curate_component_references(html_dir):
	"""Place each curated component interface beneath its owning page."""
	root_path = html_dir / "api_reference.js"
	if not root_path.is_file():
		raise RuntimeError("missing generated API-reference navigation")
	root = root_path.read_text(encoding="utf-8")
	curated_interfaces = 0

	for parent, reference_pages in COMPONENT_REFERENCES.items():
		function_page, reference_label = reference_pages
		variable = Path(parent).stem
		pattern = (
			r'(\[ "[^"]+", "' + re.escape(parent) +
			r'", )(?:null|"[^"]+")( \])'
		)
		root, count = re.subn(pattern, rf'\1"{variable}"\2', root, count=1)
		if count != 1:
			raise RuntimeError(f"missing component navigation entry: {parent}")

		if not (html_dir / function_page).is_file():
			raise RuntimeError(
				f"missing component interface page: {function_page}")
		function_path = html_dir / function_page
		function_document = function_path.read_text(encoding="utf-8")
		function_pattern = re.compile(
			r'(?P<heading><h2 class="memtitle">(?:(?!</h2>).)*?'
			r'(?P<name>[A-Za-z_][A-Za-z0-9_]*)\(\)</h2>)', re.DOTALL)
		seen = set()

		def add_function_alias(match):
			name = match.group("name")
			if name in seen or re.search(
					rf'\bid="{re.escape(name)}"', function_document):
				return match.group("heading")
			seen.add(name)
			return (f'<a class="function-alias" id="{name}"></a>'
				f'{match.group("heading")}')

		function_document = function_pattern.sub(
			add_function_alias, function_document)
		function_path.write_text(function_document, encoding="utf-8")
		curated_interfaces += 1
		if parent in FLAT_COMPONENT_REFERENCES:
			continue
		children = [[label, page, None]
			    for page, label in COMPONENT_REFERENCE_CHILDREN[parent]]
		for _label, page, _child in children:
			if not (html_dir / page).is_file():
				raise RuntimeError(f"missing component reference page: {page}")
		child_path = html_dir / f"{variable}.js"
		lines = [f"var {variable} =", "[",
			",\n".join(f"    {json.dumps(child)}" for child in children),
			"];", ""]
		child_path.write_text("\n".join(lines), encoding="utf-8")

	for legacy, (target, label) in FLAT_COMPONENT_REFERENCES.items():
		if not (html_dir / target).is_file():
			raise RuntimeError(f"missing flattened reference: {target}")
		pattern = r'\[ "[^"]+", "' + re.escape(legacy) + r'", (?:null|"[^"]+") \]'
		root, count = re.subn(pattern, lambda _match: json.dumps([label, target, None]),
				     root, count=1)
		if count != 1:
			raise RuntimeError(f"missing reference wrapper: {legacy}")
		legacy_tree = html_dir / (Path(legacy).stem + ".js")
		if legacy_tree.is_file():
			legacy_tree.unlink()
	# This branch is generated separately, so it must not remain a leaf.
	root, count = re.subn(
		r'(\[ "[^"]+", "shared_abi_api.html", )(?:null|"[^"]+")( \])',
		r'\1"shared_abi_api"\2', root, count=1)
	if count != 1:
		raise RuntimeError("missing Shared ABI navigation root")
	root_path.write_text(root, encoding="utf-8")
	# Old bookmarks remain usable, but internal links skip the obsolete wrappers.
	for path in list(html_dir.glob("*.html")) + list((html_dir / "search").glob("*.js")):
		document = path.read_text(encoding="utf-8")
		for legacy, (target, _label) in FLAT_COMPONENT_REFERENCES.items():
			document = document.replace(f'href="{legacy}', f'href="{target}')
			if path.suffix == ".js":
				document = document.replace(legacy, target)
		path.write_text(document, encoding="utf-8")
	for legacy, (target, label) in FLAT_COMPONENT_REFERENCES.items():
		(html_dir / legacy).write_text(
			'<!doctype html><html><head><meta charset="utf-8">'
			f'<title>{html.escape(label)}</title>'
			f'<meta http-equiv="refresh" content="0;url={target}">'
			f'<script>location.replace({json.dumps(target)} + location.hash);</script>'
			f'</head><body><a href="{target}">{html.escape(label)}</a></body></html>\n',
			encoding="utf-8")
	return curated_interfaces


def add_api_navigation_aliases(html_dir):
	"""Keep API targets synchronized with their curated navigation entry."""
	def index_number(path):
		match = re.fullmatch(r"navtreeindex(\d+)\.js", path.name)
		return int(match.group(1))

	index_paths = sorted(html_dir.glob("navtreeindex*.js"), key=index_number)
	if not index_paths or index_paths[0].name != "navtreeindex0.js":
		raise RuntimeError("missing generated navigation index: navtreeindex0.js")
	index_documents = {
		path: path.read_text(encoding="utf-8") for path in index_paths
	}
	coordinates_by_page = {}
	for document in index_documents.values():
		coordinates_by_page.update({
			page: tuple(json.loads(coordinates))
			for page, coordinates in re.findall(
				r'^"([^"]+)":(\[[^\]]*\])', document, re.MULTILINE)
		})
	first_keys = []
	for path in index_paths:
		match = re.search(r'^"([^"]+)":', index_documents[path], re.MULTILINE)
		if not match:
			raise RuntimeError(f"empty generated navigation index: {path.name}")
		first_keys.append(match.group(1))

	def coordinates(page):
		result = coordinates_by_page.get(page)
		if result is None:
			raise RuntimeError(f"missing curated navigation page: {page}")
		return result

	aliases = {}
	for page, parent in SOURCE_GUIDE_PARENTS.items():
		path = html_dir / page
		if not path.is_file():
			continue
		parent_coordinates = coordinates(parent)
		aliases[page] = parent_coordinates
		for anchor in re.findall(r'\bid="([^"]+)"', path.read_text(encoding="utf-8")):
			aliases[f"{page}#{anchor}"] = parent_coordinates
	for parent, reference_pages in COMPONENT_REFERENCES.items():
		function_page, _reference_label = reference_pages
		parent_coordinates = coordinates(parent)
		function_coordinates = (parent_coordinates if parent in FLAT_COMPONENT_REFERENCES
					else parent_coordinates + (0,))
		aliases[function_page] = function_coordinates
		function_document = (html_dir / function_page).read_text(encoding="utf-8")
		anchors = re.findall(
			r'\bid="(structape__[A-Za-z0-9_]+|g{1,2}a[a-f0-9]+)"',
			function_document)
		anchors.extend(re.findall(
			r'class="function-alias" id="([A-Za-z_][A-Za-z0-9_]*)"',
			function_document))
		for anchor in anchors:
			aliases[f"{function_page}#{anchor}"] = function_coordinates
		for child_index, (page, _label) in enumerate(
				COMPONENT_REFERENCE_CHILDREN[parent][1:], start=1):
			child_coordinates = parent_coordinates + (child_index,)
			aliases[page] = child_coordinates
			document = (html_dir / page).read_text(encoding="utf-8")
			for anchor in re.findall(r'\bid="([^"]+)"', document):
				aliases[f"{page}#{anchor}"] = child_coordinates
	for legacy, (page, _label) in FLAT_COMPONENT_REFERENCES.items():
		page_coordinates = coordinates(legacy)
		aliases[page] = page_coordinates
		document = (html_dir / page).read_text(encoding="utf-8")
		for anchor in re.findall(r'\bid="([^"]+)"', document):
			aliases[f"{page}#{anchor}"] = page_coordinates
	contract_root = coordinates("shared_abi_api.html")
	for contract_index, (parent, _label) in enumerate(
			SHARED_ABI_CONTRACTS):
		parent_coordinates = contract_root + (contract_index,)
		aliases[parent] = parent_coordinates
		parent_document = (html_dir / parent).read_text(encoding="utf-8")
		for anchor in re.findall(
				r'\bid="(structape__[A-Za-z0-9_]+|g{1,2}a[a-f0-9]+)"',
				parent_document):
			aliases[f"{parent}#{anchor}"] = parent_coordinates
		for type_name, _title in SHARED_ABI_NAVIGATION_TYPES[parent]:
			for suffix in (".html", "-members.html"):
				page = f"struct{type_name}{suffix}"
				if (html_dir / page).is_file():
					aliases[page] = parent_coordinates

	missing = {path: [] for path in index_paths}
	for page, page_coordinates in sorted(aliases.items()):
		entry = f'"{page}":{json.dumps(page_coordinates)}'
		pattern = rf'^"{re.escape(page)}":\[[^\]]*\]'
		for path in index_paths:
			document, count = re.subn(
				pattern, entry, index_documents[path], count=1,
				flags=re.MULTILINE)
			if count:
				index_documents[path] = document
				break
		else:
			index = max(0, bisect.bisect_right(first_keys, page) - 1)
			missing[index_paths[index]].append(entry)
	for path in index_paths:
		document = index_documents[path]
		if missing[path]:
			if "\n};" not in document:
				raise RuntimeError(
					f"unexpected generated navigation-index format: {path.name}")
			document = document.replace(
				"\n};", ",\n" + ",\n".join(missing[path]) + "\n};", 1)
		path.write_text(document, encoding="utf-8")
	return len(aliases)


def force_navigation_sync(html_dir):
	"""Keep Doxygen's page/tree synchronization deterministic.

	Doxygen normally delays the initial ``navTo()`` call until the window load
	event.  That unnecessarily couples the navigation tree to external page
	resources, including the Mermaid module used by these docs.  Initialize it
	on document ready instead; Doxygen calls ``initNavTree()`` from a ready
	handler, after the navigation DOM exists.
	"""
	path = html_dir / "navtree.js"
	if not path.is_file():
		raise RuntimeError("missing generated navigation script: navtree.js")
	document = path.read_text(encoding="utf-8")
	pattern = re.compile(r"function cachedLink\(\)\s*\{.*?\n\}", re.DOTALL)
	updated, count = pattern.subn(
		"function cachedLink()\n{\n  return '';\n}", document, count=1)
	if count != 1:
		raise RuntimeError("unexpected generated navigation-sync implementation")

	old_load = re.compile(
		r"\$\(window\)\.load\(function\(\)\s*\{\s*"
		r"navTo\(o,toroot,hashUrl\(\),relpath\);\s*"
		r"showRoot\(\);\s*\}\);",
		re.DOTALL,
	)
	new_load = re.compile(
		r"if \(loadTriggered\)\s*\{\s*// load before ready\s*"
		r"navTo\(o,toroot,hashUrl\(\),relpath\);\s*"
		r"showRoot\(\);\s*\}\s*else\s*\{\s*// ready before load\s*"
		r"loadObject\s*=\s*o;\s*loadToRoot\s*=\s*toroot;\s*"
		r"loadUrl\s*=\s*hashUrl\(\);\s*loadRelPath\s*=\s*relpath;\s*"
		r"readyTriggered\s*=\s*true;\s*\}",
		re.DOTALL,
	)
	replacement = (
		"restoreDocumentationTree(o, o.node, function () {\n"
		"    navTo(o,toroot,hashUrl(),relpath);\n    showRoot();\n  });")
	updated, old_count = old_load.subn(replacement, updated, count=1)
	updated, new_count = new_load.subn(replacement, updated, count=1)
	if old_count + new_count != 1:
		raise RuntimeError("unexpected generated navigation initialization")
	updated, scroll_count = re.subn(
		r"function showRoot\(\)\s*\{.*?\n\}",
		"function showRoot()\n{\n  showDocumentationSelection();\n}",
		updated, count=1, flags=re.DOTALL)
	if scroll_count != 1:
		raise RuntimeError("unexpected generated navigation scrolling")
	helpers = (Path(__file__).parent / "navigation-tree.js").read_text(encoding="utf-8")
	updated += "\n" + helpers
	path.write_text(updated, encoding="utf-8")


def force_light_content(html_dir):
	"""Keep the content pane light regardless of the browser color scheme."""
	updated_pages = 0
	for path in html_dir.rglob("*.html"):
		document = path.read_text(encoding="utf-8")
		if re.search(r'<html[^>]*\bclass="[^"]*\blight-mode\b', document):
			continue
		if re.search(r'<html[^>]*\bclass="', document):
			updated, count = re.subn(
				r'(<html[^>]*\bclass=")', r'\1light-mode ', document,
				count=1)
		else:
			updated, count = re.subn(
				r'<html(?=[\s>])', '<html class="light-mode"', document,
				count=1)
		if count != 1:
			raise RuntimeError(f"missing HTML root element: {path.name}")
		path.write_text(updated, encoding="utf-8")
		updated_pages += 1
	return updated_pages


def validate_reference_traceability(html_dir, pages=None):
	"""Every published curated definition must identify its architectural role."""
	if pages is None:
		standalone = sorted(path.name for path in html_dir.glob('struct*.html'))
		if standalone:
			raise RuntimeError('standalone types escaped the curated references: ' +
					   ', '.join(standalone))
		pages = {page for page, _label in SHARED_ABI_CONTRACTS}
		pages.update(page for page, _label in COMPONENT_REFERENCES.values())
	for page in pages:
		document = (html_dir / page).read_text(encoding='utf-8')
		headings = list(re.finditer(r'<h2 class="memtitle">(.*?)</h2>', document, re.DOTALL))
		for index, heading in enumerate(headings):
			end = headings[index + 1].start() if index + 1 < len(headings) else len(document)
			body = document[heading.end():end]
			if '<dt>Implements</dt>' not in body:
				name = html.unescape(TAG.sub('', heading.group(1))).strip()
				raise RuntimeError(f'{page}: definition lacks upstream traceability: {name}')


def validate_generated_links(html_dir, required_pages=PAGE_SOURCES):
	"""Reject broken internal links and navigation targets in generated HTML."""
	errors = set()
	anchor_cache = {}

	def anchors(path):
		if path not in anchor_cache:
			document = path.read_text(encoding="utf-8")
			anchor_cache[path] = {
				html.unescape(anchor) for anchor in re.findall(
					r'\b(?:id|name)="([^"]+)"', document)
			}
		return anchor_cache[path]

	def validate_target(source, target, label):
		target = html.unescape(target)
		parsed = urlsplit(target)
		if parsed.scheme or parsed.netloc:
			return
		if parsed.path.endswith(".md"):
			errors.add(f"{label}: unresolved Markdown link: {target}")
			return
		if not parsed.path:
			target_path = source
		elif parsed.path.endswith(".html") or parsed.path.startswith("../"):
			target_path = (source.parent / unquote(parsed.path)).resolve()
			try:
				target_path.relative_to(html_dir.resolve())
			except ValueError:
				errors.add(f"{label}: link escapes HTML output: {target}")
				return
		else:
			return
		if not target_path.is_file():
			errors.add(f"{label}: missing target page: {target}")
			return
		fragment = unquote(parsed.fragment)
		if fragment and fragment not in anchors(target_path):
			errors.add(f"{label}: missing generated anchor: {target}")

	navigation = html_dir / "navtreedata.js"
	if navigation.is_file():
		nav_text = navigation.read_text(encoding="utf-8")
		if "Source Modules" in nav_text or '"modules.html"' in nav_text:
			errors.add(
				"navtreedata.js: automatic Source Modules index escaped the "
				"curated hierarchy")
	for output in required_pages:
		if not (html_dir / output).is_file():
			errors.add(f"missing generated page: {output}")

	for path in html_dir.rglob("*.html"):
		document = path.read_text(encoding="utf-8")
		for encoded in re.findall(r'\bdata-note-links="([^"]*)"', document):
			try:
				links = json.loads(html.unescape(encoded))
				if not isinstance(links, dict) or any(not isinstance(v, str) for v in links.values()):
					raise ValueError('note links must map captions to URLs')
			except (ValueError, TypeError) as error:
				errors.add(f'{path.name}: invalid diagram links: {error}')
				continue
			for target in links.values():
				validate_target(path.resolve(), target, path.relative_to(html_dir))
		for target in re.findall(
				r'<a\b[^>]*\bhref="([^"]*)"', document,
				flags=re.IGNORECASE | re.DOTALL):
			validate_target(path.resolve(), target, path.relative_to(html_dir))

	navigation_scripts = {navigation}
	navigation_scripts.update(html_dir.glob("navtreeindex*.js"))
	for path in html_dir.glob("*.js"):
		document = path.read_text(encoding="utf-8")
		if re.search(r'^\s*var\s+\w+\s*=\s*\[', document):
			navigation_scripts.add(path)
	for path in navigation_scripts:
		if not path.is_file():
			continue
		document = path.read_text(encoding="utf-8")
		if re.search(r'Engineering Records|Source Modules|"modules\.html"',
				document, re.IGNORECASE):
			errors.add(f"{path.name}: obsolete navigation entry")
		for target in re.findall(
				r'"([^"\n]+\.html(?:#[^"\n]+)?)"', document):
			validate_target(
				(html_dir / "navigation.html").resolve(), target,
				path.relative_to(html_dir))
	if errors:
		raise RuntimeError("\n".join(sorted(errors)))


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("html_dir", type=Path)
	args = parser.parse_args()

	if not args.html_dir.is_dir():
		parser.error(f"not an HTML directory: {args.html_dir}")

	diagrams = 0
	for output, source in PAGE_SOURCES.items():
		path = args.html_dir / output
		if path.is_file():
			diagrams += process_page(path, source)
	results = args.html_dir / "verification_results.html"
	if results.is_file():
		process_page(results)
	label_pages(args.html_dir)
	curate_source_navigation(args.html_dir)
	contract_types = curate_shared_abi_types(args.html_dir)
	component_interfaces = curate_component_references(args.html_dir)
	architecture_links = add_architecture_traceability(args.html_dir)
	add_ioctl_reference_anchors(args.html_dir)
	architecture_links += add_data_architecture_traceability(args.html_dir)
	api_aliases = add_api_navigation_aliases(args.html_dir)
	force_navigation_sync(args.html_dir)
	themed_pages = force_light_content(args.html_dir)
	validate_generated_links(args.html_dir)
	validate_reference_traceability(args.html_dir)
	traces = sum(
		path.read_text(encoding="utf-8").count('<details class="traceability">')
		for path in args.html_dir.glob("*.html")
	)
	print(f"Enabled {diagrams} Mermaid diagram(s), {traces} trace disclosure(s), "
	      f"{contract_types} curated data-contract type(s), "
	      f"{component_interfaces} curated component interface page(s), "
	      f"{architecture_links} reverse architecture link block(s), "
	      f"{api_aliases} API navigation alias(es), and light content on "
	      f"{themed_pages} page(s)")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
