"""Generate every TabShift icon from ONE vector design.

The logo: a white shield and a white mouse cursor, both with black outlines.
Status icons add one small coloured dot (the logo itself stays black and white).

  icons/tabshift-logo.svg                              the logo (used in the popup, options and README)
  icons/icon{16,32,48,128}.png                         the logo alone (extensions page, notifications)
  icons/status-{red,yellow,green}-{16,32,48,128}.png   the logo + status dot (toolbar)

Each PNG is rendered by Chromium at its exact size, so the edges are crisp and
the outline gets a little thicker on the small sizes to stay readable.

Needs Playwright:  pip install playwright && playwright install chromium
Run:               python tools/make_icons.py
"""
import os
from playwright.sync_api import sync_playwright

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'icons')

WHITE, BLACK = '#FFFFFF', '#000000'
STATUS_COLORS = {'red': '#EF4444', 'yellow': '#F59E0B', 'green': '#22C55E'}

# Outline width (in the 100x100 drawing) per output size: thicker when small.
OUTLINE = {16: 7.5, 32: 5.6, 48: 4.8, 128: 4.4}

# Shield (flat sides, gently peaked top, pointed bottom)
SHIELD = ('M35 7 C45 14 55 17 65 17 L65 50 C65 72 51 86 35 94 '
          'C19 86 5 72 5 50 L5 17 C15 17 25 14 35 7 Z')

# Mouse cursor: the classic arrow, scaled and moved so it overlaps the shield
ARROW = [(0, 0), (0, 16.5), (4.3, 12.6), (6.9, 19.5), (10.4, 18.1), (7.8, 11.4), (12.8, 11.4)]
SCALE, TIP = 2.9, (33, 36)
CURSOR = ' '.join(f'{TIP[0] + x * SCALE:.1f},{TIP[1] + y * SCALE:.1f}' for x, y in ARROW)

DOT = {'cx': 86, 'cy': 15.5, 'r': 11.5}
# Without the dot the drawing sits left of centre; shift the view so it is centred.
CENTER_SHIFT = -11


def logo_svg(size, outline, status=None):
    """Return the logo as an SVG string. `status` is None, 'red', 'yellow' or 'green'."""
    view_x = 0 if status else CENTER_SHIFT
    stroke = f'stroke="{BLACK}" stroke-width="{outline}" stroke-linejoin="round" stroke-linecap="round"'
    dot = ''
    if status:
        dot = (f'<circle cx="{DOT["cx"]}" cy="{DOT["cy"]}" r="{DOT["r"]}" '
               f'fill="{STATUS_COLORS[status]}" stroke="{BLACK}" stroke-width="{outline * 0.6:.2f}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
            f'viewBox="{view_x} 0 100 100">'
            f'<path d="{SHIELD}" fill="{WHITE}" {stroke}/>'
            f'<polygon points="{CURSOR}" fill="{WHITE}" {stroke}/>'
            f'{dot}</svg>')


def main():
    os.makedirs(OUT, exist_ok=True)

    # The scalable logo for the popup / options page / README
    with open(os.path.join(OUT, 'tabshift-logo.svg'), 'w') as f:
        f.write(logo_svg(128, 4.2) + '\n')

    jobs = []  # (file name, svg, size)
    for size, outline in OUTLINE.items():
        jobs.append((f'icon{size}.png', logo_svg(size, outline), size))
        for status in STATUS_COLORS:
            jobs.append((f'status-{status}-{size}.png', logo_svg(size, outline, status), size))

    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, svg, size in jobs:
            page = browser.new_page(viewport={'width': size, 'height': size}, device_scale_factor=1)
            page.set_content(f'<html><body style="margin:0;background:transparent">{svg}</body></html>')
            page.screenshot(path=os.path.join(OUT, name), omit_background=True,
                            clip={'x': 0, 'y': 0, 'width': size, 'height': size})
            page.close()
        browser.close()
    print(f'wrote tabshift-logo.svg and {len(jobs)} PNG icons to', os.path.abspath(OUT))


if __name__ == '__main__':
    main()
