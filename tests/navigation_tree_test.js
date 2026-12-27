// SPDX-License-Identifier: BSD-3-Clause
// Evaluated after docs/navigation-tree.js by check_render_html.py.
(function () {
  var environment = Function('return this')();
  function check(condition, message) {
    if (!condition) throw new Error(message);
  }
  var pending = [];
  var saved = '{}';
  var storageBlocked = false;
  if (typeof window === 'undefined') environment.window = {};
  window.location = {pathname: '/docs/index.html'};
  window.sessionStorage = {
      getItem: function () { if (storageBlocked) throw new Error('blocked'); return saved; },
      setItem: function (key, value) { if (storageBlocked) throw new Error('blocked'); saved = value; }
  };
  var data = {
    guides: [['Getting started', 'guide.html', null]],
    reference: [['Service', 'service.html', 'service'], ['ABI', 'abi.html', 'abi']],
    service: [['C functions', 'functions.html', null], ['Commands', 'commands.html', null]],
    abi: [['Console', 'console.html', null], ['Ethernet', 'net.html', null]]
  };
  environment.getScript = function (name, callback) { pending.push(callback); };
  environment.getData = function (name) { return data[name]; };
  environment.getNode = function (owner, node) {
    node.childrenVisited = true;
    node.children = node.childrenData.map(function (item) {
      var child = {childrenData: item[2], relpath: '', children: [], parentNode: node, expanded: false};
      child.labelSpan = {querySelector: function () { return {href: item[1]}; }};
      child.expandToggle = {onclick: function () { child.expanded = !child.expanded; }};
      return child;
    });
  };
  environment.expandNode = function (owner, node) { node.expanded = true; };

  function reload() {
    documentationBranchStates = null;
    var root = {childrenData: [['Project', 'index.html', [
      ['Guides', 'guides.html', 'guides'], ['Reference', 'reference.html', 'reference']
    ]]], children: [], relpath: ''};
    var owner = {node: root};
    var finished = 0;
    restoreDocumentationTree(owner, root, function () { finished += 1; });
    check(finished === 0, 'selection ran before lazy children loaded');
    while (pending.length) pending.shift()();
    check(finished === 1, 'restoration must complete exactly once');
    return root.children[0];
  }
  var project = reload();
  var reference = project.children[1];
  check(project.expanded, 'project root must be visible');
  check(!project.children[0].expanded && !reference.expanded,
        'unrelated branches expanded without a saved choice');
  reference.expandToggle.onclick();
  reference.children[0].expandToggle.onclick();
  reference.expandToggle.onclick();
  project = reload();
  reference = project.children[1];
  check(!reference.expanded, 'explicit collapse was lost across navigation');
  check(reference.children[0].expanded, 'nested choice was lost under a collapsed parent');
  expandNode({}, reference); // Doxygen opens this path to reveal the active page.
  project = reload();
  reference = project.children[1];
  check(!reference.expanded, 'automatic active-path expansion overwrote the user choice');
  reference.expandToggle.onclick();
  project = reload();
  check(project.children[1].expanded && !project.children[0].expanded,
        'explicit expansion was not restored independently');

  storageBlocked = true;
  project = reload();
  project.children[1].expandToggle.onclick();
  check(project.children[1].expanded, 'blocked storage broke manual expansion');
  storageBlocked = false;
  saved = 'not JSON';
  project = reload();
  check(!project.children[1].expanded, 'malformed stored state did not fall back to defaults');

  var position = {top: 30, bottom: 50};
  var tree = {scrollTop: 75, getBoundingClientRect: function () { return {top: 10, bottom: 110}; }};
  var selected = {getBoundingClientRect: function () { return position; }};
  environment.document = {getElementById: function (id) { return id === 'nav-tree' ? tree : selected; }};
  showDocumentationSelection();
  check(tree.scrollTop === 75, 'visible selection changed sidebar scroll');
  position = {top: 120, bottom: 140};
  showDocumentationSelection();
  check(tree.scrollTop === 105, 'selection below viewport was not minimally revealed');
  position = {top: -20, bottom: 0};
  showDocumentationSelection();
  check(tree.scrollTop === 75, 'selection above viewport was not minimally revealed');

  var svg = {viewBox: {baseVal: {width: 1000, height: 500}}, style: {}};
  var diagram = {querySelector: function () { return svg; }};
  scaleMermaidDiagram(diagram);
  check(svg.style.width === '800px' && svg.style.height === 'auto',
        'diagram did not receive uniform 80% sizing with its aspect ratio preserved');
  scaleMermaidDiagram(diagram);
  check(svg.style.width === '800px', 'reapplying scale shrank a diagram twice');
  svg.viewBox.baseVal.width = 0;
  svg.style.width = 'unchanged';
  scaleMermaidDiagram(diagram);
  check(svg.style.width === 'unchanged', 'invalid SVG dimensions were resized');
  scaleMermaidDiagram({querySelector: function () { return null; }});
}());
