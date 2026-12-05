/**
 * window-bridge.js  (isolated world, same sites as window-active.js)
 *
 * The page world cannot use chrome.storage, so this script reads the per-site
 * "policies" and the logging flag and hands them over with window.postMessage.
 * Needs src/lib/match.js (loaded just before it).
 */
(() => {
  'use strict';

  const send = (unblock, log) =>
    window.postMessage({ __unlockTab: true, kind: 'window-config', unblock, log }, '*');

  const compute = (settings) => {
    const unblock = new Set();
    for (const [rule, events] of Object.entries(settings.policies || {})) {
      if (Array.isArray(events) && globalThis.UnlockMatch.matchesUrl(rule, location.href)) {
        events.forEach((name) => unblock.add(name));
      }
    }
    return [[...unblock], Boolean(settings.log)];
  };

  let last = [[], false];
  const push = () => send(...last);

  chrome.storage.local.get({ policies: {}, log: false }, (settings) => {
    last = compute(settings);
    push();
  });
  document.addEventListener('DOMContentLoaded', push); // in case the page world loaded a moment later

  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local' || !(changes.policies || changes.log)) return;
    chrome.storage.local.get({ policies: {}, log: false }, (settings) => {
      last = compute(settings);
      push();
    });
  });
})();
