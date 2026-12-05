const M = globalThis.UnlockMatch;
const DEFAULTS = { mouseHosts: [], windowHosts: [], policies: {}, log: false, reloadOnChange: true, resetOnLeave: true };
const POLICY_EVENTS = ['blur', 'focus', 'mouseleave', 'visibility'];

const $ = (id) => document.getElementById(id);
const els = {
  mouseHosts: $('mouseHosts'),
  windowHosts: $('windowHosts'),
  policies: $('policies'),
  log: $('log'),
  reloadOnChange: $('reloadOnChange'),
  resetOnLeave: $('resetOnLeave'),
  save: $('save'),
  reset: $('reset'),
  message: $('message'),
};

function say(text, kind) {
  els.message.textContent = text;
  els.message.className = kind || '';
}

async function load() {
  const settings = await chrome.storage.local.get(DEFAULTS);
  els.mouseHosts.value = settings.mouseHosts.join('\n');
  els.windowHosts.value = settings.windowHosts.join('\n');
  els.policies.value = Object.keys(settings.policies).length ? JSON.stringify(settings.policies, null, 2) : '';
  els.log.checked = Boolean(settings.log);
  els.reloadOnChange.checked = Boolean(settings.reloadOnChange);
  els.resetOnLeave.checked = Boolean(settings.resetOnLeave);
  for (const el of [els.mouseHosts, els.windowHosts, els.policies]) el.classList.remove('invalid');
}

/** Returns { policies } or { error }. */
function readPolicies(text) {
  const trimmed = text.trim();
  if (!trimmed) return { policies: {} };

  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    return { error: `Policies: not valid JSON (${error.message}).` };
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
    return { error: 'Policies: must be an object like {"example.com": ["blur"]}.' };
  }

  const policies = {};
  for (const [key, value] of Object.entries(parsed)) {
    const rule = M.parse(key);
    if (!rule) return { error: `Policies: "${key}" is not a valid site rule.` };
    if (!Array.isArray(value) || !value.every((name) => POLICY_EVENTS.includes(name))) {
      return { error: `Policies: the value for "${key}" must be a list using only ${POLICY_EVENTS.join(', ')}.` };
    }
    policies[M.format(rule)] = [...new Set(value)];
  }
  return { policies };
}

async function save() {
  const mouse = M.parseList(els.mouseHosts.value);
  const win = M.parseList(els.windowHosts.value);
  const policy = readPolicies(els.policies.value);

  els.mouseHosts.classList.toggle('invalid', mouse.invalid.length > 0);
  els.windowHosts.classList.toggle('invalid', win.invalid.length > 0);
  els.policies.classList.toggle('invalid', Boolean(policy.error));

  const problems = [];
  if (mouse.invalid.length) problems.push(`Right-click list, invalid: ${mouse.invalid.join(', ')}`);
  if (win.invalid.length) problems.push(`Always-active list, invalid: ${win.invalid.join(', ')}`);
  if (policy.error) problems.push(policy.error);
  if (problems.length) return say(problems.join('\n'), 'error');

  await chrome.storage.local.set({
    mouseHosts: mouse.valid,
    windowHosts: win.valid,
    policies: policy.policies,
    log: els.log.checked,
    reloadOnChange: els.reloadOnChange.checked,
    resetOnLeave: els.resetOnLeave.checked,
  });
  await load(); // show the cleaned-up version (lower-cased, duplicates removed)
  say('Saved. Reload tabs that are already open.', 'ok');
}

els.save.addEventListener('click', save);

// Factory reset needs a double-click so it cannot happen by accident
let armTimer = null;
els.reset.addEventListener('click', () => {
  els.reset.classList.add('armed');
  els.reset.textContent = 'Double-click to confirm';
  clearTimeout(armTimer);
  armTimer = setTimeout(() => {
    els.reset.classList.remove('armed');
    els.reset.textContent = 'Factory reset';
  }, 2500);
});
els.reset.addEventListener('dblclick', async () => {
  clearTimeout(armTimer);
  els.reset.classList.remove('armed');
  els.reset.textContent = 'Factory reset';
  await chrome.storage.local.clear();
  await chrome.storage.local.set(DEFAULTS);
  await load();
  say('Everything was reset to the defaults.', 'ok');
});

load();
