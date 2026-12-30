"""Shared isolated-world DOM point inspection and scoped element locator for Chrome drivers.

Used by PlaywrightBrowserPlatform, BrowserPlatform (Selenium), and mirrored in the
Chrome extension's isolated world. Never exposes full DOM trees to vision models.
"""

from __future__ import annotations

import time

_DOM_CORE_JS = r"""
  const TEST_ID_ATTRS = ['data-testid', 'data-test-id', 'data-cy', 'data-qa', 'data-test'];
  const INTERACTIVE_TAGS = new Set(['button', 'input', 'textarea', 'select', 'summary']);
  const INTERACTIVE_ROLES = new Set([
    'button', 'link', 'menuitem', 'tab', 'checkbox', 'radio', 'switch', 'option', 'combobox', 'textbox'
  ]);
  const OPAQUE_TAGS = new Set(['canvas', 'video', 'embed', 'object', 'html', 'body']);
  const UNSTABLE_ID_RE = /^(?:\d+|:r[0-9a-z]+:|mui-\d+|el-id-\d+|rc_select_\d+|react-select-\d+|headlessui-[a-z-]+-\d+|radix-[a-z0-9:-]+)$/i;

  function normText(s) {
    return String(s || '').replace(/\s+/g, ' ').trim();
  }

  function isVisible(el) {
    if (!el || !el.isConnected) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
      return false;
    }
    const rects = el.getClientRects();
    if (!rects || rects.length === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function implicitRole(el) {
    const explicit = normText(el.getAttribute && el.getAttribute('role')).toLowerCase();
    if (explicit) return explicit;
    const tag = (el.localName || '').toLowerCase();
    if (tag === 'button') return 'button';
    if (tag === 'a' && el.hasAttribute('href')) return 'link';
    if (tag === 'textarea') return 'textbox';
    if (tag === 'select') return 'combobox';
    if (tag === 'tr') return 'row';
    if (tag === 'li') return 'listitem';
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'input') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'checkbox') return 'checkbox';
      if (t === 'radio') return 'radio';
      if (t === 'button' || t === 'submit' || t === 'reset') return 'button';
      return 'textbox';
    }
    return '';
  }

  function isPasswordEl(el) {
    return (el.localName || '').toLowerCase() === 'input' && (el.type || '').toLowerCase() === 'password';
  }

  function getTestId(el) {
    if (!el || !el.getAttribute) return '';
    for (const attr of TEST_ID_ATTRS) {
      const v = normText(el.getAttribute(attr));
      if (v) return v;
    }
    return '';
  }

  function getStableDomId(el) {
    const id = normText(el && el.id);
    if (!id || UNSTABLE_ID_RE.test(id)) return '';
    return id;
  }

  function getAccessibleName(el) {
    if (!el || !el.getAttribute) return '';
    const aria = normText(el.getAttribute('aria-label'));
    if (aria) return aria.slice(0, 80);
    const labelledBy = normText(el.getAttribute('aria-labelledby'));
    if (labelledBy) {
      const parts = labelledBy.split(/\s+/).map(id => {
        const ref = document.getElementById(id);
        return ref ? normText(ref.innerText || ref.textContent) : '';
      }).filter(Boolean);
      if (parts.length) return parts.join(' ').slice(0, 80);
    }
    const tag = (el.localName || '').toLowerCase();
    if (el.labels && el.labels.length > 0) {
      const lbl = normText(Array.from(el.labels).map(l => l.innerText || l.textContent).join(' '));
      if (lbl) return lbl.slice(0, 80);
    }
    const closestLabel = el.closest && el.closest('label');
    if (closestLabel && closestLabel !== el) {
      const clone = closestLabel.cloneNode(true);
      clone.querySelectorAll('input,textarea,select').forEach(n => n.remove());
      const lbl = normText(clone.textContent);
      if (lbl) return lbl.slice(0, 80);
    }
    if (tag === 'input' || tag === 'textarea') {
      const t = (el.type || 'text').toLowerCase();
      if (t === 'submit' || t === 'button' || t === 'reset') {
        return normText(el.value).slice(0, 80);
      }
      const ph = normText(el.getAttribute('placeholder'));
      if (ph) return ph.slice(0, 80);
      return '';
    }
    const title = normText(el.getAttribute('title'));
    const txt = normText(el.innerText || el.textContent);
    if (txt && txt.length <= 80) return txt;
    if (title) return title.slice(0, 80);
    return '';
  }

  function hitElementAt(x, y) {
    let el = document.elementFromPoint(x, y);
    let guard = 0;
    while (el && el.shadowRoot && guard++ < 8) {
      const inner = el.shadowRoot.elementFromPoint(x, y);
      if (!inner || inner === el) break;
      el = inner;
    }
    return el;
  }

  function normalizeTarget(el) {
    let cur = el;
    for (let depth = 0; cur && depth < 6; depth++, cur = cur.parentElement) {
      const tag = (cur.localName || '').toLowerCase();
      if (OPAQUE_TAGS.has(tag)) return depth === 0 ? cur : el;
      const role = implicitRole(cur);
      if (INTERACTIVE_TAGS.has(tag) || (tag === 'a' && cur.hasAttribute('href')) || INTERACTIVE_ROLES.has(role)) {
        return cur;
      }
    }
    return el;
  }

  function isOpaqueCanvas(el) {
    if (!el) return 'no_dom_element_at_point';
    const tag = (el.localName || '').toLowerCase();
    if (OPAQUE_TAGS.has(tag)) return 'opaque_canvas_or_media';
    if (tag === 'svg' && !INTERACTIVE_ROLES.has(implicitRole(el)) && !getTestId(el) && !getAccessibleName(el)) {
      return 'opaque_canvas_or_media';
    }
    return null;
  }

  function buildTargetSpec(el) {
    const tag = (el.localName || '').toLowerCase();
    const role = implicitRole(el);
    const testId = getTestId(el);
    const domId = getStableDomId(el);
    const name = getAccessibleName(el);
    const nameAttr = normText(el.getAttribute && el.getAttribute('name'));
    const spec = { tag };
    if (role) spec.role = role;
    if (testId) spec.test_id = testId;
    if (domId) spec.dom_id = domId;
    if (name) spec.name = name;
    if (nameAttr && (tag === 'input' || tag === 'textarea' || tag === 'select')) spec.name_attr = nameAttr;
    if (tag === 'input') spec.input_type = (el.type || 'text').toLowerCase();
    return spec;
  }

  function targetMatches(el, target) {
    if (!isVisible(el) || !target) return false;
    const tag = (el.localName || '').toLowerCase();
    if (target.tag && tag !== String(target.tag).toLowerCase()) return false;
    if (target.role && implicitRole(el) !== String(target.role).toLowerCase()) return false;
    if (target.test_id && getTestId(el) !== String(target.test_id)) return false;
    if (target.dom_id && getStableDomId(el) !== String(target.dom_id)) return false;
    if (target.name_attr && normText(el.getAttribute && el.getAttribute('name')) !== String(target.name_attr)) return false;
    if (target.input_type && tag === 'input' && (el.type || 'text').toLowerCase() !== String(target.input_type).toLowerCase()) return false;
    if (target.name) {
      if (getAccessibleName(el) !== normText(target.name)) return false;
    }
    if (target.name_contains) {
      const actual = getAccessibleName(el) || normText(el.innerText || el.textContent);
      if (actual.toLowerCase().indexOf(normText(target.name_contains).toLowerCase()) < 0) return false;
    }
    return true;
  }

  function collectScopeTexts(container, excludeName) {
    const semantic = [];
    const numeric = [];
    const seen = new Set();
    const NUMERIC_OR_PRICE_RE = /^[\s$¥€£₹+\-.,:%0-9/]+$/;
    let visited = 0;
    function walk(node, depth) {
      if (!node || node.nodeType !== 1 || visited >= 60 || !isVisible(node) || isPasswordEl(node)) return;
      visited++;
      if (depth > 0) {
        const tag = (node.localName || '').toLowerCase();
        if (tag !== 'button' && tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
          let direct = '';
          for (const child of node.childNodes) {
            if (child.nodeType === 3) direct += ' ' + child.textContent;
          }
          direct = normText(direct);
          if (direct && direct.length <= 80 && direct !== excludeName && !seen.has(direct)) {
            seen.add(direct);
            if (NUMERIC_OR_PRICE_RE.test(direct)) numeric.push(direct);
            else semantic.push(direct);
          }
        }
      }
      if (depth < 4) {
        for (const ch of node.children) {
          if (visited >= 60) break;
          walk(ch, depth + 1);
        }
      }
    }
    walk(container, 0);
    return semantic.concat(numeric);
  }

  function scopeMatches(el, scope) {
    if (!isVisible(el) || !scope) return false;
    if (scope.tag && (el.localName || '').toLowerCase() !== String(scope.tag).toLowerCase()) return false;
    if (scope.role && implicitRole(el) !== String(scope.role).toLowerCase()) return false;
    if (scope.test_id && getTestId(el) !== String(scope.test_id)) return false;
    if (scope.dom_id && getStableDomId(el) !== String(scope.dom_id)) return false;
    if (scope.has_text) {
      const needle = normText(scope.has_text).toLowerCase();
      const hay = normText(el.innerText || el.textContent).toLowerCase();
      if (hay.indexOf(needle) < 0) return false;
    }
    return true;
  }

  function findScopedMatches(scope, target) {
    const all = Array.from(document.querySelectorAll('*'));
    if (!scope) {
      return all.filter(el => targetMatches(el, target));
    }
    const candidates = all.filter(el => scopeMatches(el, scope));
    // Innermost Scope Container rule: drop containers enclosing another matching scope container.
    const innermost = candidates.filter(sc =>
      !candidates.some(other => other !== sc && sc.contains(other))
    );
    const seen = new Set();
    const matched = [];
    for (const sc of innermost) {
      for (const el of sc.querySelectorAll('*')) {
        if (!seen.has(el) && targetMatches(el, target)) {
          seen.add(el);
          matched.push(el);
        }
      }
    }
    return matched;
  }
"""

INSPECT_POINT_JS = (
    "({x, y}) => {"
    + _DOM_CORE_JS
    + r"""
  const raw = hitElementAt(x, y);
  if (!raw) {
    return {
      tree_verified: false,
      fallback_reason: 'no_dom_element_at_point',
      is_password: false,
      scope: null,
      target: null,
      bounds: null,
      visible_label: ''
    };
  }
  const el = normalizeTarget(raw);
  const r = el.getBoundingClientRect();
  const bounds = [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
  const isPwd = isPasswordEl(el);
  const visLabel = getAccessibleName(el);
  const opaque = isOpaqueCanvas(el);
  if (opaque) {
    return {
      tree_verified: false,
      fallback_reason: opaque,
      is_password: isPwd,
      scope: null,
      target: { tag: (el.localName || '').toLowerCase() },
      bounds,
      visible_label: visLabel
    };
  }
  const targetSpec = buildTargetSpec(el);
  const direct = findScopedMatches(null, targetSpec);
  if (direct.length === 1 && direct[0] === el) {
    return {
      tree_verified: true,
      fallback_reason: null,
      is_password: isPwd,
      scope: null,
      target: targetSpec,
      bounds,
      visible_label: visLabel
    };
  }
  let resolvedScope = null;
  let anc = el.parentElement;
  for (let depth = 0; anc && anc !== document.body && anc !== document.documentElement && depth < 8 && !resolvedScope; depth++, anc = anc.parentElement) {
    const ancTag = (anc.localName || '').toLowerCase();
    const ancRole = implicitRole(anc);
    const ancTestId = getTestId(anc);
    const ancDomId = getStableDomId(anc);
    const baseScope = { tag: ancTag };
    if (ancRole) baseScope.role = ancRole;
    if (ancTestId) {
      const s = { ...baseScope, test_id: ancTestId };
      const m = findScopedMatches(s, targetSpec);
      if (m.length === 1 && m[0] === el) { resolvedScope = s; break; }
    }
    if (ancDomId) {
      const s = { ...baseScope, dom_id: ancDomId };
      const m = findScopedMatches(s, targetSpec);
      if (m.length === 1 && m[0] === el) { resolvedScope = s; break; }
    }
    const texts = collectScopeTexts(anc, targetSpec.name || '');
    for (const txt of texts) {
      const s = { ...baseScope, has_text: txt };
      const m = findScopedMatches(s, targetSpec);
      if (m.length === 1 && m[0] === el) { resolvedScope = s; break; }
    }
  }
  if (resolvedScope) {
    return {
      tree_verified: true,
      fallback_reason: null,
      is_password: isPwd,
      scope: resolvedScope,
      target: targetSpec,
      bounds,
      visible_label: visLabel
    };
  }
  return {
    tree_verified: false,
    fallback_reason: direct.length > 1 ? 'ambiguous_siblings' : 'unverifiable_selector',
    is_password: isPwd,
    scope: null,
    target: targetSpec,
    bounds,
    visible_label: visLabel
  };
}
"""
)

LOCATE_ELEMENT_JS = (
    "(locator) => {"
    + _DOM_CORE_JS
    + r"""
  if (!locator || !locator.target) {
    return { count: 0, matches: [] };
  }
  const found = findScopedMatches(locator.scope || null, locator.target);
  if (found.length === 1) {
    const el = found[0];
    const r = el.getBoundingClientRect();
    const outOfView = r.bottom <= 0 || r.top >= window.innerHeight || r.right <= 0 || r.left >= window.innerWidth;
    if (outOfView && typeof el.scrollIntoView === 'function') {
      el.scrollIntoView({ block: 'center', inline: 'nearest' });
    }
  }
  const matches = found.map(el => {
    const r = el.getBoundingClientRect();
    const isPwd = isPasswordEl(el);
    const tag = (el.localName || '').toLowerCase();
    let val = '';
    if (!isPwd) {
      if (tag === 'input' || tag === 'textarea' || tag === 'select') {
        val = String(el.value || '');
      } else {
        val = normText(el.innerText || el.textContent);
      }
    }
    return {
      x: Math.round(r.left + r.width / 2),
      y: Math.round(r.top + r.height / 2),
      bounds: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
      tag,
      role: implicitRole(el),
      name: getAccessibleName(el),
      value: val,
      is_enabled: !el.disabled,
      is_password: isPwd
    };
  });
  return { count: matches.length, matches };
}
"""
)


def normalize_inspect_result(data: dict) -> dict:
    return {
        "platform": "browser",
        "tree_verified": bool(data.get("tree_verified")),
        "fallback_reason": data.get("fallback_reason"),
        "is_password": bool(data.get("is_password")),
        "scope": data.get("scope"),
        "target": data.get("target"),
        "bounds": data.get("bounds"),
        "visible_label": data.get("visible_label") or "",
    }


def poll_locate(query_fn, tree_locator: dict, *, timeout_s: float = 3.0, allow_zero: bool = False) -> dict:
    """Shared polling & strict count enforcement for all browser drivers."""
    if not isinstance(tree_locator, dict) or not isinstance(tree_locator.get("target"), dict):
        err = LookupError("Invalid tree locator: missing target criteria")
        err.dispatched = False
        raise err
    payload = {"scope": tree_locator.get("scope"), "target": tree_locator["target"]}
    deadline = time.monotonic() + max(0.0, min(30.0, float(timeout_s)))
    data = {"count": 0, "matches": []}
    while True:
        data = query_fn(payload) or {"count": 0, "matches": []}
        count = int(data.get("count") or 0)
        if allow_zero and count == 0:
            break
        if not allow_zero and count == 1:
            break
        if count > 1 or time.monotonic() >= deadline:
            break
        time.sleep(0.15)
    count = int(data.get("count") or 0)
    matches = data.get("matches") or []
    if allow_zero:
        return {"count": count, "matches": matches, "match": matches[0] if count == 1 else None}
    if count == 0:
        err = LookupError(f"Element not found for tree locator: {tree_locator}")
        err.dispatched = False
        raise err
    if count > 1:
        err = LookupError(f"Ambiguous tree locator matched {count} elements; refusing to guess: {tree_locator}")
        err.dispatched = False
        raise err
    return {"count": 1, "matches": matches, "match": matches[0]}
