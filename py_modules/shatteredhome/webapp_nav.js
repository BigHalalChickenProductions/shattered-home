// Shattered Home web apps: TV-style controller navigation inside a website opened as an app.
// Injected by the plugin's backend into Chrome (debugging port, web-app profile only) on every page load.
(() => {
  if (window.__shNav || window.top !== window) return;
  window.__shNav = true;

  // Sites with a TV interface of their own (built for a remote): send them real arrow keys, Enter and Escape.
  const tvSite = () => /(^|\.)youtube\.com$/.test(location.hostname) && location.pathname.startsWith('/tv');

  const FOCUS = '__sh-focus';
  const SELECTOR = [
    'a[href]', 'button', 'input:not([type=hidden])', 'select', 'textarea', 'summary', 'video',
    '[role=button]', '[role=link]', '[role=tab]', '[role=menuitem]', '[role=option]', '[role=checkbox]',
    '[role=switch]', '[role=slider]', '[onclick]', '[tabindex]:not([tabindex="-1"])', '[contenteditable=true]',
  ].join(',');

  // ---- the "go to" bar (View button): search or type an address, with Steam's on-screen keyboard ----
  const goTo = () => {
    addStyle();
    let bar = document.getElementById('__sh-goto');
    if (bar) { closeGoTo(); return; }
    bar = document.createElement('div');
    bar.id = '__sh-goto';
    bar.innerHTML = '<input type="text" autocomplete="off" spellcheck="false" placeholder="Search Google or type a web address">';
    (document.body || document.documentElement).appendChild(bar);
    const input = bar.querySelector('input');
    input.value = location.href;
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        const text = input.value.trim();
        if (!text) return;
        const looksLikeUrl = /^[a-z]+:\/\//i.test(text) || (/^[^\s]+\.[a-z]{2,}(\/.*)?$/i.test(text) && !text.includes(' '));
        location.href = looksLikeUrl ? (/^[a-z]+:\/\//i.test(text) ? text : 'https://' + text) : 'https://www.google.com/search?q=' + encodeURIComponent(text);
      } else if (e.key === 'Escape') {
        e.preventDefault();
        closeGoTo();
      }
    });
    input.focus();
    input.select();
    if (current) current.classList.remove(FOCUS);
    current = input;
    if (typeof window.__shKey === 'function') window.__shKey('KEYBOARD');
  };
  const closeGoTo = () => {
    const bar = document.getElementById('__sh-goto');
    if (!bar) return false;
    bar.remove();
    current = null;
    return true;
  };

  const css = `
.${FOCUS} { outline: 3px solid #fff !important; outline-offset: 3px !important; border-radius: 8px;
  box-shadow: 0 0 0 7px rgba(0, 0, 0, 0.45) !important; transition: outline-offset 120ms ease; }
#__sh-goto { position: fixed; left: 50%; top: 24px; transform: translateX(-50%); width: min(760px, 86vw); z-index: 2147483647;
  padding: 8px; border-radius: 999px; background: rgba(12, 16, 24, 0.92); border: 1px solid rgba(255, 255, 255, 0.16);
  box-shadow: 0 16px 40px -12px rgba(0, 0, 0, 0.8); }
#__sh-goto input { width: 100%; box-sizing: border-box; padding: 12px 20px; border-radius: 999px; border: 0; outline: 0;
  background: rgba(255, 255, 255, 0.08); color: #fff; font: 500 18px/1.2 system-ui, sans-serif; }`;
  const addStyle = () => {
    if (document.getElementById('__sh-style')) return;
    const s = document.createElement('style');
    s.id = '__sh-style';
    s.textContent = css;
    (document.head || document.documentElement).appendChild(s);
  };

  // A trusted key press through the plugin (Chrome DevTools binding); a synthetic one if that is not there.
  const KEYS = { ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Enter: 13, Escape: 27, Backspace: 8 };
  const press = (key) => {
    if (typeof window.__shKey === 'function') {
      window.__shKey(key);
      return;
    }
    const target = document.activeElement || document.body;
    for (const type of ['keydown', 'keyup'])
      target.dispatchEvent(new KeyboardEvent(type, { key, code: key, keyCode: KEYS[key], which: KEYS[key], bubbles: true, cancelable: true }));
  };

  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) return false;
    if (r.bottom < -2 * innerHeight || r.top > 3 * innerHeight) return false;
    const st = getComputedStyle(el);
    if (st.visibility === 'hidden' || st.display === 'none' || Number(st.opacity) < 0.05) return false;
    if (el.disabled || el.getAttribute('aria-hidden') === 'true') return false;
    return true;
  };
  const candidates = () => [...document.querySelectorAll(SELECTOR)].filter(visible)
    // a link holding a button counts once: keep the innermost
    .filter((el, _, all) => !all.some((o) => o !== el && el.contains(o) && o.getBoundingClientRect().width > el.getBoundingClientRect().width * 0.8));

  let current = null;
  const setCurrent = (el) => {
    if (current && current !== el) current.classList.remove(FOCUS);
    current = el;
    if (!el) return;
    addStyle();
    el.classList.add(FOCUS);
    try { el.focus({ preventScroll: true }); } catch { /* not focusable */ }
    const r = el.getBoundingClientRect();
    if (r.top < 60 || r.bottom > innerHeight - 60 || r.left < 0 || r.right > innerWidth)
      el.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'smooth' });
  };

  const centre = (r) => ({ x: r.left + r.width / 2, y: r.top + r.height / 2 });
  const move = (dir) => {
    const list = candidates();
    if (!list.length) return scroll(dir === 'up' ? -0.6 : dir === 'down' ? 0.6 : 0);
    if (!current || !current.isConnected || !visible(current)) {
      // start at the element nearest the top-left of what is on screen
      const onScreen = list.filter((el) => { const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; });
      const pool = onScreen.length ? onScreen : list;
      pool.sort((a, b) => { const p = a.getBoundingClientRect(), q = b.getBoundingClientRect(); return (p.top - q.top) || (p.left - q.left); });
      return setCurrent(pool[0]);
    }
    const from = current.getBoundingClientRect();
    const a = centre(from);
    let best = null, bestScore = Infinity;
    for (const el of list) {
      if (el === current || current.contains(el) || el.contains(current)) continue;
      const r = el.getBoundingClientRect();
      const b = centre(r);
      const dx = b.x - a.x, dy = b.y - a.y;
      let main, side;
      if (dir === 'right') { if (r.left < from.right - 4 && dx < 8) continue; main = dx; side = Math.abs(dy); }
      else if (dir === 'left') { if (r.right > from.left + 4 && dx > -8) continue; main = -dx; side = Math.abs(dy); }
      else if (dir === 'down') { if (r.top < from.bottom - 4 && dy < 8) continue; main = dy; side = Math.abs(dx); }
      else { if (r.bottom > from.top + 4 && dy > -8) continue; main = -dy; side = Math.abs(dx); }
      if (main <= 0) continue;
      const score = main + side * 2.2;
      if (score < bestScore) { bestScore = score; best = el; }
    }
    // Far below or above (past a long text, say): scroll toward it first rather than jump.
    const far = best && (dir === 'up' || dir === 'down') && bestScore > innerHeight * 1.1;
    if (best && !far) setCurrent(best);
    else if (dir === 'up' || dir === 'down') scroll(dir === 'up' ? -0.6 : 0.6);
  };

  const scroll = (screens) => {
    if (!screens) return;
    const el = document.scrollingElement || document.documentElement;
    el.scrollBy({ top: screens * innerHeight, behavior: 'smooth' });
  };

  const mainVideo = () => {
    const vids = [...document.querySelectorAll('video')].filter((v) => v.getBoundingClientRect().width > 100);
    vids.sort((p, q) => (q.getBoundingClientRect().width * q.getBoundingClientRect().height) - (p.getBoundingClientRect().width * p.getBoundingClientRect().height));
    return vids.find((v) => !v.paused) || vids[0] || null;
  };

  const isText = (el) => el && (el.matches('input:not([type=button]):not([type=submit]):not([type=checkbox]):not([type=radio]), textarea, [contenteditable=true]'));

  const activate = () => {
    if (!current || !current.isConnected) return move('down');
    if (isText(current)) {
      current.focus();
      if (typeof window.__shKey === 'function') window.__shKey('KEYBOARD'); // Steam's on-screen keyboard
      return;
    }
    if (current.tagName === 'VIDEO') return playPause();
    // A real Enter presses links and buttons as a keyboard would; anything else (and without the plugin's keys) is clicked.
    const native = current.tagName === 'A' || current.tagName === 'BUTTON' || current.tagName === 'INPUT' || current.tagName === 'SUMMARY';
    if (native && typeof window.__shKey === 'function') press('Enter');
    else current.click();
  };

  const back = () => {
    if (closeGoTo()) return;
    if (document.fullscreenElement) return void document.exitFullscreen().catch(() => {});
    if (document.activeElement && isText(document.activeElement)) { document.activeElement.blur(); return; }
    const dialog = [...document.querySelectorAll('[role=dialog], [aria-modal=true], dialog[open]')].some(visible);
    if (dialog) return press('Escape');
    if (history.length > 1) history.back();
  };

  const playPause = () => {
    const v = mainVideo();
    if (!v) return;
    if (v.paused) v.play().catch(() => {}); else v.pause();
  };
  const seek = (s) => { const v = mainVideo(); if (v && Number.isFinite(v.duration)) v.currentTime = Math.max(0, Math.min(v.duration, v.currentTime + s)); };
  const fullscreen = () => {
    const v = mainVideo();
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else if (v) (v.closest('[class*=player], [id*=player]') || v).requestFullscreen?.().catch(() => {});
  };

  // ---- controller ----
  const A = 0, B = 1, X = 2, Y = 3, LB = 4, RB = 5, LT = 6, RT = 7, SELECT = 8, START = 9, UP = 12, DOWN = 13, LEFT = 14, RIGHT = 15;
  const held = new Map();
  const REPEAT_FIRST = 380, REPEAT_EVERY = 110;

  const directions = (pads) => {
    const d = { up: false, down: false, left: false, right: false };
    for (const p of pads) {
      const b = (i) => !!p.buttons[i]?.pressed;
      const ax = p.axes[0] || 0, ay = p.axes[1] || 0;
      d.up ||= b(UP) || ay < -0.6; d.down ||= b(DOWN) || ay > 0.6;
      d.left ||= b(LEFT) || ax < -0.6; d.right ||= b(RIGHT) || ax > 0.6;
    }
    return d;
  };

  const onButton = (name) => {
    const tv = tvSite();
    switch (name) {
      case 'up': case 'down': case 'left': case 'right':
        if (tv) press({ up: 'ArrowUp', down: 'ArrowDown', left: 'ArrowLeft', right: 'ArrowRight' }[name]);
        else move(name);
        break;
      case 'a': tv ? press('Enter') : activate(); break;
      case 'b': tv ? press('Escape') : back(); break;
      case 'x': playPause(); break;
      case 'y': fullscreen(); break;
      case 'lb': seek(-10); break;
      case 'rb': seek(10); break;
      case 'lt': scroll(-0.8); break;
      case 'rt': scroll(0.8); break;
      case 'select': goTo(); break;
    }
  };

  const REPEATING = new Set(['up', 'down', 'left', 'right', 'lt', 'rt']);
  const tick = (now) => {
    const pads = [...(navigator.getGamepads?.() || [])].filter(Boolean);
    if (pads.length) {
      const d = directions(pads);
      const any = (i) => pads.some((p) => p.buttons[i]?.pressed);
      const state = {
        up: d.up, down: d.down, left: d.left, right: d.right,
        a: any(A), b: any(B), x: any(X), y: any(Y), lb: any(LB), rb: any(RB), lt: any(LT), rt: any(RT), start: any(START), select: any(SELECT),
      };
      for (const [name, on] of Object.entries(state)) {
        const since = held.get(name);
        if (on && since === undefined) { held.set(name, { at: now, next: now + REPEAT_FIRST }); onButton(name); }
        else if (on && REPEATING.has(name) && now >= since.next) { since.next = now + REPEAT_EVERY; onButton(name); }
        else if (!on && since !== undefined) held.delete(name);
      }
      // right stick: smooth scrolling
      for (const p of pads) {
        const ry = p.axes[3] || 0;
        if (Math.abs(ry) > 0.2) (document.scrollingElement || document.documentElement).scrollBy(0, ry * 22);
      }
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);

  // a mouse or touch takes over from the highlight; the controller brings it back
  addEventListener('pointerdown', () => { if (current) current.classList.remove(FOCUS); current = null; }, true);

  // ---- touch ----
  // Shattered Home asks gamescope to send the Deck screen's touches through as real touches (taps, swipes, pinch zoom:
  // Chrome handles them as on a phone). Where the screen still arrives as a mouse (gamescope's default), a drag with
  // the button down scrolls the page or panel under it like a finger, instead of selecting text; a tap still clicks.
  // The trackpad's mouse and the sticks stay as they are.
  let realTouch = false;
  addEventListener('touchstart', () => { realTouch = true; }, { capture: true, passive: true });
  const scrollable = (el) => {
    for (let n = el; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
      const s = getComputedStyle(n);
      const y = /(auto|scroll|overlay)/.test(s.overflowY) && n.scrollHeight > n.clientHeight + 1;
      const x = /(auto|scroll|overlay)/.test(s.overflowX) && n.scrollWidth > n.clientWidth + 1;
      if (x || y) return n;
    }
    return document.scrollingElement || document.documentElement;
  };
  let drag = null;
  let swallowClick = false;
  addEventListener('mousedown', (e) => {
    if (realTouch || e.button !== 0 || tvSite()) return;
    if (e.target.closest?.('input, textarea, select, [contenteditable=true], [contenteditable=""], video, [role=slider], [draggable=true]')) return;
    drag = { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, moved: false, el: scrollable(e.target), t: performance.now(), vx: 0, vy: 0 };
  }, true);
  addEventListener('mousemove', (e) => {
    if (!drag) return;
    if (!(e.buttons & 1)) { drag = null; return; }
    if (!drag.moved && Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) < 10) return;
    drag.moved = true;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y, now = performance.now(), dt = Math.max(1, now - drag.t);
    drag.el.scrollBy(-dx, -dy);
    drag.vx = -dx / dt; drag.vy = -dy / dt;
    drag.x = e.clientX; drag.y = e.clientY; drag.t = now;
    e.preventDefault();
    getSelection?.()?.removeAllRanges?.();
  }, true);
  addEventListener('mouseup', () => {
    if (!drag) return;
    if (drag.moved) {
      swallowClick = true;
      setTimeout(() => { swallowClick = false; }, 0);
      // a flick keeps going for a moment, slowing down
      let { vx, vy } = drag;
      const el = drag.el;
      const glide = () => {
        if (Math.abs(vx) < 0.02 && Math.abs(vy) < 0.02) return;
        el.scrollBy(vx * 16, vy * 16);
        vx *= 0.94; vy *= 0.94;
        requestAnimationFrame(glide);
      };
      requestAnimationFrame(glide);
    }
    drag = null;
  }, true);
  addEventListener('click', (e) => { if (swallowClick) { e.preventDefault(); e.stopPropagation(); swallowClick = false; } }, true);
  addEventListener('dragstart', (e) => { if (drag) e.preventDefault(); }, true);

  // Touching (or clicking) a search box or any text box brings up Steam's on-screen keyboard, as A does.
  const TYPING = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=button]):not([type=submit]):not([type=range]):not([type=color]):not([type=file]), textarea, [contenteditable=true], [contenteditable=""]';
  let keyboardAt = -Infinity;
  const keyboardFor = (e) => {
    const box = e.target?.closest?.(TYPING);
    if (!box || box.disabled || box.readOnly) return;
    const now = performance.now();
    if (now - keyboardAt < 800) return;
    keyboardAt = now;
    setTimeout(() => { if (typeof window.__shKey === 'function') window.__shKey('KEYBOARD'); }, 60);
  };
  addEventListener('touchend', keyboardFor, { capture: true, passive: true });
  addEventListener('click', (e) => { if (!swallowClick) keyboardFor(e); }, true);
})();
