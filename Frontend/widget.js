/*
  Pac AI chat button for the Pacific Global website.

  Add this line before </body>, with the real address of the chat:
  <script src="https://YOUR-CHAT-ADDRESS/widget.js" defer></script>
*/
(() => {
  'use strict';

  const script = document.currentScript;
  if (!script || document.getElementById('pac-ai-button')) return;

  const chatAddress = new URL('/chat-ui', script.src).href;

  const button = document.createElement('button');
  button.id = 'pac-ai-button';
  button.type = 'button';
  button.textContent = 'Ask Pac AI';
  button.setAttribute('aria-expanded', 'false');
  button.style.cssText =
    'position:fixed;right:16px;bottom:16px;z-index:2147483646;' +
    'height:48px;padding:0 20px;border:0;border-radius:6px;' +
    'background:#0b5d4e;color:#fff;font:600 16px/1 system-ui,sans-serif;' +
    'cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.25)';

  let frame = null;

  function placeFrame() {
    if (!frame) return;
    const small = window.innerWidth < 520;
    frame.style.left = small ? '0' : 'auto';
    frame.style.right = small ? '0' : '16px';
    frame.style.width = small ? '100%' : '400px';
    frame.style.height = small
      ? 'calc(100% - 76px)'
      : 'min(620px, calc(100% - 92px))';
    frame.style.top = small ? '0' : 'auto';
    frame.style.bottom = small ? 'auto' : '76px';
  }

  button.addEventListener('click', () => {
    // The chat is loaded only when somebody opens it
    if (!frame) {
      frame = document.createElement('iframe');
      frame.src = chatAddress;
      frame.title = 'Pac AI chat';
      frame.allow = 'clipboard-write';
      frame.style.cssText =
        'position:fixed;z-index:2147483646;border:1px solid #c9c9c4;' +
        'border-radius:6px;background:#fff;box-sizing:border-box';
      frame.hidden = true;
      placeFrame();
      document.body.append(frame);
    }

    const open = frame.hidden;
    frame.hidden = !open;
    frame.style.display = open ? 'block' : 'none';
    button.textContent = open ? 'Close chat' : 'Ask Pac AI';
    button.setAttribute('aria-expanded', String(open));
  });

  window.addEventListener('resize', placeFrame);
  document.body.append(button);
})();
