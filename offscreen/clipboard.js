/**
 * clipboard.js  (hidden offscreen page, opened only while "Force Paste" runs)
 *
 * A service worker has no document, so it cannot read the clipboard itself.
 * This page pastes the clipboard into a hidden text box and sends the text back.
 * It never stores or sends the text anywhere else.
 */
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (sender.id !== chrome.runtime.id || !message || message.target !== 'offscreen' || message.cmd !== 'read-clipboard') {
    return false;
  }
  const box = document.getElementById('box');
  box.value = '';
  box.focus();
  const ok = document.execCommand('paste');
  sendResponse({ ok, text: box.value });
  box.value = '';
  return false;
});
