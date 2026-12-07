const M = globalThis.UnlockMatch;
const DEFAULTS = { mouseHosts: [], windowHosts: [], policies: {}, log: false, reloadOnChange: true, resetOnLeave: true };

const $ = (id) => document.getElementById(id);
const els = {
  host: $('host'),
  dot: $('dot'),
  statusText: $('statusText'),
  mouse: $('mouse'),
  window: $('window'),
  mouseRow: $('mouseRow'),
  windowRow: $('windowRow'),
  mouseNote: $('mouseNote'),
  windowNote: $('windowNote'),
  once: $('once'),
  hint: $('hint'),
};

// popup.html?tabId=123 lets tests (and curious people) point the popup at another tab
const params = new URLSearchParams(location.search);

async function currentTab() {
  if (params.has('tabId')) return chrome.tabs.get(Number(params.get('tabId')));
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

const exactRule = (rules, host) => rules.some((rule) => M.targetsHostOnly(rule, host));

// The last thing that went wrong, shown under the buttons until the next action. It is kept here
// (not written straight into the page) because render() redraws everything after each action.
let problem = '';
const showProblem = (message) => {
  problem = `Couldn't change this page: ${message || 'something went wrong'}. Reload the page and try again.`;
};

// Text under the buttons: a problem (shown as an error box), or the reload reminder
function setHint(text, kind) {
  els.hint.textContent = text;
  els.hint.classList.toggle('error', kind === 'error');
}

const ONCE_LABEL = 'Unblock this page now (no reload)';
const ONCE_DONE = 'Unblocked on this page \u2713';

// Saved settings (storage.local) + the "until you leave this site" rules and tab flags (storage.session)
const loadSettings = async () => ({
  ...(await chrome.storage.local.get(DEFAULTS)),
  ...(await chrome.storage.session.get({ tempMouseHosts: [], tempWindowHosts: [], onceTabs: {} })),
});

async function render() {
  const tab = await currentTab().catch(() => null); // e.g. the tab was closed while the popup is open
  const settings = await loadSettings();
  const state = M.siteState(tab && tab.url, settings, tab && settings.onceTabs[tab.id]);

  els.host.textContent = state.supported ? state.host : (tab && tab.url) || 'No page';

  // Not an http(s) page: nothing can run here
  if (!state.supported) {
    els.dot.className = 'dot red';
    els.statusText.textContent = 'TabShift does not work on this kind of page';
    for (const key of ['mouse', 'window']) {
      els[key].checked = false;
      els[key].disabled = true;
      els[key + 'Row'].classList.add('disabled');
      els[key + 'Note'].textContent = '';
    }
    els.once.disabled = true;
    els.once.textContent = ONCE_LABEL;
    els.once.classList.remove('done');
    if (problem) setHint(problem, 'error');
    else {
      setHint(
        "Browsers don't let extensions work on their own pages (like chrome://, edge:// or brave://), " +
          'the extension store or the PDF viewer. Open a normal website to use TabShift.'
      );
    }
    return;
  }

  const count = Number(state.mouse) + Number(state.window);
  els.dot.className = 'dot ' + (count === 0 ? 'red' : count === 1 ? 'yellow' : 'green');
  els.statusText.textContent =
    count === 0
      ? 'Both controls are OFF for this site'
      : count === 2
        ? 'Both controls are ON for this site'
        : `${state.mouse ? 'Mouse' : 'Window'} Controls ON, ${state.mouse ? 'Window' : 'Mouse'} Controls OFF`;

  const describeRules = (rules, temp, once) => {
    if (rules.length) {
      if (exactRule(rules, state.host)) return { text: 'Always on for this site.', locked: false };
      return { text: `On because of the rule "${rules[0]}". Edit it in Options.`, locked: true };
    }
    if (temp.length) return { text: 'On until you leave this site.', locked: false };
    if (once) return { text: 'On for this page only. Reload to turn it off.', locked: false };
    return { text: '', locked: false };
  };

  const mouse = describeRules(state.mouseRules, state.mouseTemp, state.mouseOnce);
  const win = describeRules(state.windowRules, state.windowTemp, false);

  els.mouse.checked = state.mouse;
  els.window.checked = state.window;
  els.mouse.disabled = mouse.locked;
  els.window.disabled = win.locked;
  els.mouseRow.classList.toggle('disabled', mouse.locked);
  els.windowRow.classList.toggle('disabled', win.locked);
  els.mouseNote.textContent = mouse.text;
  els.windowNote.textContent = win.text;
  els.once.disabled = state.mouseOnce;
  // after "Unblock this page now": say it worked, instead of only dimming the button
  els.once.textContent = state.mouseOnce ? ONCE_DONE : ONCE_LABEL;
  els.once.classList.toggle('done', state.mouseOnce);
  if (problem) setHint(problem, 'error');
  else setHint(settings.reloadOnChange ? '' : 'Reload the tab for changes to take effect.');
}

async function busy(message, work) {
  for (const el of [els.mouse, els.window, els.once]) el.disabled = true;
  els.statusText.textContent = message;
  problem = '';
  try {
    return await work();
  } catch (error) {
    showProblem(error && error.message);
  } finally {
    await render();
  }
}

async function toggle(feature) {
  const enabled = els[feature].checked;
  const label = feature === 'mouse' ? 'Mouse Controls' : 'Window Controls';

  await busy(`${enabled ? 'Turning on' : 'Turning off'} ${label} and reloading...`, async () => {
    const tab = await currentTab();
    const settings = await loadSettings();
    const state = M.siteState(tab.url, settings, settings.onceTabs[tab.id]);
    // Switching off something that was only injected "for this page" just needs a reload
    if (!enabled && feature === 'mouse' && state.mouseOnce && !state.mouseRules.length) {
      await chrome.runtime.sendMessage({ cmd: 'reload-tab', tabId: tab.id });
      return;
    }
    const reply = await chrome.runtime.sendMessage({ cmd: 'toggle', feature, tabId: tab.id, enabled });
    if (reply && !reply.ok) showProblem(reply.message);
  });
}

els.mouse.addEventListener('change', () => toggle('mouse'));
els.window.addEventListener('change', () => toggle('window'));

els.once.addEventListener('click', async () => {
  await busy('Unblocking this page...', async () => {
    const tab = await currentTab();
    const reply = await chrome.runtime.sendMessage({ cmd: 'unblock-once', tabId: tab.id });
    if (reply && !reply.ok) showProblem(reply.message);
  });
});

$('options').addEventListener('click', (event) => {
  event.preventDefault();
  chrome.runtime.openOptionsPage();
});

// Themes: click the logo to go to the next one. background.js picks one at random at browser start-up.
const THEMES = ['gold', 'pink', 'neon'];
let theme = 'gold';

async function loadTheme() {
  ({ theme } = await chrome.storage.local.get({ theme: 'gold' }));
  if (!THEMES.includes(theme)) theme = 'gold';
  document.documentElement.dataset.theme = theme;
}

$('theme').addEventListener('click', () => {
  theme = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  document.documentElement.dataset.theme = theme;
  chrome.storage.local.set({ theme });
});

// Keep the popup honest if settings change while it is open
chrome.storage.onChanged.addListener((changes) => (changes.theme ? loadTheme() : render()));
loadTheme();
render();
