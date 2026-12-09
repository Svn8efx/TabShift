/**
 * background.js  (MV3 service worker)
 *
 * - Registers the content scripts ONLY for the sites you enabled (nothing is
 *   injected anywhere else) and keeps that in sync with your settings.
 * - Popup switches last only while you stay on the site: when a tab moves to
 *   another site, the "until you leave this site" rules are removed again.
 * - "Force Paste" (right-click inside a text box): pastes the clipboard text
 *   into the field even when the page blocks pasting.
 * - Toolbar icon per tab: red = nothing on for this site, yellow = one feature,
 *   green = both. The badge shows which (M = Mouse, W = Window).
 * - Context-menu commands and the messages the popup / options page send.
 */
importScripts('src/lib/match.js');
const M = globalThis.UnlockMatch;

const DEFAULTS = { mouseHosts: [], windowHosts: [], policies: {}, log: false, reloadOnChange: true, resetOnLeave: true };
const KEYS = { mouse: 'mouseHosts', window: 'windowHosts' }; // saved lists (kept until you remove them)
const TEMP_KEYS = { mouse: 'tempMouseHosts', window: 'tempWindowHosts' }; // "until you leave this site" lists
const TEMP_DEFAULTS = { tempMouseHosts: [], tempWindowHosts: [] };
const COLORS = { red: '#EF4444', yellow: '#F59E0B', green: '#22C55E' }; // same as the dot in the icons
const SETTING_KEYS = Object.keys(DEFAULTS);

const SCRIPTS = {
  window: [
    { id: 'w-main', js: ['src/window-active.js'], world: 'MAIN' },
    { id: 'w-iso', js: ['src/lib/match.js', 'src/window-bridge.js'], world: 'ISOLATED' },
  ],
  mouse: [
    { id: 'm-main', js: ['src/mouse-main.js'], world: 'MAIN' },
    { id: 'm-iso', js: ['src/lib/match.js', 'src/mouse.js'], world: 'ISOLATED' },
  ],
};

const TEST_URLS = {
  mouse: 'https://webbrowsertools.com/test-right-click/',
  window: 'https://webbrowsertools.com/test-always-active/',
};

const isWebUrl = (url) => /^https?:\/\//i.test(url || '');
// Saved settings live in storage.local; the temporary lists live in storage.session (cleared when the browser closes).
const getSettings = async () => ({
  ...DEFAULTS,
  ...(await chrome.storage.local.get(DEFAULTS)),
  ...(await chrome.storage.session.get(TEMP_DEFAULTS)),
});

// ---------------------------------------------------------------------------
// Content-script registration (only for enabled sites)
// ---------------------------------------------------------------------------
// A short, stable id for a rule. Unchanged rules keep their registration, so nothing is ever
// unregistered only to be registered again (a page that starts loading in between would miss it).
const ruleId = (rule) => {
  let hash = 5381;
  for (const char of M.format(rule)) hash = ((hash << 5) + hash + char.charCodeAt(0)) >>> 0;
  return hash.toString(36);
};

const fingerprint = (r) =>
  JSON.stringify([r.matches, r.excludeMatches || [], r.js, r.world, r.runAt, r.allFrames, Boolean(r.persistAcrossSessions)]);

async function syncScripts() {
  const settings = await getSettings();

  // What should be registered: the saved rules (kept across restarts) plus the
  // "until you leave this site" rules (gone when the browser closes).
  const wanted = new Map();
  const add = (feature, rule, saved) => {
    const patterns = M.toMatchPatterns(rule);
    if (!patterns) return;
    for (const spec of SCRIPTS[feature]) {
      const id = `ut-${spec.id}-${saved ? 's' : 't'}-${ruleId(rule)}`;
      wanted.set(id, {
        id,
        matches: patterns.matches,
        ...(patterns.excludeMatches.length ? { excludeMatches: patterns.excludeMatches } : {}),
        js: spec.js,
        runAt: 'document_start',
        allFrames: true,
        world: spec.world,
        persistAcrossSessions: saved,
      });
    }
  };
  for (const feature of Object.keys(KEYS)) {
    const saved = settings[KEYS[feature]];
    const savedRules = new Set(saved.map((rule) => M.format(rule)));
    saved.forEach((rule) => add(feature, rule, true));
    settings[TEMP_KEYS[feature]].forEach((rule) => {
      if (!savedRules.has(M.format(rule))) add(feature, rule, false);
    });
  }

  // Only touch what changed.
  const existing = (await chrome.scripting.getRegisteredContentScripts()).filter((script) => script.id.startsWith('ut-'));
  const existingById = new Map(existing.map((script) => [script.id, script]));
  const created = [];
  const changed = [];
  for (const [id, registration] of wanted) {
    const current = existingById.get(id);
    if (!current) created.push(registration);
    else if (fingerprint(current) !== fingerprint(registration)) {
      const { persistAcrossSessions, ...update } = registration; // cannot be updated, and it is part of the id
      changed.push(update);
    }
  }
  const stale = existing.filter((script) => !wanted.has(script.id)).map((script) => script.id);

  if (created.length) await chrome.scripting.registerContentScripts(created);
  if (changed.length) await chrome.scripting.updateContentScripts(changed);
  if (stale.length) await chrome.scripting.unregisterContentScripts({ ids: stale });
  await updateForcePasteMenu(settings);
}

// Force Paste appears in the right-click menu only on sites where Mouse Controls are on (saved or
// "until you leave this site" rules): that is where a site blocks pasting and the user took control.
// Elsewhere it is hidden. Chrome's documentUrlPatterns cannot exclude, so a "*.example.com" rule also
// shows it on example.com itself.
async function updateForcePasteMenu(settings) {
  const rules = settings.mouseHosts.concat(settings.tempMouseHosts);
  const patterns = [...new Set(rules.flatMap((rule) => (M.toMatchPatterns(rule) || { matches: [] }).matches))];
  const props = patterns.length ? { visible: true, documentUrlPatterns: patterns } : { visible: false };
  try {
    await chrome.contextMenus.update('force-paste', props);
  } catch (error) {
    // the menu is not built yet (first start): buildMenus() runs, then sync() calls this again
  }
}

// Never run two syncs at once.
let syncChain = Promise.resolve();
const sync = () => {
  syncChain = syncChain.then(syncScripts, syncScripts);
  return syncChain;
};

// ---------------------------------------------------------------------------
// Per-site switches (what the popup and the context menu do)
// ---------------------------------------------------------------------------
// `saved` = true keeps the site until you remove it (Options page, "always allow" menu items).
// `saved` = false keeps it only until you move to another site (the popup switches, by default).
async function setSite(feature, tab, enabled, saved) {
  if (!tab || !isWebUrl(tab.url)) return { ok: false, message: 'TabShift only works on http(s) pages.' };

  const savedKey = KEYS[feature];
  const tempKey = TEMP_KEYS[feature];
  const settings = await getSettings();
  const host = new URL(tab.url).hostname.toLowerCase();
  let savedList = settings[savedKey].slice();
  let tempList = settings[tempKey].slice();
  const matches = (rule) => M.matchesUrl(rule, tab.url);

  if (enabled) {
    if (saved) {
      if (!savedList.some(matches)) {
        savedList.push(host);
        tempList = tempList.filter((rule) => !M.targetsHostOnly(rule, host)); // upgrade: temporary -> saved
      }
    } else if (!savedList.some(matches) && !tempList.some(matches)) {
      tempList.push(host);
    }
  } else {
    savedList = savedList.filter((rule) => !M.targetsHostOnly(rule, host));
    tempList = tempList.filter((rule) => !M.targetsHostOnly(rule, host));
  }

  await trackTab(tab.id, tab.url); // so we know which site this tab is on when it leaves
  await chrome.storage.local.set({ [savedKey]: savedList });
  await chrome.storage.session.set({ [tempKey]: tempList });
  await sync(); // scripts must be registered BEFORE the page reloads

  // Mouse Controls switched ON: add them to the page that is already open, so they work at once and
  // nothing typed on the page is lost. The rule saved above covers the next page loads. Switching OFF,
  // Window Controls (they must be in place before the page starts), or a page that refuses: reload.
  const live = feature === 'mouse' && enabled && (await addMouseScriptsNow(tab.id));
  if (!live && settings.reloadOnChange) await chrome.tabs.reload(tab.id);

  return { ok: true, live, stillMatching: savedList.concat(tempList).filter(matches) };
}

// Adds the Mouse Controls scripts to an already-loaded tab (every frame). True only if both parts
// went in; mouse.js notices it was added late and also removes inline blockers already in the page.
async function addMouseScriptsNow(tabId) {
  const target = { tabId, allFrames: true };
  const results = await Promise.allSettled([
    chrome.scripting.executeScript({ target, files: ['src/mouse-main.js'], world: 'MAIN' }),
    chrome.scripting.executeScript({ target, files: ['src/lib/match.js', 'src/mouse.js'], world: 'ISOLATED' }),
  ]);
  return results.every((result) => result.status === 'fulfilled');
}

// ---------------------------------------------------------------------------
// Toolbar icon, badge and tooltip (per tab)
// ---------------------------------------------------------------------------
const iconPaths = (color) => ({
  16: `icons/status-${color}-16.png`,
  32: `icons/status-${color}-32.png`,
  48: `icons/status-${color}-48.png`,
  128: `icons/status-${color}-128.png`,
});

function describe(state) {
  if (!state.supported) return 'TabShift\nThis page type is not supported';
  const describeOn = (rules, temp) =>
    rules.length ? `ON (rule: ${rules[0]})` : temp.length ? 'ON (until you leave this site)' : 'OFF';
  const mouse = describeOn(state.mouseRules, state.mouseTemp);
  const win = describeOn(state.windowRules, state.windowTemp);
  return `TabShift - ${state.host}\nMouse: ${mouse}\nWindow: ${win}`;
}

async function refreshTab(tab) {
  if (!tab || tab.id == null || tab.id < 0) return;
  try {
    const settings = await getSettings();
    const state = M.siteState(tab.url, settings);
    const count = state.supported ? Number(state.mouse) + Number(state.window) : 0;
    const color = count === 0 ? 'red' : count === 1 ? 'yellow' : 'green';

    await chrome.action.setIcon({ tabId: tab.id, path: iconPaths(color) });
    await chrome.action.setBadgeText({
      tabId: tab.id,
      text: state.supported ? `${state.mouse ? 'M' : ''}${state.window ? 'W' : ''}` : '',
    });
    await chrome.action.setBadgeBackgroundColor({ tabId: tab.id, color: COLORS[color] });
    await chrome.action.setTitle({ tabId: tab.id, title: describe(state) });
    await keepLoaded(tab.id, state.supported && state.window);
  } catch (error) {
    // the tab was closed while we were working: nothing to do
  }
}

// ---------------------------------------------------------------------------
// Tabs with Window Controls ON: ask Chrome not to unload them automatically
// ---------------------------------------------------------------------------
// Memory Saver / automatic tab discarding unloads background tabs, which throws the page away.
// For a tab with Window Controls ON, TabShift sets autoDiscardable = false. This only asks Chrome
// not to AUTO-discard: it does not stop freezing or timer throttling. TabShift changes back only
// the tabs it changed itself (keptTabs), so a choice made in chrome://discards or by another
// extension is left alone. One change at a time, because keptTabs is read and written back.
let keepChain = Promise.resolve();
function keepLoaded(tabId, wanted) {
  const run = keepChain.then(() => keepLoadedNow(tabId, wanted));
  keepChain = run.catch(() => {});
  return run;
}

async function keepLoadedNow(tabId, wanted) { // wanted === null: the tab was closed
  const { keptTabs } = await chrome.storage.session.get({ keptTabs: {} });
  const ours = Boolean(keptTabs[tabId]);
  if (wanted === null) {
    if (!ours) return;
    delete keptTabs[tabId];
  } else {
    const tab = await chrome.tabs.get(tabId); // fresh values, not the ones from the event
    if (tab.discarded) return;                // already unloaded: handled when it loads again
    if (wanted && tab.autoDiscardable !== false) {
      await chrome.tabs.update(tabId, { autoDiscardable: false });
      keptTabs[tabId] = true;
    } else if (!wanted && ours) {
      if (tab.autoDiscardable === false) await chrome.tabs.update(tabId, { autoDiscardable: true });
      delete keptTabs[tabId];
    } else {
      return; // nothing to change
    }
  }
  await chrome.storage.session.set({ keptTabs });
}

async function refreshAll() {
  const tabs = await chrome.tabs.query({});
  await Promise.all(tabs.map(refreshTab));
}

// ---------------------------------------------------------------------------
// Leaving a site turns the "until you leave this site" switches off again
// ---------------------------------------------------------------------------
// We remember the last address of every tab. When a tab moves to another site (or closes) and no
// other tab is still on the old site, the temporary rules for the old site are removed.
// Saved rules (Options page, "always allow" menu items) are never touched.
let trackChain = Promise.resolve();
const trackTab = (tabId, url) => {
  trackChain = trackChain.then(() => trackTabNow(tabId, url)).catch(() => {});
  return trackChain;
};

async function trackTabNow(tabId, newUrl) { // newUrl === null: the tab was closed
  const { tabUrls } = await chrome.storage.session.get({ tabUrls: {} });
  const oldUrl = tabUrls[tabId] || '';
  const nextUrl = newUrl == null ? '' : newUrl;
  if (newUrl == null) delete tabUrls[tabId];
  else tabUrls[tabId] = nextUrl;
  await chrome.storage.session.set({ tabUrls });
  if (!isWebUrl(oldUrl) || oldUrl === nextUrl) return;

  const settings = await getSettings();
  const others = (await chrome.tabs.query({})).filter((tab) => tab.id !== tabId);
  for (const key of Object.values(TEMP_KEYS)) {
    const kept = settings[key].filter((rule) => {
      const leaving = M.matchesUrl(rule, oldUrl) && !M.matchesUrl(rule, nextUrl);
      const usedElsewhere = others.some((tab) => M.matchesUrl(rule, tab.url || ''));
      return !(leaving && !usedElsewhere);
    });
    if (kept.length !== settings[key].length) await chrome.storage.session.set({ [key]: kept });
  }
}

async function rememberAllTabs() {
  const tabs = await chrome.tabs.query({});
  const tabUrls = {};
  for (const tab of tabs) tabUrls[tab.id] = tab.url || '';
  await chrome.storage.session.set({ tabUrls });
}

chrome.tabs.onActivated.addListener(({ tabId }) => {
  chrome.tabs.get(tabId).then(refreshTab, () => {});
});
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
  if (changeInfo.url !== undefined || changeInfo.status !== undefined) trackTab(tabId, tab.url || '');
  if (changeInfo.url || changeInfo.status === 'loading' || changeInfo.status === 'complete') refreshTab(tab);
});
chrome.tabs.onRemoved.addListener((tabId) => {
  trackTab(tabId, null);
  keepLoaded(tabId, null).catch(() => {});
});

// Settings edited anywhere (options page, popup, context menu) -> re-register + redraw icons.
chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'session') {
    if (changes.tempMouseHosts || changes.tempWindowHosts) sync().then(refreshAll, refreshAll);
    return;
  }
  if (area !== 'local' || !SETTING_KEYS.some((key) => changes[key])) return;
  if (changes.mouseHosts || changes.windowHosts) sync().then(refreshAll, refreshAll);
  else refreshAll();
});

// ---------------------------------------------------------------------------
// Force Paste (right-click inside a text box)
// ---------------------------------------------------------------------------
// 1. read the clipboard text (a service worker has no clipboard, so a hidden page does it)
// 2. type that text into the focused field from outside the page. It is not a paste event,
//    so a page that blocks pasting (onpaste, paste limits in an input handler) never sees one.
async function readClipboardText() {
  try {
    await chrome.offscreen.createDocument({
      url: 'offscreen/clipboard.html',
      reasons: ['CLIPBOARD'],
      justification: 'Read the clipboard text for the Force Paste command',
    });
  } catch (error) {
    if (!/single offscreen document/i.test(String(error && error.message))) throw error; // already open is fine
  }
  try {
    const reply = await chrome.runtime.sendMessage({ target: 'offscreen', cmd: 'read-clipboard' });
    return reply && reply.ok ? reply.text : '';
  } finally {
    try {
      await chrome.offscreen.closeDocument();
    } catch (error) {
      /* already closed */
    }
  }
}

// Runs inside the page (injected), so it must not use anything from this file.
function insertTextIntoFocusedField(text) {
  let el = document.activeElement;
  while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
  if (!el) return { ok: false, message: 'Click inside a text box first.' };

  const notText = ['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'image', 'range', 'color'];
  const isTextControl =
    el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && !notText.includes(el.type));

  if (isTextControl) {
    if (el.readOnly || el.disabled) return { ok: false, message: 'This field is read-only.' };
    try {
      el.setRangeText(text, el.selectionStart, el.selectionEnd, 'end'); // replaces the selection, like a paste
    } catch (error) {
      // email / number fields have no text selection: append instead
      const setValue = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), 'value').set;
      setValue.call(el, el.value + text);
    }
    // A plain "input" event tells React / Vue / Angular the value changed, without claiming it was a paste.
    el.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
    return { ok: true };
  }

  if (el.isContentEditable) {
    if (document.execCommand('insertText', false, text)) return { ok: true };
    const selection = getSelection();
    if (!selection.rangeCount) return { ok: false, message: 'Click inside a text box first.' };
    const range = selection.getRangeAt(0);
    range.deleteContents();
    const node = document.createTextNode(text);
    range.insertNode(node);
    range.setStartAfter(node);
    range.collapse(true);
    selection.removeAllRanges();
    selection.addRange(range);
    el.dispatchEvent(new Event('input', { bubbles: true, composed: true }));
    return { ok: true };
  }

  return { ok: false, message: 'Click inside a text box first.' };
}

// Runs inside the page, before the clipboard is read: is the selected box a real text box the user
// can SEE? A page can keep a hidden or off-screen box selected; pasting there would hand it the
// clipboard (for example a copied password). Must stay self-contained (it is serialised into the page).
function focusedFieldIsVisible() {
  let el = document.activeElement;
  while (el && el.shadowRoot && el.shadowRoot.activeElement) el = el.shadowRoot.activeElement;
  if (!el || el === document.body || el === document.documentElement) return false;
  const notText = ['checkbox', 'radio', 'button', 'submit', 'reset', 'file', 'image', 'range', 'color', 'hidden'];
  const editable =
    el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && !notText.includes(el.type)) || el.isContentEditable;
  if (!editable) return false;
  if (el.checkVisibility && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
  const box = el.getBoundingClientRect();
  const onScreen = box.right > 0 && box.bottom > 0 && box.left < innerWidth && box.top < innerHeight;
  return box.width >= 8 && box.height >= 8 && onScreen;
}

async function forcePaste(tab, frameId) {
  if (!tab || !isWebUrl(tab.url)) return { ok: false, message: 'TabShift only works on http(s) pages.' };
  const target = { tabId: tab.id, frameIds: [frameId || 0] };
  const [check] = await chrome.scripting.executeScript({ target, func: focusedFieldIsVisible });
  if (!check || check.result !== true) return { ok: false, message: 'Click inside a text box first.' };
  const text = await readClipboardText();
  if (!text) return { ok: false, message: 'The clipboard has no text to paste.' };

  const [injection] = await chrome.scripting.executeScript({
    target,
    func: insertTextIntoFocusedField,
    args: [text],
  });
  const result = injection && injection.result;
  return result && result.ok ? { ok: true } : { ok: false, message: (result && result.message) || 'Could not paste here.' };
}

// ---------------------------------------------------------------------------
// Context menu (right-click the toolbar icon, and Force Paste on the page and in text boxes)
// ---------------------------------------------------------------------------
function buildMenus() {
  return new Promise((resolve) => {
    chrome.contextMenus.removeAll(() => {
      const add = (props) => chrome.contextMenus.create(props);
      const action = ['action'];
      add({ id: 'mouse-add', title: 'Right-click: always allow on this hostname', contexts: action });
      add({ id: 'mouse-remove', title: 'Right-click: stop allowing on this hostname', contexts: action });
      add({ id: 'window-add', title: 'Always active: keep this hostname active', contexts: action });
      add({ id: 'window-remove', title: 'Always active: stop keeping this hostname active', contexts: action });
      add({ id: 'sep-1', type: 'separator', contexts: action });
      add({ id: 'force-paste', title: 'Force Paste', contexts: ['editable', 'page'], visible: false }); // shown per site by sync()
      add({ id: 'sep-2', type: 'separator', contexts: action });
      add({ id: 'test-mouse', title: 'Test right-click', contexts: action });
      add({ id: 'test-window', title: 'Test always-active', contexts: action });
      add({ id: 'options', title: 'Options', contexts: action });
      resolve();
    });
  });
}

function notify(message) {
  try {
    chrome.notifications.create({ type: 'basic', iconUrl: 'icons/icon128.png', title: 'TabShift', message }, () => {
      void chrome.runtime.lastError; // ignore: notifications may be blocked by the OS
    });
  } catch (error) {
    /* ignore */
  }
}

async function onMenuClick(info, tab) {
  const id = info.menuItemId;
  const host = tab && isWebUrl(tab.url) ? new URL(tab.url).hostname : '';

  if (id === 'options') return chrome.runtime.openOptionsPage();
  if (id === 'test-mouse' || id === 'test-window') {
    return chrome.tabs.create({ url: TEST_URLS[id === 'test-mouse' ? 'mouse' : 'window'] });
  }
  if (!tab) return undefined;

  if (id === 'force-paste') {
    const result = await forcePaste(tab, info.frameId);
    if (!result.ok) notify(result.message);
    return undefined;
  }

  const [feature, action] = id.split('-');
  if (KEYS[feature] && (action === 'add' || action === 'remove')) {
    const result = await setSite(feature, tab, action === 'add', true); // "always" = saved
    const label = feature === 'mouse' ? 'Right-click' : 'Always active';
    notify(
      !result.ok
        ? result.message
        : action === 'add'
          ? `${label} is now on for ${host}`
          : `${label} removed for ${host}`
    );
  }
  return undefined;
}
chrome.contextMenus.onClicked.addListener((info, tab) => {
  onMenuClick(info, tab).catch((error) => notify(String(error && error.message ? error.message : error)));
});

// ---------------------------------------------------------------------------
// Messages from the popup / options page
// ---------------------------------------------------------------------------
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || !message) return false;

  (async () => {
    if (message.cmd === 'toggle') {
      const tab = await chrome.tabs.get(message.tabId);
      const settings = await getSettings();
      return setSite(message.feature, tab, Boolean(message.enabled), !settings.resetOnLeave);
    }
    return { ok: false, message: 'unknown command' };
  })().then(sendResponse, (error) => sendResponse({ ok: false, message: String(error && error.message ? error.message : error) }));

  return true; // answer asynchronously
});

// ---------------------------------------------------------------------------
// Lifecycle
// ---------------------------------------------------------------------------
// The welcome page: opened once, in a new tab, right after TabShift is installed, and only if
// the toolbar icon is not pinned yet. The flag means a second install event (or reloading the
// unpacked folder while working on TabShift) never opens it again.
async function openWelcomeOnce() {
  const { welcomeShown } = await chrome.storage.local.get({ welcomeShown: false });
  if (welcomeShown) return;
  await chrome.storage.local.set({ welcomeShown: true });
  const pinned = await chrome.action.getUserSettings().then((s) => s.isOnToolbar).catch(() => false);
  if (pinned) return;
  await chrome.tabs.create({ url: chrome.runtime.getURL('welcome/welcome.html') });
}

chrome.runtime.onInstalled.addListener(async (details) => {
  await buildMenus();
  await rememberAllTabs();
  await sync();
  await refreshAll();
  if (details && details.reason === 'install') await openWelcomeOnce();
});
chrome.runtime.onStartup.addListener(async () => {
  await rememberAllTabs();
  await sync();
  await refreshAll();
});
