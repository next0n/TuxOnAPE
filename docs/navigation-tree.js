// SPDX-License-Identifier: BSD-3-Clause
// Remember only explicit clicks, not branches opened to reveal the active page.
var documentationBranchStates = null;

function documentationStorageKey() {
  return 'tuxonape.navigation.branches.v1:' + window.location.pathname.replace(/[^/]*$/, '');
}

function loadDocumentationBranches() {
  if (documentationBranchStates !== null) return documentationBranchStates;
  documentationBranchStates = {};
  try {
    var stored = JSON.parse(window.sessionStorage.getItem(documentationStorageKey()) || '{}');
    if (stored && typeof stored === 'object' && !Array.isArray(stored)) {
      documentationBranchStates = stored;
    }
  } catch (error) { /* Browsing still works when storage is unavailable. */ }
  return documentationBranchStates;
}

function rememberDocumentationBranch(node) {
  if (!node.expandToggle || node.documentationRemembered) return;
  var link = node.labelSpan && node.labelSpan.querySelector('a');
  if (!link) return;
  node.documentationBranchKey = link.href;
  var toggle = node.expandToggle.onclick;
  node.expandToggle.onclick = function () {
    var states = loadDocumentationBranches();
    states[node.documentationBranchKey] = !node.expanded;
    try {
      window.sessionStorage.setItem(documentationStorageKey(), JSON.stringify(states));
    } catch (error) { /* Keep the in-page interaction even if storage fails. */ }
    return toggle.apply(this, arguments);
  };
  node.documentationRemembered = true;
}

// Materialize page nodes so nested choices survive a collapsed parent. Reveal
// remembered branches only; navTo() subsequently opens the active-page path.
function restoreDocumentationTree(o, node, done) {
  if (!node.childrenData) {
    done();
    return;
  }
  if (typeof node.childrenData === 'string') {
    var name = node.childrenData;
    getScript(node.relpath + name, function () {
      node.childrenData = getData(name);
      restoreDocumentationTree(o, node, done);
    }, true);
    return;
  }
  if (!node.childrenVisited) getNode(o, node);
  rememberDocumentationBranch(node);
  var states = loadDocumentationBranches();
  if (node === o.node || node.parentNode === o.node ||
      (Object.prototype.hasOwnProperty.call(states, node.documentationBranchKey) &&
       states[node.documentationBranchKey] === true)) {
    expandNode(o, node, true, false);
  }
  var remaining = node.children.length;
  if (!remaining) {
    done();
    return;
  }
  node.children.forEach(function (child) {
    restoreDocumentationTree(o, child, function () {
      remaining -= 1;
      if (!remaining) done();
    });
  });
}

// Reveal a selection only when outside the viewport, without recentering.
function showDocumentationSelection() {
  var tree = document.getElementById('nav-tree');
  var selected = document.getElementById('selected');
  if (!tree || !selected) return;
  var viewport = tree.getBoundingClientRect();
  var item = selected.getBoundingClientRect();
  if (item.top < viewport.top) tree.scrollTop += item.top - viewport.top;
  else if (item.bottom > viewport.bottom) tree.scrollTop += item.bottom - viewport.bottom;
}
