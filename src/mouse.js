/**
 * mouse.js  (isolated world; document_start on sites you enabled, or added to the
 * page that is already open when you switch Mouse Controls on in the popup)
 *
 * Defeats the usual "restricted page" tricks:
 *   events      contextmenu / copy / cut / paste / selectstart blockers, inline
 *               on*="return false", alert() on right-click, right-button
 *               mousedown/mouseup blockers, Ctrl+C/X/V/A blockers, paste limits
 *               done in an `input` handler
 *   overlays    invisible elements laid over an image / text / canvas
 *   CSS         user-select: none, pointer-events: none on images
 *               (injected inside an @layer so it also beats !important rules)
 *   late start  when added to an already-loaded page, inline handlers are
 *               stripped and watched for
 *
 * mouse-main.js (page world) handles what only the page's own JS can touch.
 */
(() => {
  'use strict';

  if (window.__unlockTabMouse) return; // isolated world: invisible to the page
  window.__unlockTabMouse = true;

  const lateInjection = document.readyState !== 'loading';

  // Capture-phase listeners on window run before any page handler, so
  // stopImmediatePropagation() means the site's blocking code never executes.
  // preventDefault() is never called: the browser's own behaviour stays intact.
  const on = (type, fn) => window.addEventListener(type, fn, true);

  // -------------------------------------------------------------------------
  // 1. Events pages use to block copy / paste / selection / context menu
  // -------------------------------------------------------------------------
  let imagePasteInProgress = false;
  const swallow = (event) => {
    const hasImage = event.type === 'paste' && Array.from(event.clipboardData?.items || [])
      .some((item) => item.kind === 'file' && /^image\//i.test(item.type));
    if (hasImage) {
      // Preserve the site's image-upload handler and any native input events
      // immediately following this paste, without changing text-paste handling.
      imagePasteInProgress = true;
      setTimeout(() => { imagePasteInProgress = false; }, 0);
      return;
    }
    event.stopImmediatePropagation();
  };
  ['copy', 'cut', 'paste', 'beforecopy', 'beforecut', 'beforepaste', 'selectstart'].forEach((type) =>
    on(type, swallow)
  );

  on('contextmenu', (event) => {
    if (rightClickActive) scheduleRestore(300);
    event.stopImmediatePropagation();
  });

  // -------------------------------------------------------------------------
  // 2. Keyboard shortcuts blocked by keydown handlers (Ctrl+C / X / V / A ...)
  // -------------------------------------------------------------------------
  const isClipboardShortcut = (event) => {
    const key = (event.key || '').toLowerCase();
    if ((event.ctrlKey || event.metaKey) && !event.altKey && key.length === 1 && 'cxva'.includes(key)) {
      return true;
    }
    return key === 'insert' && (event.ctrlKey || event.shiftKey);
  };
  ['keydown', 'keypress', 'keyup'].forEach((type) =>
    on(type, (event) => {
      if (isClipboardShortcut(event)) event.stopImmediatePropagation();
    })
  );

  // -------------------------------------------------------------------------
  // 3. Paste limits implemented in an `input` / `beforeinput` handler
  //    The paste-type events are swallowed, then a neutral `input` event is
  //    sent so frameworks (React, Vue, ...) still notice the value changed.
  // -------------------------------------------------------------------------
  const PASTE_INPUT_TYPES = new Set([
    'insertFromPaste',
    'insertFromPasteAsQuotation',
    'insertFromDrop',
    'insertFromYank',
  ]);

  on('beforeinput', (event) => {
    if (!imagePasteInProgress && PASTE_INPUT_TYPES.has(event.inputType)) event.stopImmediatePropagation();
  });

  on('input', (event) => {
    if (imagePasteInProgress || !PASTE_INPUT_TYPES.has(event.inputType)) return;
    event.stopImmediatePropagation();
    event.target.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
  });

  // -------------------------------------------------------------------------
  // 4. Right-button mouse events + invisible overlays
  // -------------------------------------------------------------------------
  const RC_ATTR = 'data-unlocktab-rc';
  let rightClickActive = false;
  let restoreTimer = null;
  let disabled = []; // [{ el, value, priority }]

  const MEDIA_TAGS = new Set(['IMG', 'VIDEO', 'CANVAS', 'PICTURE', 'AUDIO', 'SVG', 'OBJECT', 'EMBED', 'IFRAME']);
  const INTERACTIVE_TAGS = new Set(['A', 'BUTTON', 'INPUT', 'TEXTAREA', 'SELECT', 'LABEL', 'SUMMARY', 'OPTION']);

  // "Real content" = something the user wants the context menu for. Empty
  // elements stacked above it are treated as blocking overlays.
  const isRealContent = (el) => {
    const tag = el.tagName.toUpperCase();
    if (MEDIA_TAGS.has(tag) || INTERACTIVE_TAGS.has(tag) || el.isContentEditable) return true;
    for (const node of el.childNodes) {
      if (node.nodeType === Node.TEXT_NODE && node.nodeValue.trim()) return true;
    }
    const bg = getComputedStyle(el).backgroundImage;
    return Boolean(bg) && bg !== 'none';
  };

  const pickOverlays = (stack) => {
    const overlays = [];
    for (const el of stack) {
      if (el === document.documentElement || el === document.body) return [];
      if (isRealContent(el)) {
        // Never disable an ancestor: its child would inherit pointer-events: none.
        return overlays.filter((overlay) => !overlay.contains(el));
      }
      overlays.push(el);
    }
    return [];
  };

  const disableOverlays = (x, y) => {
    let stack = [];
    try {
      stack = document.elementsFromPoint(x, y) || [];
    } catch (_) {
      /* ignore */
    }
    for (const el of pickOverlays(stack)) {
      disabled.push({
        el,
        value: el.style.getPropertyValue('pointer-events'),
        priority: el.style.getPropertyPriority('pointer-events'),
      });
      el.style.setProperty('pointer-events', 'none', 'important');
    }
  };

  const restoreOverlays = () => {
    for (const { el, value, priority } of disabled) {
      if (value) el.style.setProperty('pointer-events', value, priority);
      else el.style.removeProperty('pointer-events');
    }
    disabled = [];
  };

  const beginRightClick = (x, y) => {
    endRightClick();
    const root = document.documentElement;
    if (!root) return;
    rightClickActive = true;
    root.setAttribute(RC_ATTR, ''); // lets the CSS below make images/canvas clickable again
    disableOverlays(x, y);
    scheduleRestore(5000); // safety net if no mouseup / contextmenu ever arrives
  };

  function endRightClick() {
    clearTimeout(restoreTimer);
    restoreTimer = null;
    restoreOverlays();
    rightClickActive = false;
    if (document.documentElement) document.documentElement.removeAttribute(RC_ATTR);
  }

  function scheduleRestore(ms) {
    clearTimeout(restoreTimer);
    restoreTimer = setTimeout(endRightClick, ms);
  }

  // Inline onmousedown="return false" stops text selection with the left button.
  const hasInlineBlocker = (el) => {
    for (let node = el; node && node.nodeType === Node.ELEMENT_NODE; node = node.parentElement) {
      const code = node.getAttribute('onmousedown');
      if (code && /return\s+false|preventDefault/.test(code)) return true;
    }
    return false;
  };

  const onMouseEvent = (event) => {
    if (!event.isTrusted) return; // ignore scripted events, only real clicks

    if (event.button === 2) {
      if ((event.type === 'mousedown' || event.type === 'pointerdown') && !rightClickActive) {
        beginRightClick(event.clientX, event.clientY);
      } else if ((event.type === 'mouseup' || event.type === 'pointerup') && rightClickActive) {
        scheduleRestore(400);
      }
      event.stopImmediatePropagation(); // kills "if (e.button == 2) alert(...)" blockers
      return;
    }

    if (event.type === 'mousedown' && event.button === 0) {
      const el = event.target;
      if (hasInlineBlocker(el)) event.stopImmediatePropagation();
      // Fallback for browsers without @layer support: if this element is still
      // unselectable, force it.
      if (el && el.nodeType === Node.ELEMENT_NODE) {
        const style = getComputedStyle(el);
        if (style.userSelect === 'none' || style.webkitUserSelect === 'none') {
          el.style.setProperty('user-select', 'text', 'important');
          el.style.setProperty('-webkit-user-select', 'text', 'important');
        }
      }
    }
  };
  ['mousedown', 'mouseup', 'pointerdown', 'pointerup', 'auxclick'].forEach((type) => on(type, onMouseEvent));

  // -------------------------------------------------------------------------
  // 5. CSS overrides (copy-protection bypass)
  // -------------------------------------------------------------------------
  // Declared inside an @layer: important declarations in a layer beat important
  // declarations outside layers, even inline style="...!important". The same
  // rules are repeated outside the layer for browsers that lack @layer.
  const RULES = `
    *, *::before, *::after {
      -webkit-user-select: text !important;
      user-select: text !important;
      -webkit-touch-callout: default !important;
    }
    html[${RC_ATTR}] img, html[${RC_ATTR}] video,
    html[${RC_ATTR}] canvas, html[${RC_ATTR}] picture {
      pointer-events: auto !important;
    }`;
  const CSS = `${RULES}\n@layer unlocktab { ${RULES} }`;
  const STYLE_ID = '__unlocktab_style';

  let styleEl = null;
  const ensureStyle = () => {
    const parent = document.head || document.documentElement;
    if (!parent) return;
    if (!styleEl) {
      styleEl = document.createElement('style');
      styleEl.id = STYLE_ID;
      styleEl.textContent = CSS;
    }
    if (!styleEl.isConnected) parent.appendChild(styleEl);
  };
  ensureStyle();
  document.addEventListener('DOMContentLoaded', ensureStyle);

  // Pages sometimes delete injected styles: put ours back.
  if (document.documentElement) {
    new MutationObserver(() => {
      if (styleEl && !styleEl.isConnected) ensureStyle();
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  // -------------------------------------------------------------------------
  // 6. Added to an already-loaded page: strip inline blockers that already exist, and new ones
  // -------------------------------------------------------------------------
  if (lateInjection) {
    const ATTRS = ['oncontextmenu', 'oncopy', 'oncut', 'onpaste', 'onselectstart', 'onbeforecopy', 'onbeforecut', 'onbeforepaste'];
    const selector = ATTRS.map((name) => `[${name}]`).join(',');
    const strip = (root) => {
      if (root.nodeType !== Node.ELEMENT_NODE && root.nodeType !== Node.DOCUMENT_NODE) return;
      if (root.nodeType === Node.ELEMENT_NODE) ATTRS.forEach((name) => root.removeAttribute(name));
      root.querySelectorAll(selector).forEach((el) => ATTRS.forEach((name) => el.removeAttribute(name)));
    };
    strip(document);
    new MutationObserver((records) => {
      for (const record of records) {
        if (record.type === 'attributes') record.target.removeAttribute(record.attributeName);
        else record.addedNodes.forEach(strip);
      }
    }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ATTRS });
  }
})();
