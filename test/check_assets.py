"""Static checks for TabShift (no browser needed).

  - manifest.json is valid Manifest V3 and uses the TabShift name
  - every file the manifest, background.js and the HTML pages point to exists
  - every icon has the right size, a transparent background and the right colours
  - every JavaScript file passes `node --check`
  - the old name "UnlockTab" is gone from user-facing files
  - the code makes no network requests

Needs Pillow (pip install pillow) and, for the syntax check, Node.js.
Run:  python test/check_assets.py
"""
import json, os, re, subprocess, sys
from PIL import Image

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
failures = []


def check(name, ok, detail=''):
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  ' + str(detail)) if detail and not ok else ''}")
    if not ok:
        failures.append(name)


def path(*parts):
    return os.path.join(ROOT, *parts)


def read(*parts):
    with open(path(*parts), encoding='utf-8') as f:
        return f.read()


def all_files(*folders, exts=None):
    out = []
    for folder in folders:
        base = path(folder)
        if os.path.isfile(base):
            out.append(base)
            continue
        for d, dirs, files in os.walk(base):
            dirs[:] = [x for x in dirs if x not in ('__pycache__', 'docs', '.git')]
            out += [os.path.join(d, f) for f in files if not exts or f.endswith(exts)]
    return out


# ---------------------------------------------------------------- manifest
print('\n[manifest]')
manifest = json.loads(read('manifest.json'))
check('manifest.json is valid JSON', True)
check('manifest_version is 3', manifest.get('manifest_version') == 3)
check('name is "TabShift"', manifest.get('name') == 'TabShift', manifest.get('name'))
check('description is set and within the 132 character limit', 0 < len(manifest.get('description', '')) <= 132)
check('description is the TabShift one', manifest['description'] == 'Customize browser interactions with independent Mouse and Window controls.')
check('toolbar title is "TabShift"', manifest['action']['default_title'] == 'TabShift')
expected_permissions = {'storage', 'scripting', 'contextMenus', 'notifications', 'clipboardRead', 'offscreen'}
check('permissions are exactly the expected six (nothing extra asked for)', set(manifest['permissions']) == expected_permissions, manifest['permissions'])
check('host access is the only host permission', manifest.get('host_permissions') == ['*://*/*'], manifest.get('host_permissions'))
check('version looks like 1.2.3', bool(re.fullmatch(r'\d+(\.\d+){1,3}', manifest['version'])), manifest['version'])

# ---------------------------------------------------------------- referenced files
print('\n[referenced files]')
referenced = set(manifest['icons'].values()) | set(manifest['action']['default_icon'].values())
referenced |= {manifest['background']['service_worker'], manifest['action']['default_popup'], manifest['options_ui']['page']}
missing = sorted(r for r in referenced if not os.path.isfile(path(r)))
check(f'manifest: all {len(referenced)} referenced files exist', not missing, missing)

background = read('background.js')
status_files = [f'icons/status-{c}-{s}.png' for c in ('red', 'yellow', 'green') for s in (16, 32, 48, 128)]
check("background.js builds its icon paths as icons/status-<color>-<size>.png", 'icons/status-${color}-16.png' in background and 'icons/status-${color}-128.png' in background)
check('all 12 status icon files that background.js can ask for exist', all(os.path.isfile(path(f)) for f in status_files), [f for f in status_files if not os.path.isfile(path(f))])
m = re.search(r"iconUrl: '([^']+)'", background)
check('notification icon exists', bool(m) and os.path.isfile(path(m.group(1))), m and m.group(1))
for src in ('src/mouse.js', 'src/mouse-main.js', 'src/window-active.js', 'src/window-bridge.js', 'src/lib/match.js'):
    check(f'{src} (registered by background.js) exists', src in background and os.path.isfile(path(src)))

m = re.search(r"url: '(offscreen/[^']+)'", background)
check('Force Paste: the offscreen page background.js opens exists', bool(m) and os.path.isfile(path(m.group(1))), m and m.group(1))

for page in ('popup/popup.html', 'options/options.html', 'offscreen/clipboard.html', 'welcome/welcome.html'):
    html = read(page)
    refs = re.findall(r'(?:src|href)="(\.\./[^"#]+|[a-zA-Z0-9_./-]+\.(?:css|js|svg|png))"', html)
    bad = [r for r in refs if not os.path.isfile(path(os.path.dirname(page), r))]
    check(f'{page}: all {len(refs)} local files it loads exist', refs and not bad, bad)

# ---------------------------------------------------------------- icons
print('\n[icons]')
check('tabshift-logo.svg exists and is an SVG', read('icons', 'tabshift-logo.svg').lstrip().startswith('<svg'))
svg = read('icons', 'tabshift-logo.svg')
check('logo SVG uses only white, black fills/strokes (no gradients, no red)', not re.search(r'gradient|filter|#EF4444|red', svg, re.I) and svg.count('#FFFFFF') >= 2 and '#000000' in svg)

sizes_ok, alpha_ok, mono_ok, dot_ok, problems = True, True, True, True, []
for size in (16, 32, 48, 128):
    neutral = Image.open(path('icons', f'icon{size}.png'))
    if neutral.size != (size, size):
        sizes_ok = False; problems.append(f'icon{size}.png is {neutral.size}')
    variants = {'neutral': neutral}
    for color in ('red', 'yellow', 'green'):
        im = Image.open(path('icons', f'status-{color}-{size}.png'))
        if im.size != (size, size):
            sizes_ok = False; problems.append(f'status-{color}-{size}.png is {im.size}')
        variants[color] = im
    for name, im in variants.items():
        rgba = im.convert('RGBA')
        if rgba.getpixel((0, size - 1))[3] != 0:        # bottom-left corner must be see-through
            alpha_ok = False; problems.append(f'{name}-{size} corner not transparent')
        colored = [(x, y) for y in range(size) for x in range(size)
                   if rgba.getpixel((x, y))[3] > 200 and max(rgba.getpixel((x, y))[:3]) - min(rgba.getpixel((x, y))[:3]) > 40]
        if name == 'neutral' and colored:
            mono_ok = False; problems.append(f'neutral-{size} has coloured pixels')
        if name != 'neutral':
            if not colored or min(x for x, _ in colored) < size * 0.65 or max(y for _, y in colored) > size * 0.35:
                dot_ok = False; problems.append(f'{name}-{size}: colour outside the top-right dot')
check('all 16 PNG icons (4 sizes x neutral/red/yellow/green) have the exact pixel size', sizes_ok, problems)
check('every icon has a transparent background', alpha_ok, problems)
check('the neutral icons are pure black and white', mono_ok, problems)
check('status colour appears only in the small top-right dot', dot_ok, problems)

# ---------------------------------------------------------------- JavaScript syntax
print('\n[javascript]')
js_files = [f for f in all_files('background.js', 'src', 'popup', 'options', 'offscreen', exts='.js')]
try:
    bad = [os.path.relpath(f, ROOT) for f in js_files if subprocess.run(['node', '--check', f], capture_output=True).returncode != 0]
    check(f'node --check passes for all {len(js_files)} JavaScript files', not bad, bad)
except FileNotFoundError:
    print('  SKIP  node is not installed, syntax not checked')

# ---------------------------------------------------------------- branding and privacy
print('\n[branding and privacy]')
INTERNAL = re.compile(r'__unlockTab\w*|unlocktab\.(?:window|mouse)|data-unlocktab-rc|__unlocktab_style|@layer unlocktab', re.I)
text_files = all_files('manifest.json', 'background.js', 'src', 'popup', 'options', 'offscreen', 'test', 'tools', 'README.md', 'LICENSE')
leftovers, internal = [], {}
for f in text_files:
    if f.endswith(('.png', '.pyc', '.ttf')) or os.path.basename(f) in ('check_assets.py', 'e2e_chromium.py'):  # these two search for the old name on purpose
        continue
    with open(f, encoding='utf-8') as fh:
        for n, line in enumerate(fh, 1):
            for hit in INTERNAL.findall(line):
                internal[hit] = internal.get(hit, 0) + 1
            if re.search('unlocktab', INTERNAL.sub('', line), re.I):
                leftovers.append(f'{os.path.relpath(f, ROOT)}:{n}')
check('no "UnlockTab" left in user-facing files', not leftovers, leftovers)
print('        internal identifiers kept on purpose:', ', '.join(f'{k} x{v}' for k, v in sorted(internal.items())) or 'none')

net = re.compile(r'\bfetch\s*\(|XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts\s*\(\s*[\'"]https?:')
hits = [os.path.relpath(f, ROOT) for f in all_files('background.js', 'src', 'popup', 'options', 'offscreen', exts='.js') if net.search(open(f, encoding='utf-8').read())]
check('no network request APIs (fetch, XHR, WebSocket, beacon) in the extension code', not hits, hits)
fonts = all_files('popup', exts='.ttf')
check(f'every bundled font ({len(fonts)}) has its licence file (OFL.txt) next to it',
      all(os.path.exists(os.path.join(os.path.dirname(f), 'OFL.txt')) for f in fonts), [os.path.relpath(f, ROOT) for f in fonts])
check('no remotely hosted scripts in the HTML pages', not re.search(r'<script[^>]+src="https?:', read('popup/popup.html') + read('options/options.html') + read('welcome/welcome.html')))

# ---------------------------------------------------------------- README
print('\n[readme]')
readme_text = read('README.md')
refs = set(re.findall(r'(?:src|href)="([^"#]+)"', readme_text)) | set(re.findall(r'\]\(([^)\s#]+)\)', readme_text))
local = sorted(r for r in refs if not re.match(r'(https?:|mailto:)', r))
missing = [r for r in local if not os.path.exists(path(r))]
check(f'README: all {len(local)} local images and links point to files that exist', not missing, missing)

print('\n' + ('ALL CHECKS PASSED' if not failures else f'{len(failures)} CHECK(S) FAILED: ' + '; '.join(failures)))
sys.exit(1 if failures else 0)
