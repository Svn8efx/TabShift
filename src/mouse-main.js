/**
 * mouse-main.js  (page world; injected together with mouse.js)
 *
 * Things only the page's own JavaScript world can change:
 *   - getSelection().removeAllRanges() / empty() while text is selected
 *   - preventDefault() / returnValue on copy-, paste- and menu-type events
 *     (matters when we are injected late and the page's handlers already exist)
 *   - on<event> handler properties such as document.oncontextmenu = ...
 */
(() => {
  'use strict';

  const GUARD = Symbol.for('unlocktab.mouse');
  if (window[GUARD]) return;
  Object.defineProperty(window, GUARD, { value: true });

  const BLOCKED_TYPES = new Set([
    'contextmenu', 'copy', 'cut', 'paste', 'beforecopy', 'beforecut', 'beforepaste', 'selectstart',
  ]);

  // Image uploads often rely on the site cancelling the native paste and handling
  // the clipboard file itself. Keep the original protection for text pastes.
  const isImagePaste = (event) => event.type === 'paste' && Array.from(event.clipboardData?.items || [])
    .some((item) => item.kind === 'file' && /^image\//i.test(item.type));

  // ---- keep the user's text selection ---------------------------------------
  // Anti-copy pages clear the selection with getSelection().removeAllRanges().
  // We ignore those calls while something is selected. Programmatic selection
  // code does `removeAllRanges(); addRange(r)` and Chrome ignores addRange()
  // while a range exists, so addRange is wrapped to clear the old range first.
  const proto = window.Selection && window.Selection.prototype;
  if (proto) {
    const nativeRemoveAll = proto.removeAllRanges;
    const nativeEmpty = proto.empty;
    const nativeAddRange = proto.addRange;
    const keep = (selection) => selection.rangeCount > 0 && !selection.isCollapsed;

    Object.defineProperty(proto, 'removeAllRanges', {
      configurable: true,
      writable: true,
      value: function removeAllRanges() {
        if (keep(this)) return undefined;
        return nativeRemoveAll.call(this);
      },
    });
    if (nativeEmpty) {
      Object.defineProperty(proto, 'empty', {
        configurable: true,
        writable: true,
        value: function empty() {
          if (keep(this)) return undefined;
          return nativeEmpty.call(this);
        },
      });
    }
    Object.defineProperty(proto, 'addRange', {
      configurable: true,
      writable: true,
      value: function addRange(range) {
        if (this.rangeCount > 0) nativeRemoveAll.call(this);
        return nativeAddRange.call(this, range);
      },
    });
  }

  // ---- neutralise preventDefault() on blocked event types --------------------
  const nativePreventDefault = Event.prototype.preventDefault;
  Object.defineProperty(Event.prototype, 'preventDefault', {
    configurable: true,
    writable: true,
    value: function preventDefault() {
      if (BLOCKED_TYPES.has(this.type) && !isImagePaste(this)) return undefined;
      return nativePreventDefault.apply(this, arguments);
    },
  });

  const returnValue = Object.getOwnPropertyDescriptor(Event.prototype, 'returnValue');
  if (returnValue && returnValue.set) {
    Object.defineProperty(Event.prototype, 'returnValue', {
      configurable: true,
      enumerable: returnValue.enumerable,
      get: returnValue.get,
      set(value) {
        if (BLOCKED_TYPES.has(this.type) && !isImagePaste(this)) return;
        returnValue.set.call(this, value);
      },
    });
  }

  // ---- clear on<event> handler properties that already exist ------------------
  const clearHandlers = () => {
    const targets = [window, document, document.documentElement, document.body];
    for (const target of targets) {
      if (!target) continue;
      for (const type of BLOCKED_TYPES) {
        const name = 'on' + type;
        try {
          if (name in target && target[name]) target[name] = null;
        } catch (_) {
          /* ignore */
        }
      }
    }
  };
  clearHandlers();
  document.addEventListener('DOMContentLoaded', clearHandlers);
  window.addEventListener('load', clearHandlers);
})();
