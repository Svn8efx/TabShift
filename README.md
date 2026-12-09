<img align="left" src="icons/tabshift-logo.svg" width="150" alt="TabShift Logo">

<p align="center">
  <img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=500&size=20&pause=1200&color=36BCF7&center=true&vCenter=true&width=600&height=40&lines=Access+your+mouse+freely;Restore+right-click+%26+text+selection;Customize+window+visibility+signals;Manage+browser+focus+signals;Your+browser.+Your+controls." alt="TabShift animated tagline">
</p>

<p align="center">
  <b>A browser extension that puts website restrictions back in your hands.</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Manifest-V3-brightgreen?style=flat-square&logo=googlechrome&logoColor=white">
  <img src="https://img.shields.io/badge/Platform-Chrome-blue?style=flat-square&logo=googlechrome&logoColor=white">
  <img src="https://img.shields.io/badge/JavaScript-Vanilla-yellow?style=flat-square&logo=javascript&logoColor=black">
  <img src="https://img.shields.io/badge/License-MIT-purple?style=flat-square">
</p>

<br clear="left">

<a href="https://github.com/Svn8efx"><img align="left" src="icons/tabshift-credit.svg" width="340" height="40" alt="TabShift by Svn8efx"></a>

<br clear="left">

---

## 👀 What's TabShift? &nbsp;&nbsp; <a href="https://github.com/Svn8efx/tabshift/archive/refs/heads/main.zip"><img align="absmiddle" src="https://img.shields.io/badge/Download-Latest%20ZIP-36BCF7?style=for-the-badge&logo=github&logoColor=white" alt="Download latest ZIP"></a>

Ever visited a website that disables right-click, blocks text selection, or interferes with normal browser interactions?

Or a page that behaves differently depending on whether its tab is visible or focused?

**TabShift gives you control over these browser interactions.**

It's a lightweight Chrome extension with two independent control systems. Enable what you need, choose where it works, and keep the rest of your browsing experience untouched.

## ⚡ What can it do?

### Mouse Controls

Take back control of everyday browser interactions.

- Restore right-click and context menus.
- Re-enable text selection.
- Restore copy, cut and paste interactions.
- Handle common website scripts that block mouse and keyboard events.
- Work around certain CSS restrictions that prevent selection.
- Switching Mouse Controls on in the popup works straight away, without reloading the page, so nothing you typed is lost. (Switching them off, and Window Controls, reload the page.)
- **Force Paste** — on sites where Mouse Controls are on, right-click a text box (or the page) and choose Force Paste to paste into the box, even where the site blocks it. On other sites it stays out of your right-click menu.

### Window Controls

Customize the visibility and focus signals exposed to webpages.

- Manage Page Visibility API signals.
- Control visibility-change event handling.
- Customize blur, focus and mouseleave event behavior.
- Override certain focus-related checks.
- Configure individual policies for different websites.
- Ask Chrome not to unload the tab automatically (Memory Saver) while Window Controls are on. You can see it in `chrome://discards` ("Auto Discardable" column).

### Per-site controls

Not every website needs the same settings.

- Enable or disable Mouse Controls independently.
- Enable or disable Window Controls independently.
- Popup switches turn off again when you move to another site. Want a site to stay on? Save it in the options.
- Manage which websites TabShift applies to.
- Configure site-specific Window Controls policies.
- If a switch can't be changed, the popup shows a short error with what went wrong. On pages where TabShift can't run, it explains why.
- Copy the site name with one click (the small icon next to it in the popup).
- Two popup themes, Mono Dot-Matrix (the default) and Gold: click the logo to switch. Your choice is saved and stays until you change it again.

---

## 🖥️ Preview

<div align="center">
  <img src="docs/screenshots/popup-states.png" width="85%" alt="TabShift popup showing different control states">
  <p><i>Different states. Different levels of control.</i></p>
</div>

---

## 🚀 Installation

Watch the quick installation guide:

https://github.com/user-attachments/assets/0e83c4c2-210c-4a15-8a72-19e3ba4880a0

### Step 1 — Download

1. Open the repository.
2. Click the green **Code** button.
3. Select **Download ZIP**.
4. Extract the downloaded ZIP file.

### Step 2 — Load into Chrome

1. Open Google Chrome.
2. Visit `chrome://extensions`.
3. Enable **Developer mode** in the top-right corner.
4. Click **Load unpacked**.
5. Select the extracted folder that contains `manifest.json` (GitHub names it `TabShift-main`).

### Step 3 — You're in!

Pin TabShift to your toolbar, open a website, and click the extension icon.

Choose your controls and you're ready to go.

---

## 🎨 Understanding the status indicator

The toolbar icon gives you a quick look at what's enabled.

| Indicator | Meaning |
|:---:|---|
| 🔴 Red | Both controls are OFF |
| 🟡 Yellow | One control is ON |
| 🟢 Green | Both controls are ON |

The extension also uses small status labels:

- `M` — Mouse Controls
- `W` — Window Controls
- `MW` — Both enabled

No need to open the popup just to check your current state.

---

## 🧪 Try it yourself

TabShift includes a local playground to test common website restrictions.

You can run it locally:

```bash
python -m http.server 8000
```

Then open:

```text
http://localhost:8000/test/restrictions.html
```

Try the restricted interactions with TabShift disabled, then enable the controls and compare the results.

> 💡 Content scripts don't run on `file://` pages, so open the playground through the local server above.

---

## 🛠️ Built with

| Technology | Purpose |
|---|---|
| JavaScript | Core extension logic |
| HTML & CSS | Popup and options interface |
| Chrome Extensions API | Browser integration |
| Manifest V3 | Extension architecture |
| Chrome Storage API | Saving user preferences |
| Content Scripts | Website-level behavior |
| Offscreen API | Reading the clipboard for Force Paste |
| Python & Playwright | Automated testing in real Chromium |

---

## 📂 Project structure

```text
tabshift/
│
├── manifest.json
├── background.js
│
├── popup/
│   ├── popup.html
│   ├── popup.css
│   ├── popup.js
│   └── fonts/          (Lora Italic for the site name + its licence)
│
├── options/
│   ├── options.html
│   ├── options.css
│   └── options.js
│
├── offscreen/
│   ├── clipboard.html
│   └── clipboard.js
│
├── welcome/            (shown once after install: how to pin TabShift)
│   ├── welcome.html
│   └── welcome.css
│
├── src/
│   ├── mouse.js
│   ├── mouse-main.js
│   ├── window-active.js
│   ├── window-bridge.js
│   └── lib/
│       └── match.js
│
├── icons/
│
├── test/
│
├── tools/
│
├── docs/
│   └── screenshots/
│
├── LICENSE
└── README.md
```

---

## ⚠️ Good to know

- **Mouse Controls can confuse web apps** that handle copy, paste, selection or right-click themselves (Google Docs, Sheets, Notion, rich-text editors). Switch it on only where you need it.
- **Window Controls change what the page can see in the browser.** They can't hide anything from your operating system or a website's servers, and the browser still slows down background tabs.
- **Switching Mouse Controls on without a reload reaches the whole page**, including boxes embedded from other sites (for example a payment or sign-in box inside the page). After the next reload, only frames of the site you switched on are affected.
- **"Don't unload this tab" is a request, not a guarantee.** With Window Controls on, TabShift asks Chrome not to discard the tab *automatically*. It does not stop Chrome from freezing a long-hidden tab or slowing its timers, you can still unload it yourself, and it is not yet verified that Memory Saver (or Edge's sleeping tabs / Brave) always respects it. TabShift switches back only the tabs it changed itself. If you remove the extension, tabs that were open may keep the setting until you close them.
- TabShift doesn't run on `chrome://` pages, the Chrome Web Store or Chrome's PDF viewer.
- Please don't use it to get around proctored exams or monitoring you agreed to follow.

---

## 🔒 Privacy

Your browser settings should stay yours.

- No account or sign-up required.
- No analytics or tracking system.
- Settings are stored locally using Chrome Storage.
- No intentional transmission of your browsing data to an external server.

TabShift requests broad website access so it can apply its controls to websites you choose. Its scripts are registered for enabled sites rather than intentionally running on every website.

**About the clipboard:** Force Paste needs Chrome's clipboard permission, so Chrome shows the warning "Read data you copy and paste" when you install or update TabShift. The clipboard is read only at the moment you choose Force Paste, and only if the selected text box is one you can actually see (a page can't make TabShift paste into a hidden or off-screen box). The text goes straight into that text box and is never stored or sent anywhere.

Which site each open tab is on is remembered in memory only (so TabShift can turn things off when you leave a site) and is cleared when you close the browser.

---

## 🧰 Testing

The project includes static checks and automated Chromium testing.

| Test | Result |
|---|---:|
| Static checks | 35 passed |
| Chromium test cases | 161 passed |
| Failed tests | 0 |
| Skipped tests | 1 |

The skipped test is `chrome.runtime.reload()`, which isn't supported for command-line-loaded extensions in the headless Chromium test environment.

Run the tests yourself from the project root:

| python test/check_assets.py |
| python test/e2e_chromium.py |

---

## 📜 License

TabShift's own code and artwork are released under the [MIT License](LICENSE).

The popup shows the site name in **Lora Italic** by The Lora Project Authors, included in `popup/fonts/` under the [SIL Open Font License 1.1](popup/fonts/OFL.txt).

TabShift does not contain code copied from other extensions. It re-implements behaviour described in the public listings of [Allow Right Click](https://webextension.org/listing/allow-right-click.html) and [Always Active Window](https://webextension.org/listing/always-active.html) (both MPL 2.0). Those names belong to their authors, and TabShift is not affiliated with or endorsed by them. If you ever copy files from those projects into this one, those files must keep their MPL 2.0 headers.

---

## 💡 Why I built this

I wanted to understand how websites interact with browser events, how content scripts work, and how Chrome extensions can modify page behavior.

Instead of making another basic to-do app, I decided to build something I could actually use and learn from.

TabShift became a way to explore:

- Browser APIs and event handling.
- JavaScript execution contexts.
- Content script injection.
- Chrome extension architecture.
- Per-site configuration and state management.
- Automated browser testing.

A small project, but a lot going on under the hood.

---

<div align="center">

  <h3>Take control of your browsing experience.</h3>

  <p><b>TabShift — Your browser. Your controls.</b></p>

  <p>
    If you find this project interesting, consider giving it a ⭐
  </p>


</div>
