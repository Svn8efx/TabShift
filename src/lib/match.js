/**
 * match.js - hostname rules shared by the service worker, popup, options page
 * and the content scripts (one source of truth).
 *
 * Rule syntax (same as the "Allow Right-Click" extension):
 *   example.com           example.com AND all its subdomains
 *   www.example.com       www.example.com and its subdomains
 *   *.example.com         subdomains only (NOT example.com itself)
 *   http://example.com    only the http scheme, no subdomains
 *   *://example.com       http and https, no subdomains
 */
(() => {
  'use strict';

  const HOST_RE = /^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$/;

  /** Parse a rule. Returns null when it is not valid. */
  function parse(input) {
    if (typeof input !== 'string') return null;
    let text = input.trim().toLowerCase();
    if (!text) return null;

    let scheme = null;
    const withScheme = text.match(/^(\*|https?):\/\/(.+)$/);
    if (withScheme) {
      scheme = withScheme[1];
      text = withScheme[2];
    }
    text = text.replace(/[/?#].*$/, ''); // ignore a trailing path

    let subOnly = false;
    if (text.startsWith('*.')) {
      subOnly = true;
      text = text.slice(2);
    }
    if (!HOST_RE.test(text)) return null;

    return { scheme, host: text, subOnly, includeSub: !subOnly && scheme === null };
  }

  /** Canonical text of a rule (used to remove duplicates). */
  function format(rule) {
    const p = typeof rule === 'string' ? parse(rule) : rule;
    if (!p) return '';
    return `${p.scheme ? p.scheme + '://' : ''}${p.subOnly ? '*.' : ''}${p.host}`;
  }

  /** Does this rule apply to this URL? Only http(s) pages are ever matched. */
  function matchesUrl(rule, url) {
    const p = typeof rule === 'string' ? parse(rule) : rule;
    if (!p) return false;
    let u;
    try {
      u = new URL(url);
    } catch (_) {
      return false;
    }
    if (u.protocol !== 'http:' && u.protocol !== 'https:') return false;
    if (p.scheme && p.scheme !== '*' && p.scheme + ':' !== u.protocol) return false;

    const host = u.hostname.toLowerCase();
    if (p.subOnly) return host.endsWith('.' + p.host);
    if (p.includeSub) return host === p.host || host.endsWith('.' + p.host);
    return host === p.host;
  }

  /** Chrome match patterns (+ excludes) for chrome.scripting.registerContentScripts. */
  function toMatchPatterns(rule) {
    const p = typeof rule === 'string' ? parse(rule) : rule;
    if (!p) return null;
    const scheme = p.scheme || '*';
    if (p.subOnly) {
      return { matches: [`${scheme}://*.${p.host}/*`], excludeMatches: [`${scheme}://${p.host}/*`] };
    }
    if (p.includeSub) {
      return { matches: [`*://${p.host}/*`, `*://*.${p.host}/*`], excludeMatches: [] };
    }
    return { matches: [`${scheme}://${p.host}/*`], excludeMatches: [] };
  }

  /** True when the rule is exactly this one hostname (what the popup toggle adds/removes). */
  function targetsHostOnly(rule, host) {
    const p = typeof rule === 'string' ? parse(rule) : rule;
    return Boolean(p) && !p.subOnly && p.host === String(host).toLowerCase();
  }

  /** Split a textarea into valid / invalid lines (blank lines and # comments are skipped). */
  function parseList(text) {
    const valid = [];
    const invalid = [];
    const seen = new Set();
    for (const raw of String(text || '').split(/\r?\n/)) {
      const line = raw.trim();
      if (!line || line.startsWith('#')) continue;
      const rule = parse(line);
      if (!rule) {
        invalid.push(line);
        continue;
      }
      const key = format(rule);
      if (!seen.has(key)) {
        seen.add(key);
        valid.push(key);
      }
    }
    return { valid, invalid };
  }

  /** What is active for this URL? Shared by the toolbar icon and the popup. */
  function siteState(url, settings, onceActive) {
    const supported = /^https?:\/\//i.test(url || '');
    const pick = (list) => (supported ? (list || []).filter((rule) => matchesUrl(rule, url)) : []);
    const mouseRules = pick(settings.mouseHosts); // saved rules (kept)
    const windowRules = pick(settings.windowHosts);
    const mouseTemp = pick(settings.tempMouseHosts); // "until you leave this site" rules
    const windowTemp = pick(settings.tempWindowHosts);
    const mouseOnce = supported && Boolean(onceActive);
    return {
      supported,
      host: supported ? new URL(url).hostname.toLowerCase() : '',
      mouse: mouseRules.length > 0 || mouseTemp.length > 0 || mouseOnce,
      mouseRules,
      mouseTemp,
      mouseOnce,
      window: windowRules.length > 0 || windowTemp.length > 0,
      windowRules,
      windowTemp,
    };
  }

  globalThis.UnlockMatch = {
    parse,
    format,
    matchesUrl,
    toMatchPatterns,
    targetsHostOnly,
    parseList,
    siteState,
  };
})();
