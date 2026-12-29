"""End-to-end test: loads TabShift in real Chromium and checks every feature.

Setup:  pip install playwright && playwright install chromium
Run:    python test/e2e_chromium.py
"""
import asyncio, functools, http.server, os, sys, tempfile, threading
from playwright.async_api import async_playwright

EXT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PORT = 8765
BASE = f'http://localhost:{PORT}/restrictions.html'
SUB = f'http://foo.localhost:{PORT}/restrictions.html'


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


httpd = http.server.ThreadingHTTPServer(('127.0.0.1', PORT), functools.partial(Quiet, directory=f'{EXT}/test'))
threading.Thread(target=httpd.serve_forever, daemon=True).start()

failures = []
# Run everything:  python test/e2e_chromium.py
# Run some parts:  python test/e2e_chromium.py 0,1      (section numbers as printed: [0] ... [13])
WANT = set(sys.argv[1].split(',')) if len(sys.argv) > 1 else None


def want(number):
    return WANT is None or str(number) in WANT
USER_DIR = tempfile.mkdtemp()          # same profile is reused to test a browser restart
console_errors, page_errors, sw_errors = [], [], []

# Installed inside the service worker: records errors and the icon path used for each tab.
HOOKS_JS = """() => {
  if (globalThis.__tsHooks) return;
  globalThis.__tsHooks = true; globalThis.__errors = []; globalThis.__lastIcon = {};
  addEventListener('error', (e) => __errors.push('error: ' + e.message));
  addEventListener('unhandledrejection', (e) => __errors.push('unhandledrejection: ' + ((e.reason && e.reason.message) || e.reason)));
  const consoleError = console.error.bind(console);
  console.error = (...a) => { __errors.push('console.error: ' + a.join(' ')); consoleError(...a); };
  const setIcon = chrome.action.setIcon.bind(chrome.action);
  chrome.action.setIcon = (d) => { __lastIcon[d.tabId] = d.path && d.path[16]; return setIcon(d); };
}"""


async def launch(p):
    return await p.chromium.launch_persistent_context(
        USER_DIR, channel='chromium', headless=True,
        args=[f'--disable-extensions-except={EXT}', f'--load-extension={EXT}'],
        permissions=['clipboard-read', 'clipboard-write'],
    )


def watch(ctx):
    def on_console(msg):
        where = (msg.location or {}).get('url', '')
        if msg.type == 'error' and 'favicon' not in where + msg.text:
            console_errors.append(f'{msg.text} ({where})')
    ctx.on('console', on_console)
    ctx.on('weberror', lambda e: page_errors.append(str(e.error)))


def skip(name, reason):
    print(f'  SKIP  {name}  ({reason})')


def check(name, ok, detail=''):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  ' + str(detail)) if detail and not ok else ''}")
    if not ok:
        failures.append(name)


METHODS = {
    1: 'inline event blocking', 2: 'input event blocking', 3: 'paste event', 4: 'image event blocking',
    5: 'image window.alert', 6: 'image pointer-events', 7: 'image overlap + event', 8: 'image overlap + pointer-events',
    9: 'selectstart', 10: 'removeAllRanges', 11: 'Ctrl+C blocking', 12: 'select via event blocking',
    13: 'copy menu via overlay', 14: 'paste >2 chars (input event)', 15: 'canvas overlap + pointer-events',
    16: 'background image element',
}

PROBE = """() => { window.__ev = [];
  ['blur', 'focus'].forEach(t => window.addEventListener(t, () => __ev.push(t)));
  document.addEventListener('visibilitychange', () => __ev.push('visibilitychange'));
  document.documentElement.addEventListener('mouseleave', () => __ev.push('mouseleave'));
  window.dispatchEvent(new Event('blur')); window.dispatchEvent(new Event('focus'));
  document.dispatchEvent(new Event('visibilitychange', { bubbles: true }));
  document.documentElement.dispatchEvent(new Event('mouseleave'));
  return __ev; }"""


async def main():
    async with async_playwright() as p:
        ctx = await launch(p)
        watch(ctx)
        sw = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event('serviceworker', timeout=15000)
        ext_id = sw.url.split('/')[2]
        await sw.evaluate(HOOKS_JS)
        print('extension loaded:', ext_id)

        # ---------------------------------------------------------------- helpers
        async def apply(**settings):
            """Save settings and wait until the content scripts are (re)registered."""
            full = {'mouseHosts': [], 'windowHosts': [], 'policies': {}, 'log': False, 'reloadOnChange': True, 'resetOnLeave': True}
            full.update(settings)
            await sw.evaluate(HOOKS_JS)
            await sw.evaluate('chrome.storage.session.set({ tempMouseHosts: [], tempWindowHosts: [] })')
            await sw.evaluate('(s) => chrome.storage.local.set(s)', full)
            want = 2 * (len(full['mouseHosts']) + len(full['windowHosts']))
            stable = 0
            for _ in range(60):
                ids = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.filter(x => x.id.startsWith("ut-")).length)')
                stable = stable + 1 if ids == want else 0
                if stable >= 2:
                    break
                await asyncio.sleep(0.1)
            await asyncio.sleep(0.15)

        async def fresh(url=BASE):
            page = await ctx.new_page()
            page.on('dialog', lambda d: asyncio.ensure_future(d.accept()))
            await page.goto(url)
            await asyncio.sleep(0.3)
            return page

        async def tab_id(url):
            return await sw.evaluate('(u) => chrome.tabs.query({}).then(ts => (ts.filter(t => t.url === u).pop() || {}).id)', url)

        async def lists():
            return await sw.evaluate('''async () => ({
                ...(await chrome.storage.local.get({ mouseHosts: [], windowHosts: [] })),
                ...(await chrome.storage.session.get({ tempMouseHosts: [], tempWindowHosts: [] })) })''')

        async def center(page, sel):
            await page.locator(sel).scroll_into_view_if_needed()
            b = await page.locator(sel).bounding_box()
            return b['x'] + b['width'] / 2, b['y'] + b['height'] / 2

        async def right_click_unlocked(page, sel, key):
            await page.click(sel, button='right')
            return await page.evaluate(f'window.__results["{key}"] === undefined')

        async def hit_after_right_press(page, sel, expect_id, restored_id):
            cdp = await ctx.new_cdp_session(page)
            x, y = await center(page, sel)
            await cdp.send('Input.dispatchMouseEvent', {'type': 'mouseMoved', 'x': x, 'y': y})
            await cdp.send('Input.dispatchMouseEvent', {'type': 'mousePressed', 'x': x, 'y': y, 'button': 'right', 'buttons': 2, 'clickCount': 1})
            hit = await page.evaluate('([x, y]) => (document.elementFromPoint(x, y) || {}).id', [x, y])
            await cdp.send('Input.dispatchMouseEvent', {'type': 'mouseReleased', 'x': x, 'y': y, 'button': 'right', 'clickCount': 1})
            await asyncio.sleep(0.9)
            after = await page.evaluate('([x, y]) => (document.elementFromPoint(x, y) || {}).id', [x, y])
            return hit == expect_id and after == restored_id

        async def drag_select(page, sel):
            await page.locator(sel).scroll_into_view_if_needed()
            b = await page.locator(sel).bounding_box()
            y = b['y'] + 25
            await page.mouse.move(b['x'] + 16, y)
            await page.mouse.down()
            await page.mouse.move(b['x'] + b['width'] - 40, y, steps=8)
            await page.mouse.up()
            await asyncio.sleep(0.15)
            return await page.evaluate('getSelection().toString().length > 0')

        async def paste_into(page, sel, text):
            await page.evaluate('t => navigator.clipboard.writeText(t)', text)
            await page.click(sel)
            await page.evaluate(f'document.querySelector("{sel}").value = ""')
            await page.keyboard.press('Control+V')
            await asyncio.sleep(0.15)
            return await page.evaluate(f'document.querySelector("{sel}").value')

        async def run_methods(url=BASE, live=False):
            """Returns {n: True} when method n WORKS (i.e. is not blocked).
            live=True: the page is loaded first, then Mouse Controls are switched on like the popup does
            (no reload: the scripts are added to the open page)."""
            R = {}

            async def page_for():
                if not live:
                    return await fresh(url)
                await apply()
                pg = await fresh(url)
                await pg.evaluate('window.__marker = 1')
                reply = await sw.evaluate('(id) => chrome.tabs.get(id).then((t) => setSite("mouse", t, true, false))', await tab_id(url))
                assert reply.get('ok') and reply.get('live'), reply
                await asyncio.sleep(0.3)
                assert await pg.evaluate('window.__marker') == 1, 'the page was reloaded'
                return pg

            pg = await page_for(); R[1] = await right_click_unlocked(pg, '#m1', 'm1'); await pg.close()
            pg = await page_for(); R[2] = await right_click_unlocked(pg, '#m2', 'm2'); await pg.close()
            pg = await page_for(); R[3] = (await paste_into(pg, '#m3', 'hello world')) == 'hello world'; await pg.close()
            pg = await page_for(); R[4] = await right_click_unlocked(pg, '#m4', 'm4'); await pg.close()
            pg = await page_for(); R[5] = await right_click_unlocked(pg, '#m5', 'm5'); await pg.close()
            pg = await page_for(); R[6] = await hit_after_right_press(pg, '#m6box', 'm6', 'm6box'); await pg.close()
            pg = await page_for(); R[7] = await hit_after_right_press(pg, '.card:nth-of-type(7) .box', 'm7', 'm7o'); await pg.close()
            pg = await page_for(); R[8] = await hit_after_right_press(pg, '.card:nth-of-type(8) .box', 'm8', 'm8o'); await pg.close()
            pg = await page_for(); R[9] = await drag_select(pg, '#m9'); await pg.close()
            pg = await page_for(); R[10] = await drag_select(pg, '#m10'); await pg.close()
            pg = await page_for()
            await pg.evaluate('navigator.clipboard.writeText("SENTINEL")')
            await pg.evaluate('getSelection().selectAllChildren(document.getElementById("m11"))')
            await pg.keyboard.press('Control+C'); await asyncio.sleep(0.2)
            R[11] = (await pg.evaluate('navigator.clipboard.readText()')) == 'Sample text for method eleven'; await pg.close()
            pg = await page_for(); R[12] = await drag_select(pg, '#m12'); await pg.close()
            pg = await page_for()
            await pg.click('#m13btn')
            R[13] = await hit_after_right_press(pg, '#m13', 'm13', 'm13o') and await pg.evaluate('getSelection().toString().length > 0'); await pg.close()
            pg = await page_for()
            await pg.evaluate('window.__n = 0; document.addEventListener("input", () => window.__n++)')
            v = await paste_into(pg, '#m14', 'abcdefgh')
            R[14] = v == 'abcdefgh' and await pg.evaluate('window.__n') >= 1; await pg.close()
            pg = await page_for(); R[15] = await hit_after_right_press(pg, '.card:nth-of-type(15) .box', 'm15', 'm15o'); await pg.close()
            pg = await page_for(); R[16] = await right_click_unlocked(pg, '#m16', 'm16'); await pg.close()
            return R

        def report(title, results, expect_working):
            bad = [f'{n} {METHODS[n]}' for n in METHODS if bool(results[n]) != expect_working]
            check(title, not bad, 'wrong: ' + '; '.join(bad))

        if want(0):
            # ---------------------------------------------------------------- 0. branding
            print('\n[0] Branding')
            mf = await sw.evaluate('chrome.runtime.getManifest()')
            check('manifest name is "TabShift"', mf['name'] == 'TabShift', mf['name'])
            check('manifest description is the new one',
                  mf['description'] == 'Customize browser interactions with independent Mouse and Window controls.', mf['description'])
            check('manifest toolbar title is "TabShift"', mf['action']['default_title'] == 'TabShift')
            await apply()
            pg = await fresh()
            check('test page is branded TabShift', 'TabShift' in await pg.title() and 'UnlockTab' not in await pg.content())
            tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}')
            await asyncio.sleep(0.5)
            info = await popup.evaluate("""() => {
                const img = document.querySelector('img.logo');
                const body = getComputedStyle(document.body);
                return { title: document.title, h1: document.querySelector('h1').textContent,
                         tagline: document.querySelector('.tagline').textContent,
                         logoLoaded: img.complete && img.naturalWidth > 0, bg: body.backgroundColor, color: body.color,
                         labels: [...document.querySelectorAll('.row strong')].map((e) => e.textContent),
                         text: document.body.innerText + document.title }; }""")
            check('popup title and header say TabShift', info['title'] == 'TabShift' and info['h1'] == 'TabShift', info)
            check('popup shows the tagline "Your browser. Your controls."', info['tagline'] == 'Your browser. Your controls.', info['tagline'])
            check('popup logo image loads', info['logoLoaded'])
            check('popup background is white and text is #111111 (default mono theme)', info['bg'] == 'rgb(255, 255, 255)' and info['color'] == 'rgb(17, 17, 17)', (info['bg'], info['color']))
            check('popup switches are "Mouse Controls" and "Window Controls"', info['labels'] == ['Mouse Controls', 'Window Controls'], info['labels'])
            check('no "UnlockTab" anywhere in the popup text', 'unlocktab' not in info['text'].lower())
            font = await popup.evaluate("""async () => { await document.fonts.ready;
                const host = getComputedStyle(document.getElementById('host'));
                return { family: host.fontFamily, style: host.fontStyle,
                         loaded: [...document.fonts].some((f) => f.family.replace(/["']/g, '') === 'Lora' && f.status === 'loaded') }; }""")
            check('the site name uses the bundled Lora italic font, and it loads', 'Lora' in font['family'] and font['style'] == 'italic' and font['loaded'], font)
            await popup.close(); await pg.close()
            opt = await ctx.new_page()
            await opt.goto(f'chrome-extension://{ext_id}/options/options.html')
            check('options page is branded TabShift (no old name)', await opt.title() == 'TabShift options' and 'unlocktab' not in (await opt.inner_text('body')).lower())
            await opt.close()

            # the welcome page, shown once after install
            wel = await ctx.new_page()
            await wel.goto(f'chrome-extension://{ext_id}/welcome/welcome.html')
            w = await wel.evaluate("""() => ({ title: document.title, h1: document.querySelector('h1').textContent,
                         images: [...document.images].every((i) => i.complete && i.naturalWidth > 0),
                         text: document.body.innerText }); """)
            check('welcome page is branded TabShift (no old name)',
                  w['title'] == 'Welcome to TabShift' and w['h1'] == 'TabShift is installed' and 'unlocktab' not in w['text'].lower(), w['title'])
            check('welcome page explains how to pin TabShift',
                  'pin' in w['text'].lower() and 'puzzle piece' in w['text'].lower(), w['text'][:80])
            check('welcome page images load', w['images'])
            await wel.close()

            # ...and it is opened once, only after a real install, and only when TabShift is not pinned.
            # Loading the unpacked folder at the start of this run is a real install, so the tab is already there.
            from_install = [pg for pg in ctx.pages if pg.url.endswith('welcome/welcome.html')]
            check('installing TabShift opens the welcome page in a tab', len(from_install) == 1,
                  [pg.url for pg in ctx.pages])
            for pg in from_install:
                await pg.close()
            await sw.evaluate("chrome.storage.local.remove('welcomeShown')")
            await sw.evaluate('openWelcomeOnce()')
            await asyncio.sleep(0.6)
            opened = [pg for pg in ctx.pages if pg.url.endswith('welcome/welcome.html')]
            flag = await sw.evaluate("chrome.storage.local.get('welcomeShown')")
            check('not pinned and not shown before -> the welcome page opens in a new tab, and is marked as shown',
                  len(opened) == 1 and flag.get('welcomeShown') is True, (len(opened), flag))
            for pg in opened:
                await pg.close()
            await sw.evaluate('openWelcomeOnce()')
            await asyncio.sleep(0.6)
            check('it never opens a second time (reloading the unpacked folder does not reopen it)',
                  not [pg for pg in ctx.pages if pg.url.endswith('welcome/welcome.html')])
            await sw.evaluate("chrome.storage.local.remove('welcomeShown')")
            await sw.evaluate("(() => { globalThis.__realGetUserSettings = chrome.action.getUserSettings;"
                              " chrome.action.getUserSettings = async () => ({ isOnToolbar: true }); return true; })")
            await sw.evaluate('openWelcomeOnce()')
            await asyncio.sleep(0.6)
            check('TabShift already pinned -> the welcome page is not opened at all',
                  not [pg for pg in ctx.pages if pg.url.endswith('welcome/welcome.html')])
            await sw.evaluate("(() => { chrome.action.getUserSettings = globalThis.__realGetUserSettings; return true; })")
            await sw.evaluate("chrome.storage.local.remove('welcomeShown')")

        if want(1):
            # ---------------------------------------------------------------- 1. nothing is injected by default
            print('\n[1] Mouse: the 16 restriction methods')
            await apply()
            report('site NOT enabled -> every restriction still blocks (nothing runs by default)', await run_methods(), False)
            regs = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.length)')
            check('no content scripts registered while the list is empty', regs == 0, regs)

            await apply(mouseHosts=['localhost'])
            report('site enabled by rule "localhost" -> all 16 work', await run_methods(), True)

            report('Mouse Controls switched on while the page is open (no reload) -> all 16 work', await run_methods(live=True), True)
            await apply()

        if want(2):
            # ---------------------------------------------------------------- 2. wildcard / scheme rules
            print('\n[2] Hostname rules (from the Allow Right-Click FAQ)')

            async def m1_unlocked(url):
                pg = await fresh(url)
                ok = await right_click_unlocked(pg, '#m1', 'm1')
                await pg.close()
                return ok

            await apply(mouseHosts=['*.localhost'])
            check('"*.localhost" unblocks foo.localhost', await m1_unlocked(SUB))
            check('"*.localhost" does NOT unblock localhost itself', not await m1_unlocked(BASE))
            await apply(mouseHosts=['localhost'])
            check('"localhost" also covers its subdomains (foo.localhost)', await m1_unlocked(SUB))
            await apply(mouseHosts=['http://localhost'])
            check('"http://localhost" unblocks http://localhost', await m1_unlocked(BASE))
            check('"http://localhost" does NOT unblock subdomains', not await m1_unlocked(SUB))
            await apply(mouseHosts=['https://localhost'])
            check('"https://localhost" does not match an http page', not await m1_unlocked(BASE))
            await apply(mouseHosts=['*://localhost'])
            check('"*://localhost" matches http', await m1_unlocked(BASE))

        if want(3):
            # ---------------------------------------------------------------- 3. Always Active
            print('\n[3] Window: Always Active')
            await apply()
            pg = await fresh()
            before = await pg.evaluate(PROBE)
            check('site NOT enabled -> page sees blur, focus, visibilitychange and mouseleave',
                  sorted(before) == ['blur', 'focus', 'mouseleave', 'visibilitychange'], before)
            await pg.close()

            await apply(windowHosts=['localhost'])
            pg = await fresh()
            seen = await pg.evaluate(PROBE)
            check('enabled -> blur, focus, visibilitychange, mouseleave are all blocked', seen == [], seen)
            props = await pg.evaluate('[document.hidden, document.webkitHidden, document.visibilityState, document.webkitVisibilityState, document.hasFocus()]')
            check('enabled -> hidden=false, visibilityState=visible, hasFocus()=true', props == [False, False, 'visible', 'visible', True], props)
            raf = await pg.evaluate("""() => new Promise(res => {
                let n = 0; const a = requestAnimationFrame(() => { n += 1; }); const b = requestAnimationFrame(() => { n += 10; });
                cancelAnimationFrame(b); setTimeout(() => res([n, typeof a]), 300); })""")
            check('requestAnimationFrame: runs once, cancel works, returns a number', raf == [1, 'number'], raf)
            await pg.close()

            await apply(windowHosts=['localhost'], policies={'localhost': ['blur', 'visibility']})
            pg = await fresh()
            seen = await pg.evaluate(PROBE)
            check('policy {"localhost": ["blur","visibility"]} lets blur + visibilitychange through, still blocks focus + mouseleave',
                  sorted(seen) == ['blur', 'visibilitychange'], seen)
            await pg.close()

            await apply(windowHosts=['localhost'], log=True)
            pg = await ctx.new_page()
            logs = []
            pg.on('console', lambda m: logs.append(m.text))
            await pg.goto(BASE); await asyncio.sleep(0.3)
            await pg.evaluate('document.hidden; window.dispatchEvent(new Event("blur"))'); await asyncio.sleep(0.2)
            check('logging option prints what the page asked for in the console', any('[TabShift]' in t for t in logs), logs[:3])
            await pg.close()

            await apply(windowHosts=['localhost'])
            pg = await fresh()
            check('policy/log changes did not leak (blocked again after reset)', await pg.evaluate(PROBE) == [])
            await pg.close()

        if want(4):
            # ---------------------------------------------------------------- 4. the four combinations
            print('\n[4] Mouse / Window combinations: toolbar icon, popup and real behaviour must agree')
            COMBOS = [(False, False, 'red', ''), (True, False, 'yellow', 'M'), (False, True, 'yellow', 'W'), (True, True, 'green', 'MW')]
            BADGE = {'red': [239, 68, 68], 'yellow': [245, 158, 11], 'green': [34, 197, 94]}
            for mouse_on, window_on, color, badge_text in COMBOS:
                name = f"Mouse {'ON ' if mouse_on else 'OFF'} + Window {'ON ' if window_on else 'OFF'}"
                await apply(mouseHosts=['localhost'] if mouse_on else [], windowHosts=['localhost'] if window_on else [])
                pg = await fresh()
                tid = await tab_id(BASE)
                await asyncio.sleep(0.4)
                icon = await sw.evaluate('(id) => (globalThis.__lastIcon || {})[id] || null', tid)
                badge = await sw.evaluate('(id) => chrome.action.getBadgeText({ tabId: id })', tid)
                bcolor = (await sw.evaluate('(id) => chrome.action.getBadgeBackgroundColor({ tabId: id })', tid))[:3]
                title = await sw.evaluate('(id) => chrome.action.getTitle({ tabId: id })', tid)
                popup = await ctx.new_page()
                await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}')
                await asyncio.sleep(0.5)
                dot = await popup.get_attribute('#dot', 'class')
                status = await popup.inner_text('#statusText')
                await popup.close()
                check(f'{name}: toolbar icon file is status-{color}-16.png', icon == f'icons/status-{color}-16.png', icon)
                check(f'{name}: badge "{badge_text}" in the {color} colour', badge == badge_text and bcolor == BADGE[color], (badge, bcolor))
                check(f'{name}: popup status dot is {color} (matches the toolbar icon)', dot == f'dot {color}', (dot, status))
                check(f'{name}: tooltip starts with "TabShift" and lists both states',
                      title.startswith('TabShift - localhost') and f"Mouse: {'ON' if mouse_on else 'OFF'}" in title and f"Window: {'ON' if window_on else 'OFF'}" in title, title)
                works = await right_click_unlocked(pg, '#m1', 'm1')
                blocked_events = await pg.evaluate(PROBE) == []
                check(f'{name}: the page really behaves that way (Mouse works={mouse_on}, Window active={window_on})',
                      works == mouse_on and blocked_events == window_on, (works, blocked_events))
                await pg.close()
            print('        last tooltip:', title.replace('\n', ' | '))

            await apply()
            other = BASE.replace('localhost', '127.0.0.1')
            await apply(mouseHosts=['localhost'], windowHosts=['localhost'])
            pg = await fresh(other); tid = await tab_id(other); await asyncio.sleep(0.4)
            icon = await sw.evaluate('(id) => (globalThis.__lastIcon || {})[id] || null', tid)
            check('a different site stays red (the setting is per site, not global)', icon == 'icons/status-red-16.png', icon)
            await pg.close()

        if want(5):
            # ---------------------------------------------------------------- 5. popup: enable per site + reload
            print('\n[5] Popup: enable a site (Mouse: at once; Window: page reloads)')
            await apply()
            pg = await fresh()
            tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}')
            await asyncio.sleep(0.4)
            check('popup shows the site and "Everything is OFF"',
                  (await popup.inner_text('#host')) == 'localhost' and 'OFF' in await popup.inner_text('#statusText'))

            async def reloaded(page):
                for _ in range(60):
                    try:
                        if await page.evaluate('window.__marker') is None:
                            return True
                    except Exception:          # "execution context destroyed" = the page is navigating right now
                        await page.wait_for_load_state('load')
                        return True
                    await asyncio.sleep(0.1)
                return False

            await pg.evaluate('window.__marker = 1')
            await popup.locator('label.row').nth(0).click(); await asyncio.sleep(1.0)
            check('Mouse switch on -> the page is NOT reloaded (nothing typed is lost)', await pg.evaluate('window.__marker') == 1)
            s = await lists()
            check('Mouse switch turned "localhost" on until you leave the site (not added to the saved list)',
                  s['tempMouseHosts'] == ['localhost'] and s['mouseHosts'] == [], s)
            check('...and right-click works on the page straight away', await right_click_unlocked(pg, '#m1', 'm1'))

            await pg.evaluate('window.__marker = 1')
            await popup.locator('label.row').nth(1).click()
            check('Window switch -> tab reloads automatically', await reloaded(pg))
            await asyncio.sleep(0.4)
            check('after the reload the window is "always active"', await pg.evaluate(PROBE) == [])
            check('popup turns green with both on', 'green' in await popup.get_attribute('#dot', 'class'))

            await pg.evaluate('window.__marker = 1')
            await popup.locator('label.row').nth(0).click()
            check('Mouse switch off -> tab reloads (added scripts cannot be taken out of a page)', await reloaded(pg))
            await asyncio.sleep(0.4)
            s = await lists()
            check('Mouse switch off -> removed from the lists and blocks again',
                  s['mouseHosts'] == [] and s['tempMouseHosts'] == [] and not await right_click_unlocked(pg, '#m1', 'm1'), s)
            check('popup turns yellow with one on', 'yellow' in await popup.get_attribute('#dot', 'class'))
            await popup.close(); await pg.close()

            # rule that comes from a broader pattern cannot be switched off from the popup
            await apply(mouseHosts=['localhost'])
            pg = await fresh(SUB)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={await tab_id(SUB)}')
            await asyncio.sleep(0.4)
            note = await popup.inner_text('#mouseNote')
            check('broader rule: popup explains it and locks the switch', 'rule "localhost"' in note and await popup.locator('#mouse').is_disabled(), note)
            await popup.close(); await pg.close()

            # If the page refuses the scripts being added while it is open, the switch falls back to a reload
            await apply()
            pg = await fresh()
            tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}'); await asyncio.sleep(0.4)
            await sw.evaluate("(() => { globalThis.__exec = chrome.scripting.executeScript; chrome.scripting.executeScript = () => Promise.reject(new Error('refused')); return true; })()")
            try:
                await pg.evaluate('window.__marker = 1')
                await popup.locator('label.row').nth(0).click()
                fell_back = await reloaded(pg)
            finally:
                await sw.evaluate("(() => { chrome.scripting.executeScript = globalThis.__exec; return true; })()")
            await asyncio.sleep(0.4)
            check('page refuses the live start -> the tab reloads instead, and right-click works after it',
                  fell_back and await right_click_unlocked(pg, '#m1', 'm1'))
            await popup.close(); await pg.close()

            # A switch that fails shows a red error box, and it stays after the popup redraws itself
            await apply()
            pg = await fresh()
            tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}'); await asyncio.sleep(0.4)
            await popup.evaluate("chrome.runtime.sendMessage = async () => ({ ok: false, message: 'simulated failure' })")
            await popup.click('#mouseRow'); await asyncio.sleep(0.8)
            hint = await popup.inner_text('#hint')
            is_error = await popup.evaluate("document.querySelector('#hint').classList.contains('error')")
            check('a failed switch shows an error box with the reason', is_error and 'simulated failure' in hint, hint)
            check('...and the switch shows the real state (still off)', not await popup.is_checked('#mouse'))
            await popup.click('#mouseRow'); await asyncio.sleep(0.8)  # the next action replaces the message
            hint2 = await popup.inner_text('#hint')
            check('...the next action replaces it (here: another simulated failure)', 'simulated failure' in hint2 and hint2.count("Couldn't") == 1, hint2)
            await popup.close(); await pg.close()

            # Icons in the switch boxes, and the copy button next to the site name
            await apply()
            pg = await fresh()
            tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}'); await asyncio.sleep(0.4)
            icons = await popup.evaluate("[...document.querySelectorAll('.row .row-icon')].length")
            check('each switch box has its icon (mouse, window)', icons == 2, icons)
            check('there is no "Unblock this page now" button any more', await popup.locator('#once').count() == 0)
            await popup.click('#copyHost'); await asyncio.sleep(0.3)
            copied = await sw.evaluate('readClipboardText()')
            check('the copy button next to the site copies the site name', copied == 'localhost', copied)
            await popup.close(); await pg.close()

            # A page TabShift can't run on (a browser page) explains why; a normal website shows no such text
            vp = await ctx.new_page(); await vp.goto('chrome://version'); await asyncio.sleep(0.4)
            vid = await sw.evaluate('() => chrome.tabs.query({}).then((ts) => ts.filter((t) => !t.url || !t.url.startsWith("http")).map((t) => t.id).pop())')
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={vid}'); await asyncio.sleep(0.4)
            hint = await popup.inner_text('#hint')
            check("browser page -> the popup explains that browsers don't let extensions run there",
                  "Browsers don't let extensions work on their own pages" in hint and await popup.is_disabled('#mouse'), hint)
            check('...and there is no copy button for the site name there', await popup.is_hidden('#copyHost'))
            await popup.close(); await vp.close()
            pg = await fresh(); tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}'); await asyncio.sleep(0.4)
            check('...and a normal website shows no such text', "Browsers don't let" not in await popup.inner_text('main'))
            await popup.close(); await pg.close()

            # themes: clicking the logo goes mono -> gold -> mono, and the choice is saved
            await sw.evaluate("chrome.storage.local.remove('theme')")
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html'); await asyncio.sleep(0.4)
            seen = [(await popup.evaluate('document.documentElement.dataset.theme'),
                     await popup.evaluate('getComputedStyle(document.body).backgroundColor'))]
            for _ in range(2):
                await popup.click('#theme'); await asyncio.sleep(0.2)
                seen.append((await popup.evaluate('document.documentElement.dataset.theme'),
                             await popup.evaluate('getComputedStyle(document.body).backgroundColor')))
            check('clicking the logo switches mono -> gold -> mono (mono is the default)',
                  [x for x, _ in seen] == ['mono', 'gold', 'mono'] and len({bg for _, bg in seen}) == 2, seen)
            check('only two themes are shipped', await popup.evaluate('THEMES') == ['mono', 'gold'],
                  await popup.evaluate('THEMES'))
            await popup.click('#theme'); await asyncio.sleep(0.2)
            await popup.close()
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html'); await asyncio.sleep(0.4)
            saved = await sw.evaluate('chrome.storage.local.get("theme")')
            check('the chosen theme is remembered when the popup opens again',
                  saved.get('theme') == 'gold' and await popup.evaluate('document.documentElement.dataset.theme') == 'gold', saved)
            await popup.close()
            # Nothing picks a theme for the user any more: the saved choice has to survive a browser start.
            check('the service worker has no random-theme picker left',
                  await sw.evaluate("typeof pickRandomTheme === 'undefined'"))
            kept = await sw.evaluate('''async () => { await rememberAllTabs(); await sync(); await refreshAll();
                return (await chrome.storage.local.get('theme')).theme; }''')
            check('a browser start leaves the chosen theme alone', kept == 'gold', kept)
            await sw.evaluate("chrome.storage.local.remove('theme')")

        if want(6):
            # ---------------------------------------------------------------- 6. options page
            print('\n[6] Options page')
            await apply()
            opt = await ctx.new_page()
            await opt.goto(f'chrome-extension://{ext_id}/options/options.html')
            check('options: "popup switches last only while I stay on the site" is on by default', await opt.is_checked('#resetOnLeave'))
            await opt.uncheck('#resetOnLeave')
            await opt.fill('#mouseHosts', 'Example.com\n# comment\n*.news.org\nexample.com')
            await opt.fill('#windowHosts', 'music.example.com')
            await opt.fill('#policies', '{"docs.google.com": ["blur"]}')
            await opt.click('#save'); await asyncio.sleep(0.6)
            s = await sw.evaluate('chrome.storage.local.get(null)')
            check('save: lists cleaned (lower-case, no duplicates, comments skipped)', s['mouseHosts'] == ['example.com', '*.news.org'] and s['windowHosts'] == ['music.example.com'], s)
            check('save: policies stored', s['policies'] == {'docs.google.com': ['blur']}, s['policies'])
            check('save: the "stay on the site" option is stored', s['resetOnLeave'] is False, s.get('resetOnLeave'))
            regs = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.filter(x => x.id.startsWith("ut-")).length)')
            check('save: content scripts re-registered for the new rules (3 rules x 2 scripts)', regs == 6, regs)

            await opt.fill('#mouseHosts', 'good.com\nbad host!')
            await opt.click('#save'); await asyncio.sleep(0.3)
            s2 = await sw.evaluate('chrome.storage.local.get(null)')
            check('invalid hostname -> error shown, nothing saved', 'bad host!' in await opt.inner_text('#message') and s2['mouseHosts'] == ['example.com', '*.news.org'])
            await opt.fill('#mouseHosts', 'example.com')
            await opt.fill('#policies', '{"example.com": ["nonsense"]}')
            await opt.click('#save'); await asyncio.sleep(0.3)
            check('invalid policy -> error shown', 'Policies' in await opt.inner_text('#message'))
            await opt.click('#reset'); await asyncio.sleep(0.2)
            s3 = await sw.evaluate('chrome.storage.local.get(null)')
            check('factory reset needs a double-click (a single click does nothing)', s3['mouseHosts'] == ['example.com', '*.news.org'])
            await opt.dblclick('#reset'); await asyncio.sleep(0.6)
            s4 = await sw.evaluate('chrome.storage.local.get(null)')
            check('double-click factory reset restores the defaults', s4['mouseHosts'] == [] and s4['windowHosts'] == [] and s4['policies'] == {} and s4['resetOnLeave'] is True, s4)
            await opt.close()

        if want(7):
            # ---------------------------------------------------------------- 7. context menu commands
            print('\n[7] Context-menu commands')
            await apply()
            pg = await fresh()
            tid = await tab_id(BASE)
            tab = {'id': tid, 'url': BASE}
            await sw.evaluate('(t) => onMenuClick({ menuItemId: "mouse-add" }, t)', tab); await asyncio.sleep(0.8)
            s = await sw.evaluate('chrome.storage.local.get(null)')
            check('menu "Right-click: always allow on this hostname" adds the site', s['mouseHosts'] == ['localhost'], s['mouseHosts'])
            await sw.evaluate('(t) => onMenuClick({ menuItemId: "window-add" }, t)', tab); await asyncio.sleep(0.8)
            s = await sw.evaluate('chrome.storage.local.get(null)')
            check('menu "Always active: keep this hostname active" adds the site', s['windowHosts'] == ['localhost'], s['windowHosts'])
            await sw.evaluate('(t) => onMenuClick({ menuItemId: "mouse-remove" }, t)', tab)
            await sw.evaluate('(t) => onMenuClick({ menuItemId: "window-remove" }, t)', tab); await asyncio.sleep(0.8)
            s = await sw.evaluate('chrome.storage.local.get(null)')
            check('the matching "stop" menu items remove them again', s['mouseHosts'] == [] and s['windowHosts'] == [], s)
            await pg.close()

            created = await sw.evaluate("""async () => { const made = []; const create = chrome.contextMenus.create.bind(chrome.contextMenus);
                chrome.contextMenus.create = (props, cb) => { made.push(props); return create(props, cb); };
                await buildMenus(); chrome.contextMenus.create = create; return made; }""")
            force = next((m for m in created if m['id'] == 'force-paste'), None)
            check('menu has "Force Paste" in the page right-click menu and inside text boxes', bool(force) and force['title'] == 'Force Paste' and force['contexts'] == ['editable', 'page'], force)
            check('no "Unblock" item in any right-click menu (the feature was removed)', not any('nblock' in m.get('title', '') for m in created), [m.get('title') for m in created])
            check('menu no longer has "Simulate a click"', not any('imulate' in m.get('title', '') or 'simulate' in m['id'] for m in created), [m['id'] for m in created])
            check('"Force Paste" starts hidden (it is shown per site)', bool(force) and force.get('visible') is False, force)

            # Force Paste is shown only on sites where Mouse Controls are on (saved or temporary rules)
            await sw.evaluate("""(() => { self.__fp = []; self.__fpUpdate = chrome.contextMenus.update;
                chrome.contextMenus.update = (...args) => { if (args[0] === 'force-paste') self.__fp.push(args[1]);
                    return self.__fpUpdate.apply(chrome.contextMenus, args); }; return true; })()""")

            async def force_menu():
                await sw.evaluate('sync()')
                await asyncio.sleep(0.2)
                return await sw.evaluate('self.__fp[self.__fp.length - 1] || null')

            await apply()
            fp = await force_menu()
            check('no Mouse Controls anywhere -> Force Paste hidden on every page', fp == {'visible': False}, fp)
            await apply(mouseHosts=['localhost'])
            fp = await force_menu()
            check('Mouse Controls saved for a site -> Force Paste shown only on that site',
                  bool(fp) and fp.get('visible') is True and '*://localhost/*' in fp.get('documentUrlPatterns', []), fp)
            await apply(windowHosts=['localhost'])
            fp = await force_menu()
            check('only Window Controls on a site -> Force Paste stays hidden', fp == {'visible': False}, fp)
            await apply()
            pg = await fresh()
            tab = {'id': await tab_id(BASE), 'url': BASE}
            await sw.evaluate('(t) => setSite("mouse", t, true, false)', tab); await asyncio.sleep(0.8)
            fp = await force_menu()
            check('Mouse Controls "until you leave this site" -> Force Paste shown on that site',
                  bool(fp) and fp.get('visible') is True and '*://localhost/*' in fp.get('documentUrlPatterns', []), fp)
            await pg.close()
            await apply()
            fp = await force_menu()
            check('Mouse Controls switched off again -> Force Paste hidden again', fp == {'visible': False}, fp)
            await sw.evaluate('(() => { chrome.contextMenus.update = self.__fpUpdate; return true; })()')

        if want(8):
            # ---------------------------------------------------------------- 8. live vs reload
            print('\n[8] What changes live, and what needs the page to reload')
            await apply(reloadOnChange=False)
            pg = await fresh(); tid = await tab_id(BASE)
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}')
            await asyncio.sleep(0.4)
            await pg.evaluate('window.__marker = 1')
            await popup.locator('label.row').nth(0).click(); await asyncio.sleep(1.2)
            dot = await popup.get_attribute('#dot', 'class')
            icon = await sw.evaluate('(id) => (globalThis.__lastIcon || {})[id] || null', tid)
            check('auto-reload off: Mouse switch -> popup and toolbar icon update, tab not reloaded, right-click works at once',
                  dot == 'dot yellow' and icon == 'icons/status-yellow-16.png' and await pg.evaluate('window.__marker') == 1
                  and await right_click_unlocked(pg, '#m1', 'm1'), (dot, icon))
            await popup.locator('label.row').nth(1).click(); await asyncio.sleep(1.2)
            check('auto-reload off: Window switch -> tab not reloaded, and the page keeps its old behaviour (Window Controls load at page start)',
                  await pg.evaluate('window.__marker') == 1 and await pg.evaluate(PROBE) != [])
            await pg.reload(); await asyncio.sleep(0.5)
            check('...after a manual reload Window Controls are active', await pg.evaluate(PROBE) == [])
            await popup.close(); await pg.close()

        if want(9):
            # ---------------------------------------------------------------- 9. restart
            print('\n[9] Settings survive a browser restart and an extension reload')
            await apply(mouseHosts=['localhost'], windowHosts=['localhost'])
            sw_errors.extend(await sw.evaluate('globalThis.__errors || []'))
            await ctx.close()
            ctx = await launch(p); watch(ctx)
            sw = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event('serviceworker', timeout=15000)
            await sw.evaluate(HOOKS_JS)
            s2 = await sw.evaluate('chrome.storage.local.get(null)')
            check('after restart: the saved site lists are still there', s2['mouseHosts'] == ['localhost'] and s2['windowHosts'] == ['localhost'], s2)
            # Known quirk (see README): at start-up the worker unregisters and re-registers everything, so
            # the count dips to 0 for a moment. Wait for that to finish, then check the final state.
            for _ in range(50):
                n = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.filter(x => x.id.startsWith("ut-")).length)')
                if n == 4:
                    break
                await asyncio.sleep(0.1)
            check('after restart: content scripts are registered again (once the start-up sync has finished)', n == 4, n)
            pg = await fresh(); tid = await tab_id(BASE); await asyncio.sleep(0.4)
            check('after restart: Mouse Controls work (nothing was re-enabled)', await right_click_unlocked(pg, '#m1', 'm1'))
            check('after restart: Window Controls are active', await pg.evaluate(PROBE) == [])
            popup = await ctx.new_page()
            await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={tid}'); await asyncio.sleep(0.5)
            check('after restart: popup shows green', await popup.get_attribute('#dot', 'class') == 'dot green')
            await popup.close(); await pg.close()

            try:
                await sw.evaluate('chrome.runtime.reload()')
            except Exception:
                pass                                    # the worker is killed mid-call, that is expected
            try:
                sw = await ctx.wait_for_event('serviceworker', timeout=12000)
                await sw.evaluate(HOOKS_JS)
                s3 = await sw.evaluate('chrome.storage.local.get(null)')
                n = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.filter(x => x.id.startsWith("ut-")).length)')
                pg = await fresh()
                check('after chrome.runtime.reload(): settings, registered scripts and behaviour are intact',
                      s3['mouseHosts'] == ['localhost'] and n == 4 and await right_click_unlocked(pg, '#m1', 'm1'), (s3, n))
                await pg.close()
            except Exception:
                # Headless Chromium leaves ANY extension that was loaded with --load-extension disabled after
                # chrome.runtime.reload() (a blank test extension does the same), so this cannot be tested here.
                # The browser-restart checks above cover persistence. Start a working browser for what follows.
                skip('chrome.runtime.reload()', 'this headless Chromium disables command-line-loaded extensions on reload')
                await ctx.close()
                ctx = await launch(p); watch(ctx)
                sw = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event('serviceworker', timeout=15000)
                await sw.evaluate(HOOKS_JS)

        if want(10):
            # ---------------------------------------------------------------- 10. leaving a site
            print('\n[10] Moving to another site turns the popup switches off again')
            OTHER = BASE.replace('localhost', '127.0.0.1')

            async def popup_for(url):
                popup = await ctx.new_page()
                await popup.goto(f'chrome-extension://{ext_id}/popup/popup.html?tabId={await tab_id(url)}')
                await asyncio.sleep(0.5)
                return popup

            async def popup_switch(url, row):          # row 0 = Mouse Controls, row 1 = Window Controls
                popup = await popup_for(url)
                await popup.locator('label.row').nth(row).click()
                await asyncio.sleep(1.6)               # the tab reloads
                await popup.close()

            async def goto(page, url, wait=1.2):
                await page.goto(url)
                await asyncio.sleep(wait)

            await apply()
            pg = await fresh()
            await popup_switch(BASE, 0); await popup_switch(BASE, 1)
            l = await lists()
            check('popup switches are kept as "until you leave" rules, not in the saved lists',
                  l['tempMouseHosts'] == ['localhost'] and l['tempWindowHosts'] == ['localhost'] and l['mouseHosts'] == [] and l['windowHosts'] == [], l)
            popup = await popup_for(BASE)
            note = await popup.inner_text('#mouseNote'); await popup.close()
            check('popup says "On until you leave this site."', note == 'On until you leave this site.', note)
            check('while you stay on the site both controls work',
                  await right_click_unlocked(pg, '#m1', 'm1') and await pg.evaluate(PROBE) == [])

            await goto(pg, BASE + '?page=2')
            check('another page of the same site keeps everything on', (await lists())['tempMouseHosts'] == ['localhost'])
            await goto(pg, SUB)
            check('a subdomain of the same site (covered by the rule) keeps everything on',
                  (await lists())['tempMouseHosts'] == ['localhost'] and await right_click_unlocked(pg, '#m1', 'm1'))

            await goto(pg, OTHER)
            l = await lists()
            tid = await tab_id(OTHER)
            icon = await sw.evaluate('(id) => (globalThis.__lastIcon || {})[id] || null', tid)
            check('moving to another site turns EVERYTHING off (temporary rules removed)', l['tempMouseHosts'] == [] and l['tempWindowHosts'] == [], l)
            check('...the toolbar icon of that tab is red again', icon == 'icons/status-red-16.png', icon)
            popup = await popup_for(OTHER)
            check('...and the popup shows both controls OFF for the new site', 'both controls are off' in (await popup.inner_text('#statusText')).lower())
            await popup.close()
            await goto(pg, BASE)
            check('coming back to the first site: it is still off (right-click and window events blocked again)',
                  not await right_click_unlocked(pg, '#m1', 'm1') and await pg.evaluate(PROBE) != [])
            await pg.close()

            await apply()
            pg1 = await fresh()
            await popup_switch(BASE, 0)
            pg2 = await fresh()
            await goto(pg1, OTHER)
            check('two tabs on the site: leaving in one tab keeps it on while the other tab is still there',
                  (await lists())['tempMouseHosts'] == ['localhost'])
            await pg2.close(); await asyncio.sleep(1.2)
            check('...and it is switched off when the last tab on the site is closed', (await lists())['tempMouseHosts'] == [])
            await pg1.close()

            await apply()
            pg = await fresh()
            await popup_switch(BASE, 0)
            await pg.close(); await asyncio.sleep(1.2)
            check('closing the tab switches it off', (await lists())['tempMouseHosts'] == [])

            await apply(mouseHosts=['localhost'])
            pg = await fresh()
            await goto(pg, OTHER); await goto(pg, BASE)
            check('saved rules (Options page) are NOT reset by moving between sites',
                  (await lists())['mouseHosts'] == ['localhost'] and await right_click_unlocked(pg, '#m1', 'm1'))
            await pg.close()

            await apply()
            pg = await fresh()
            tab = {'id': await tab_id(BASE), 'url': BASE}
            await sw.evaluate('(t) => onMenuClick({ menuItemId: "mouse-add" }, t)', tab); await asyncio.sleep(1.2)
            await goto(pg, OTHER); await goto(pg, BASE)
            check('"always allow on this hostname" (toolbar menu) is saved and survives moving between sites',
                  (await lists())['mouseHosts'] == ['localhost'] and await right_click_unlocked(pg, '#m1', 'm1'))
            await pg.close()

            await apply(resetOnLeave=False)
            pg = await fresh()
            await popup_switch(BASE, 0)
            l = await lists()
            check('option off: the popup switch saves the site like before', l['mouseHosts'] == ['localhost'] and l['tempMouseHosts'] == [], l)
            await goto(pg, OTHER); await goto(pg, BASE)
            check('option off: it stays on after moving to another site and back', await right_click_unlocked(pg, '#m1', 'm1'))
            await pg.close()

        if want(11):
            # ---------------------------------------------------------------- 11. rules are never dropped needlessly
            print('\n[11] Changing the settings never unregisters a rule that did not change')
            await apply(mouseHosts=['localhost'])
            outcome = await sw.evaluate("""async () => {
                const ids = async () => (await chrome.scripting.getRegisteredContentScripts()).map((s) => s.id);
                const keep = await ids();
                let samples = 0, missing = 0, running = true;
                const sampler = (async () => { while (running) { const now = await ids(); samples++; if (!keep.every((id) => now.includes(id))) missing++; } })();
                for (const hosts of [['localhost', 'a.example.com'], ['localhost'], ['localhost', 'b.example.com', 'c.example.com'], ['localhost']]) {
                  await chrome.storage.local.set({ mouseHosts: hosts });
                  await chrome.storage.session.set({ tempWindowHosts: hosts.slice(1) });
                  await new Promise((r) => setTimeout(r, 150));
                }
                running = false; await sampler;
                return { samples, missing, keep: keep.length };
            }""")
            check(f"the registration of an unchanged rule was present in all {outcome['samples']} samples taken while other rules were added and removed",
                  outcome['keep'] == 2 and outcome['samples'] > 20 and outcome['missing'] == 0, outcome)

        if want(12):
            # ---------------------------------------------------------------- 12. Force Paste
            print('\n[12] Force Paste (right-click inside a text box)')
            await apply()          # the site is NOT enabled: Force Paste must work without Mouse Controls
            pg = await fresh()
            tab = {'id': await tab_id(BASE), 'url': BASE}

            async def force_paste(page, selector, text):
                await page.evaluate('t => navigator.clipboard.writeText(t)', text)
                await page.click(selector)
                return await sw.evaluate('([t, f]) => forcePaste(t, f)', [tab, 0])

            await pg.evaluate("""() => { document.body.insertAdjacentHTML('beforeend',
                '<textarea id="ta"></textarea><input id="em" type="email"><input id="ro" readonly value="locked">' +
                '<div id="ce" contenteditable="true" style="min-height:24px;border:1px solid #888"></div>'); }""")
            await pg.evaluate('window.__inputs = 0; document.addEventListener("input", () => window.__inputs++)')

            check('baseline: a normal paste into a field with onpaste="return false" is blocked',
                  (await paste_into(pg, '#m3', 'hello world')) == '')
            await pg.evaluate('document.querySelector("#m3").value = ""; window.__inputs = 0')
            r = await force_paste(pg, '#m3', 'hello world')
            check('Force Paste fills the field that blocks pasting', r.get('ok') and await pg.evaluate('document.querySelector("#m3").value') == 'hello world', r)
            check('...and tells the page the value changed (React/Vue-style listeners hear an input event)', await pg.evaluate('window.__inputs') >= 1)

            check('baseline: a normal paste into a field that wipes pastes longer than 2 characters is blocked',
                  (await paste_into(pg, '#m14', 'abcdefgh')) == '')
            r = await force_paste(pg, '#m14', 'abcdefgh')
            check('Force Paste gets past the "input" paste limit', r.get('ok') and await pg.evaluate('document.querySelector("#m14").value') == 'abcdefgh', r)

            await pg.evaluate('document.querySelector("#ta").value = "xxXXxx"')
            await pg.evaluate('document.querySelector("#ta").focus(); document.querySelector("#ta").setSelectionRange(2, 4)')
            await pg.evaluate('t => navigator.clipboard.writeText(t)', 'YY')
            r = await sw.evaluate('([t, f]) => forcePaste(t, f)', [tab, 0])
            check('Force Paste replaces the selected text, like a real paste', r.get('ok') and await pg.evaluate('document.querySelector("#ta").value') == 'xxYYxx', r)

            r = await force_paste(pg, '#em', 'a@b.co')
            check('email fields (no text selection) work too', r.get('ok') and await pg.evaluate('document.querySelector("#em").value') == 'a@b.co', r)
            r = await force_paste(pg, '#ce', 'rich text box')
            check('contenteditable boxes work too', r.get('ok') and 'rich text box' in await pg.evaluate('document.querySelector("#ce").innerText'), r)

            await pg.evaluate('document.querySelector("#m3").value = ""')
            await pg.evaluate('t => navigator.clipboard.writeText(t)', 'via menu')
            await pg.click('#m3')
            await sw.evaluate('([t]) => onMenuClick({ menuItemId: "force-paste", frameId: 0 }, t)', [tab]); await asyncio.sleep(0.5)
            check('the "Force Paste" menu item does the same', await pg.evaluate('document.querySelector("#m3").value') == 'via menu')

            await pg.evaluate('document.activeElement.blur()')
            r = await sw.evaluate('([t, f]) => forcePaste(t, f)', [tab, 0])
            check('no text box focused -> clear message, nothing happens', r.get('ok') is False and 'text box' in r.get('message', ''), r)
            r = await force_paste(pg, '#ro', 'nope')
            check('read-only field -> refused', r.get('ok') is False and await pg.evaluate('document.querySelector("#ro").value') == 'locked', r)
            await pg.evaluate('t => navigator.clipboard.writeText(t)', '')
            await pg.click('#m3')
            r = await sw.evaluate('([t, f]) => forcePaste(t, f)', [tab, 0])
            check('empty clipboard -> clear message', r.get('ok') is False and 'clipboard' in r.get('message', ''), r)

            # A box the page keeps selected but the user cannot see: the clipboard is never read
            await pg.evaluate('t => navigator.clipboard.writeText(t)', 'clipboard secret')
            hidden_boxes = {
                'off-screen': 'position:absolute;left:-9999px;top:0',
                'fully transparent': 'opacity:0',
                'tiny (1x1 pixel)': 'width:1px;height:1px;padding:0;border:0',
            }
            for name, css in hidden_boxes.items():
                await pg.evaluate('''(css) => { document.querySelector('#trap')?.remove();
                    const h = Object.assign(document.createElement('input'), { id: 'trap' });
                    h.style.cssText = css; document.body.prepend(h); h.focus(); }''', css)
                seen = await sw.evaluate('''async ([t]) => {
                    const create = chrome.offscreen.createDocument; let opened = 0;
                    chrome.offscreen.createDocument = (...a) => { opened++; return create.apply(chrome.offscreen, a); };
                    try { return { r: await forcePaste(t, 0), opened }; } finally { chrome.offscreen.createDocument = create; } }''', [tab])
                value = await pg.evaluate('document.querySelector("#trap").value')
                check(f'page keeps a box selected that is {name} -> clipboard not read, nothing pasted, "Click inside a text box first."',
                      seen['opened'] == 0 and value == '' and 'text box' in seen['r'].get('message', ''), seen)
            await pg.evaluate("document.querySelector('#trap').remove()")

            # The page menu still works when a visible text box is selected (click in the box, right-click beside it)
            await pg.evaluate('document.querySelector("#m3").value = ""')
            await pg.evaluate('t => navigator.clipboard.writeText(t)', 'still works')
            await pg.click('#m3')
            await sw.evaluate('([t]) => onMenuClick({ menuItemId: "force-paste", frameId: 0, editable: false }, t)', [tab]); await asyncio.sleep(0.5)
            check('page menu with a visible text box selected -> still pastes into it', await pg.evaluate('document.querySelector("#m3").value') == 'still works')
            await pg.close()

        if want(14):
            # ---------------------------------------------------------------- 14. keep Window Controls tabs loaded
            print('\n[14] Tabs with Window Controls ON are not auto-discarded (Memory Saver)')
            OTHER = BASE.replace('localhost', '127.0.0.1')
            ad = '(id) => chrome.tabs.get(id).then((t) => t.autoDiscardable)'
            kept = '() => chrome.storage.session.get({ keptTabs: {} }).then((s) => s.keptTabs)'
            await apply(windowHosts=['localhost'])
            pg = await fresh(); tid = await tab_id(BASE)
            other = await fresh(OTHER); oid = await tab_id(OTHER)
            await asyncio.sleep(0.3)
            check('Window Controls ON (saved rule) -> the tab is not auto-discardable', await sw.evaluate(ad, tid) is False)
            check('a tab on another site stays auto-discardable', await sw.evaluate(ad, oid) is True)
            await pg.goto(OTHER + '?left=1'); await asyncio.sleep(0.4)
            check('after leaving the site -> auto-discardable again', await sw.evaluate(ad, tid) is True)
            await pg.goto(BASE); await asyncio.sleep(0.4)
            check('back on the site -> not auto-discardable again', await sw.evaluate(ad, tid) is False)
            await apply(); await asyncio.sleep(0.4)
            check('rule removed -> auto-discardable again, and TabShift forgets the tab',
                  await sw.evaluate(ad, tid) is True and await sw.evaluate(kept) == {}, await sw.evaluate(kept))

            await apply(reloadOnChange=False)
            await sw.evaluate('(id) => chrome.tabs.get(id).then((tab) => setSite("window", tab, true, false))', tid); await asyncio.sleep(0.4)
            check('"until you leave this site" switch from the popup -> not auto-discardable', await sw.evaluate(ad, tid) is False)
            await apply(); await asyncio.sleep(0.4)

            # A tab someone else made non-discardable (chrome://discards, another extension) is left alone.
            await sw.evaluate('(id) => chrome.tabs.update(id, { autoDiscardable: false })', oid)
            await sw.evaluate('refreshAll()')
            check("a tab made non-discardable by someone else stays that way (other site)", await sw.evaluate(ad, oid) is False)
            await sw.evaluate('(id) => chrome.tabs.update(id, { autoDiscardable: false })', tid)
            await apply(windowHosts=['localhost']); await asyncio.sleep(0.3)
            await apply(); await asyncio.sleep(0.4)
            check("...and when Window Controls go on and off again on its site, TabShift does not switch it back",
                  await sw.evaluate(ad, tid) is False and await sw.evaluate(kept) == {}, await sw.evaluate(kept))
            for i in (tid, oid):
                await sw.evaluate('(id) => chrome.tabs.update(id, { autoDiscardable: true })', i)

            await apply(windowHosts=['localhost']); await asyncio.sleep(0.3)
            check('TabShift remembers the tab it changed', str(tid) in await sw.evaluate(kept))
            await pg.close(); await asyncio.sleep(0.4)
            check('closing that tab -> TabShift forgets it', str(tid) not in await sw.evaluate(kept), await sw.evaluate(kept))
            await other.close()

            sw_errors.extend(await sw.evaluate('globalThis.__errors || []'))
            await ctx.close()
            ctx = await launch(p); watch(ctx)
            sw = ctx.service_workers[0] if ctx.service_workers else await ctx.wait_for_event('serviceworker', timeout=15000)
            await sw.evaluate(HOOKS_JS)
            for _ in range(50):
                n = await sw.evaluate('chrome.scripting.getRegisteredContentScripts().then(r => r.filter(x => x.id.startsWith("ut-")).length)')
                if n == 2:
                    break
                await asyncio.sleep(0.1)
            pg = await fresh(); tid = await tab_id(BASE); await asyncio.sleep(0.4)
            check('after a browser restart with the saved rule -> the tab is not auto-discardable', await sw.evaluate(ad, tid) is False)
            await pg.close()
            await apply()

        if want(15):
            # ---------------------------------------------------------------- 15. Image paste with Mouse Controls
            print('\n[15] Image paste with Mouse Controls')

            async def image_paste(pg):
                await pg.evaluate('''async () => {
                    const canvas = document.createElement('canvas');
                    canvas.width = canvas.height = 2;
                    canvas.getContext('2d').fillRect(0, 0, 2, 2);
                    const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
                    await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
                    document.querySelector('#image-paste-test')?.remove();
                    const box = document.createElement('textarea');
                    box.id = 'image-paste-test';
                    document.body.prepend(box);
                    window.__imagePaste = { received: false, prevented: false };
                    box.addEventListener('paste', (event) => {
                        window.__imagePaste.received = Array.from(event.clipboardData.items)
                            .some(item => item.kind === 'file' && item.type === 'image/png');
                        event.preventDefault();
                        window.__imagePaste.prevented = event.defaultPrevented;
                    });
                }''')
                await pg.click('#image-paste-test')
                await pg.keyboard.press('Control+V')
                await asyncio.sleep(0.15)
                return await pg.evaluate('window.__imagePaste')

            await apply(mouseHosts=['localhost'])
            pg = await fresh()
            result = await image_paste(pg)
            check('saved Mouse Controls: website receives and can handle the image paste',
                  result['received'] and result['prevented'], result)
            await pg.close()

            await apply()
            pg = await fresh()
            result = await sw.evaluate('(id) => chrome.tabs.get(id).then(t => setSite("mouse", t, true, false))', await tab_id(BASE))
            await asyncio.sleep(0.2)
            pasted = await image_paste(pg)
            check('Mouse Controls switched on without reload: website receives and can handle the image paste',
                  result.get('live') and pasted['received'] and pasted['prevented'], pasted)
            await pg.close()
            await apply()

        if want(13):
            # ---------------------------------------------------------------- 13. errors + Chrome's own view
            print('\n[13] Errors and how Chrome sees the extension')
            sw_errors.extend(await sw.evaluate('globalThis.__errors || []'))
            check('service worker: no errors, unhandled rejections or console.error calls', not sw_errors, sw_errors[:3])
            check('pages, popup and options: no console errors or uncaught exceptions', not console_errors and not page_errors, (console_errors + page_errors)[:3])
            try:
                ext_page = await ctx.new_page()
                await ext_page.goto('chrome://extensions'); await asyncio.sleep(1.5)
                items = await ext_page.evaluate("""() => { const out = [];
                    const walk = (root) => { for (const el of root.querySelectorAll('*')) {
                        if (el.tagName === 'EXTENSIONS-ITEM' && el.data) out.push({ name: el.data.name, state: el.data.state,
                            location: el.data.location, runtime: (el.data.runtimeErrors || []).length, manifest: (el.data.manifestErrors || []).length });
                        if (el.shadowRoot) walk(el.shadowRoot); } };
                    walk(document); return out; }""")
                mine = [i for i in items if i['name'] == 'TabShift']
                check('chrome://extensions lists "TabShift", loaded unpacked and enabled',
                      len(mine) == 1 and mine[0]['location'] == 'UNPACKED' and mine[0]['state'] == 'ENABLED', items)
                check('chrome://extensions reports no runtime or manifest errors', bool(mine) and mine[0]['runtime'] == 0 and mine[0]['manifest'] == 0, mine)
                await ext_page.close()
            except Exception as error:
                skip('chrome://extensions page check', str(error)[:120])

        await ctx.close()

    print('\n' + ('ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED: ' + '; '.join(failures)))
    sys.exit(1 if failures else 0)


asyncio.run(main())
