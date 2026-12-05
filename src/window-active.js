/**
 * window-active.js  (page world, document_start, only on sites you enabled)
 *
 * Makes the page believe it is always the visible, focused tab:
 *   1. visibility properties  -> document.hidden / visibilityState (+ webkit/moz variants)
 *   2. visibility events      -> visibilitychange, webkitvisibilitychange, mozvisibilitychange
 *   3. focus-style events     -> blur, focus (on window/document) and mouseleave (on the page)
 *   4. document.hasFocus()    -> true
 *   5. requestAnimationFrame  -> keeps firing while the tab is hidden
 *
 * Per-site "policies" can unblock some of these again: blur, focus, mouseleave, visibility.
 * window-bridge.js (isolated world) sends the policy and the logging flag.
 */
(() => {
  'use strict';

  const GUARD = Symbol.for('unlocktab.window');
  if (window[GUARD]) return; // two overlapping rules can inject us twice
  Object.defineProperty(window, GUARD, { value: true });

  const cfg = { unblock: new Set(), log: false };
  const blocked = (name) => !cfg.unblock.has(name);

  // ---- optional console logging (turn on in the options page) --------------
  const lastLog = new Map();
  const log = (key, ...rest) => {
    if (!cfg.log) return;
    const now = Date.now();
    if (now - (lastLog.get(key) || 0) < 1000) return; // at most once a second per message
    lastLog.set(key, now);
    console.log('%c[TabShift]', 'color:#EF4444;font-weight:bold', key, ...rest);
  };

  // ---- 1. visibility properties ---------------------------------------------
  const originals = {};
  const spoof = (prop, fake) => {
    const desc = Object.getOwnPropertyDescriptor(Document.prototype, prop);
    if (!desc || !desc.get) return; // e.g. mozHidden only exists in Firefox
    originals[prop] = desc;
    Object.defineProperty(Document.prototype, prop, {
      configurable: true,
      enumerable: desc.enumerable,
      get() {
        if (!blocked('visibility')) return desc.get.call(this);
        log('page read document.' + prop, '-> ' + fake);
        return fake;
      },
    });
  };
  spoof('hidden', false);
  spoof('webkitHidden', false);
  spoof('mozHidden', false);
  spoof('visibilityState', 'visible');
  spoof('webkitVisibilityState', 'visible');
  spoof('mozVisibilityState', 'visible');

  const realHidden = () => (originals.hidden ? originals.hidden.get.call(document) : false);

  // ---- 4. document.hasFocus() ------------------------------------------------
  const nativeHasFocus = Document.prototype.hasFocus;
  Object.defineProperty(Document.prototype, 'hasFocus', {
    configurable: true,
    writable: true,
    value: function hasFocus() {
      if (!blocked('focus')) return nativeHasFocus.call(this);
      log('page called document.hasFocus()', '-> true');
      return true;
    },
  });

  // ---- 5. requestAnimationFrame keeps running in hidden tabs -------------------
  // Browsers stop calling rAF callbacks in hidden tabs. While the tab is really
  // hidden we also arm a timer for every request; whichever fires first runs
  // the callback once. (Hidden tabs clamp timers to ~1s, so it ticks slowly,
  // but it never stops.)
  const nativeRAF = window.requestAnimationFrame;
  const nativeCAF = window.cancelAnimationFrame;
  if (typeof nativeRAF === 'function' && typeof nativeCAF === 'function') {
    const pending = new Map();
    let nextId = 0x40000000; // far above native ids, so cancel can tell them apart

    const run = (id, entry, timestamp) => {
      if (entry.done) return;
      entry.done = true;
      clearTimeout(entry.timer);
      nativeCAF.call(window, entry.native);
      pending.delete(id);
      entry.callback(timestamp);
    };
    const arm = (id, entry) => {
      if (entry.done || entry.timer) return;
      entry.timer = setTimeout(() => run(id, entry, performance.now()), 100);
    };

    window.requestAnimationFrame = function requestAnimationFrame(callback) {
      if (typeof callback !== 'function' || !blocked('visibility')) {
        return nativeRAF.call(window, callback);
      }
      const id = ++nextId;
      const entry = { done: false, native: 0, timer: 0, callback };
      entry.native = nativeRAF.call(window, (timestamp) => run(id, entry, timestamp));
      pending.set(id, entry);
      if (realHidden()) arm(id, entry);
      return id;
    };

    window.cancelAnimationFrame = function cancelAnimationFrame(id) {
      const entry = pending.get(id);
      if (!entry) return nativeCAF.call(window, id);
      entry.done = true;
      clearTimeout(entry.timer);
      nativeCAF.call(window, entry.native);
      pending.delete(id);
    };

    // The tab just went hidden: requests already waiting on a native frame need a timer too.
    window.addEventListener(
      'visibilitychange',
      () => {
        if (realHidden()) pending.forEach((entry, id) => arm(id, entry));
      },
      true
    );
  }

  // ---- 2 + 3. events -------------------------------------------------------------
  const isPageTarget = (target) =>
    target === window || target === document;
  const isMouseLeaveTarget = (target) =>
    target === document || target === document.documentElement || target === document.body;

  // Capture phase on window = we run before any page listener.
  const swallow = (event) => {
    let kill = false;
    switch (event.type) {
      case 'visibilitychange':
      case 'webkitvisibilitychange':
      case 'mozvisibilitychange':
        kill = blocked('visibility');
        break;
      case 'blur':
        kill = blocked('blur') && isPageTarget(event.target);
        break;
      case 'focus':
        kill = blocked('focus') && isPageTarget(event.target);
        break;
      case 'mouseleave':
        kill = blocked('mouseleave') && isMouseLeaveTarget(event.target);
        break;
      default:
    }
    if (kill) {
      log('blocked ' + event.type + ' event');
      event.stopImmediatePropagation();
    }
  };
  ['visibilitychange', 'webkitvisibilitychange', 'mozvisibilitychange', 'blur', 'focus', 'mouseleave'].forEach(
    (type) => window.addEventListener(type, swallow, true)
  );

  // ---- settings from window-bridge.js ----------------------------------------------
  window.addEventListener('message', (event) => {
    const data = event.data;
    if (event.source !== window || !data || data.__unlockTab !== true || data.kind !== 'window-config') return;
    cfg.unblock = new Set(Array.isArray(data.unblock) ? data.unblock : []);
    cfg.log = Boolean(data.log);
  });
})();
