/* Small, dependency-free chat client for the bridge.
   Everything the browser keeps is local: the bearer token (if any) and the
   visible transcript.  Nothing is sent anywhere except this gateway. */
(() => {
  'use strict';

  const STRINGS = {
    ar: {
      title: 'جسر تيليجرام',
      connecting: 'جارٍ الاتصال…',
      online: 'متصل',
      offline: 'غير متصل',
      demo: 'وضع تجريبي',
      newChat: 'محادثة جديدة',
      settings: 'الإعدادات',
      emptyTitle: 'ابدأ المحادثة',
      emptyBody: 'اكتب رسالة وسيتم إرسالها إلى بوت تيليجرام، ثم يعود الرد هنا.',
      placeholder: 'اكتب رسالتك…',
      copy: 'نسخ',
      copied: 'تم النسخ',
      install: 'تثبيت',
      installHint: 'أضف التطبيق إلى الشاشة الرئيسية',
      tokenLabel: 'رمز الوصول (إن كان مطلوبًا)',
      tokenHint: 'يُحفظ في هذا المتصفح فقط. اتركه فارغًا إذا لم تضع TG_TOKEN.',
      showToken: 'أظهر الرمز',
      save: 'حفظ',
      cancel: 'إلغاء',
      sendFailed: 'لم يصل الرد',
      busy: 'هناك طلب آخر في الطريق. جرّب بعد لحظات.',
      unauthorized: 'الرمز غير صحيح أو ناقص.',
      offlineError: 'لا يوجد اتصال بالشبكة.',
      confirmClear: 'مسح المحادثة من هذا الجهاز؟ (سجل البوت في تيليجرام لا يتأثر)',
    },
    en: {
      title: 'Telegram Bridge',
      connecting: 'Connecting…',
      online: 'Online',
      offline: 'Offline',
      demo: 'Demo mode',
      newChat: 'New chat',
      settings: 'Settings',
      emptyTitle: 'Start the conversation',
      emptyBody: 'Type a message. It goes to your Telegram bot, and the reply comes back here.',
      placeholder: 'Write a message…',
      copy: 'Copy',
      copied: 'Copied',
      install: 'Install',
      installHint: 'Add the app to your home screen',
      tokenLabel: 'Access token (if required)',
      tokenHint: 'Stored in this browser only. Leave empty if TG_TOKEN is not set.',
      showToken: 'Show token',
      save: 'Save',
      cancel: 'Cancel',
      sendFailed: 'No reply',
      busy: 'Another request is still in flight. Try again in a moment.',
      unauthorized: 'The token is missing or wrong.',
      offlineError: 'No network connection.',
      confirmClear: 'Clear this conversation on this device? (The bot history on Telegram stays.)',
    },
  };

  const KEY_TOKEN = 'tgb.token';
  const KEY_LOG = 'tgb.log';
  const KEY_LANG = 'tgb.lang';
  const MAX_KEPT = 80;

  const el = {
    thread: document.getElementById('thread'),
    empty: document.getElementById('empty'),
    form: document.getElementById('composer'),
    input: document.getElementById('input'),
    send: document.getElementById('send'),
    statusText: document.getElementById('statusText'),
    dot: document.getElementById('dot'),
    langBtn: document.getElementById('langBtn'),
    newBtn: document.getElementById('newBtn'),
    settingsBtn: document.getElementById('settingsBtn'),
    settings: document.getElementById('settings'),
    token: document.getElementById('token'),
    tokenVisible: document.getElementById('tokenVisible'),
    saveSettings: document.getElementById('saveSettings'),
    meta: document.getElementById('meta'),
    banner: document.getElementById('installBanner'),
    installBtn: document.getElementById('installBtn'),
    installClose: document.getElementById('installClose'),
    template: document.getElementById('bubbleTemplate'),
  };

  const state = {
    lang: localStorage.getItem(KEY_LANG) || ((navigator.language || 'en').startsWith('ar') ? 'ar' : 'en'),
    token: localStorage.getItem(KEY_TOKEN) || '',
    authRequired: false,
    busy: false,
    log: [],
    installEvent: null,
  };

  const t = (key) => (STRINGS[state.lang] && STRINGS[state.lang][key]) || STRINGS.en[key] || key;

  function applyLanguage() {
    document.documentElement.lang = state.lang;
    document.documentElement.dir = state.lang === 'ar' ? 'rtl' : 'ltr';
    el.langBtn.textContent = state.lang === 'ar' ? 'EN' : 'ع';
    document.querySelectorAll('[data-i18n]').forEach((node) => {
      const key = node.getAttribute('data-i18n');
      if (key) node.textContent = t(key);
    });
    document.querySelectorAll('[data-i18n-placeholder]').forEach((node) => {
      node.setAttribute('placeholder', t(node.getAttribute('data-i18n-placeholder')));
    });
    document.title = t('title');
    render();
  }

  function saveLog() {
    state.log = state.log.slice(-MAX_KEPT);
    try { localStorage.setItem(KEY_LOG, JSON.stringify(state.log)); } catch (_) { /* private mode */ }
  }

  function loadLog() {
    try {
      const raw = localStorage.getItem(KEY_LOG);
      const parsed = raw ? JSON.parse(raw) : [];
      state.log = Array.isArray(parsed) ? parsed.filter((m) => m && typeof m.text === 'string') : [];
    } catch (_) { state.log = []; }
  }

  function render() {
    el.thread.querySelectorAll('.bubble').forEach((node) => node.remove());
    el.empty.hidden = state.log.length > 0;
    state.log.forEach((message) => el.thread.appendChild(buildBubble(message)));
    scrollDown();
  }

  function buildBubble(message) {
    const node = el.template.content.firstElementChild.cloneNode(true);
    node.classList.add(message.role === 'user' ? 'me' : 'bot');
    if (message.error) node.classList.add('error');
    const text = node.querySelector('.text');
    text.setAttribute('dir', 'auto');  // Arabic stays RTL, English stays LTR
    text.textContent = message.text;
    const copy = node.querySelector('.copy');
    copy.textContent = t('copy');
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(message.text);
        copy.textContent = t('copied');
        setTimeout(() => { copy.textContent = t('copy'); }, 1200);
      } catch (_) { /* clipboard blocked */ }
    });
    return node;
  }

  function scrollDown() {
    requestAnimationFrame(() => { el.thread.scrollTop = el.thread.scrollHeight; });
  }

  function showTyping() {
    const node = document.createElement('article');
    node.className = 'bubble bot typing-bubble';
    node.innerHTML = '<div class="typing"><span></span><span></span><span></span></div>';
    el.thread.appendChild(node);
    el.empty.hidden = true;
    scrollDown();
    return node;
  }

  function setStatus(kind, label) {
    el.dot.className = `dot ${kind}`;
    el.statusText.textContent = label;
  }

  async function refreshStatus() {
    try {
      const response = await fetch('/api/status', { headers: { accept: 'application/json' } });
      if (!response.ok) throw new Error(String(response.status));
      const info = await response.json();
      state.authRequired = Boolean(info.auth_required);
      const label = info.demo ? t('demo') : (info.connected ? t('online') : t('offline'));
      setStatus(info.connected || info.demo ? 'ok' : 'off', label);
      el.meta.textContent = `${info.bot || ''} · ${info.model || ''}`.trim();
    } catch (_) {
      setStatus('off', t('offline'));
    }
  }

  function push(role, text, extra) {
    state.log.push({ role, text, ...extra });
    saveLog();
    render();
  }

  function removeTyping(node) { if (node && node.parentNode) node.parentNode.removeChild(node); }

  async function send() {
    const text = el.input.value.trim();
    if (!text || state.busy) return;
    state.busy = true;
    el.send.disabled = true;
    el.input.value = '';
    autosize();
    push('user', text);
    const typing = showTyping();

    const headers = { 'content-type': 'application/json' };
    if (state.token) headers.authorization = `Bearer ${state.token}`;

    try {
      if (!navigator.onLine) throw new Error('offline');
      const response = await fetch('/api/chat', { method: 'POST', headers, body: JSON.stringify({ message: text }) });
      removeTyping(typing);
      if (response.status === 401) {
        openSettings(t('unauthorized'));
        push('bot', t('unauthorized'), { error: true });
        return;
      }
      if (response.status === 429) { push('bot', t('busy'), { error: true }); return; }
      const data = await response.json().catch(() => null);
      if (!response.ok || !data || typeof data.reply !== 'string') {
        const detail = data && data.error && data.error.message ? data.error.message : `HTTP ${response.status}`;
        push('bot', `${t('sendFailed')}: ${detail}`, { error: true });
        return;
      }
      push('bot', data.reply);
    } catch (error) {
      removeTyping(typing);
      push('bot', error && error.message === 'offline' ? t('offlineError') : `${t('sendFailed')}: ${error.message}`, { error: true });
    } finally {
      state.busy = false;
      el.send.disabled = false;
      refreshStatus();
    }
  }

  function autosize() {
    el.input.style.height = 'auto';
    el.input.style.height = `${Math.min(el.input.scrollHeight, 160)}px`;
  }

  function openSettings(note) {
    el.token.value = state.token;
    el.token.type = 'password';
    el.tokenVisible.checked = false;
    if (note) el.meta.textContent = note;
    if (typeof el.settings.showModal === 'function') el.settings.showModal();
  }

  el.form.addEventListener('submit', (event) => { event.preventDefault(); send(); });
  el.input.addEventListener('input', autosize);
  el.input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      send();
    }
  });
  el.langBtn.addEventListener('click', () => {
    state.lang = state.lang === 'ar' ? 'en' : 'ar';
    localStorage.setItem(KEY_LANG, state.lang);
    applyLanguage();
    refreshStatus();
  });
  el.newBtn.addEventListener('click', () => {
    if (state.log.length && !confirm(t('confirmClear'))) return;
    state.log = [];
    saveLog();
    render();
    el.input.focus();
  });
  el.settingsBtn.addEventListener('click', () => openSettings(''));
  el.tokenVisible.addEventListener('change', () => { el.token.type = el.tokenVisible.checked ? 'text' : 'password'; });
  el.settings.addEventListener('close', () => {
    if (el.settings.returnValue !== 'save') return;
    state.token = el.token.value.trim();
    if (state.token) localStorage.setItem(KEY_TOKEN, state.token);
    else localStorage.removeItem(KEY_TOKEN);
    refreshStatus();
  });
  el.installClose.addEventListener('click', () => { el.banner.hidden = true; });
  el.installBtn.addEventListener('click', async () => {
    if (!state.installEvent) return;
    state.installEvent.prompt();
    await state.installEvent.userChoice.catch(() => null);
    state.installEvent = null;
    el.banner.hidden = true;
  });
  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    state.installEvent = event;
    el.banner.hidden = false;
  });
  window.addEventListener('online', refreshStatus);
  window.addEventListener('offline', () => setStatus('off', t('offline')));

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/sw.js').catch(() => { /* http on a LAN ip cannot register */ });
    });
  }

  loadLog();
  applyLanguage();
  refreshStatus();
  setInterval(refreshStatus, 30000);
})();
