const SHELL_CACHE = 'app-shell-v55';
const API_CACHE = 'app-api-v2';
const PHOTOS_CACHE = 'app-photos-v1';

const ACTIVE_CACHES = [SHELL_CACHE, API_CACHE, PHOTOS_CACHE];

const APP_SHELL_URLS = [
  '/styles.css',
  '/styles/base.css',
  '/styles/components.css',
  '/styles/modals.css',
  '/styles/responsive.css',
  '/styles/reports.css',
  '/i18n.js',
  '/js/tab_init.js',
  '/js/state.js',
  '/js/api.js',
  '/js/utils.js',
  '/js/photos.js',
  '/js/qrcode.js',
  '/js/barcode.js',
  '/js/calendar.js',
  '/js/ldraw_3d.js',
  '/js/views/summary.js',
  '/js/views/inventory.js',
  '/js/views/tracking.js',
  '/js/views/reports.js',
  '/js/views/settings.js',
  '/js/views/auth.js',
  '/js/modals/records.js',
  '/js/modals/actions.js',
  '/js/modals/labels.js',
  '/js/modals/ldraw.js',
  '/js/main.js',
  '/locales/tr.json',
  '/locales/en.json',
  '/manifest.webmanifest',
  '/icons/icon.svg',
  '/icons/icon-192.png',
  '/icons/icon-512.png',
];

const OFFLINE_MESSAGES = {
  tr: {
    mutation: 'Çevrimdışı moddasınız. Değişiklik yapmak için internet bağlantısı gerekir.',
    noCache: 'Çevrimdışı moddasınız ve önbellekte veri bulunamadı.',
    offlinePlain: 'Çevrimdışı',
  },
  en: {
    mutation: 'You are offline. An internet connection is required to make changes.',
    noCache: 'You are offline and no cached data is available.',
    offlinePlain: 'Offline',
  },
};

function detectRequestLang(request) {
  try {
    const url = new URL(request.url);
    const queryLang = (url.searchParams.get('lang') || '').trim().toLowerCase();
    if (queryLang === 'en' || queryLang.startsWith('en-')) {
      return 'en';
    }
    if (queryLang === 'tr' || queryLang.startsWith('tr-')) {
      return 'tr';
    }
  } catch (_err) {
    // Ignore URL parse errors and fall back to Accept-Language.
  }

  const acceptLanguage = (request.headers.get('Accept-Language') || '').toLowerCase();
  if (acceptLanguage) {
    const primary = acceptLanguage.split(',')[0].trim();
    if (primary.startsWith('en')) {
      return 'en';
    }
    if (primary.startsWith('tr')) {
      return 'tr';
    }
  }
  return 'en';
}

function buildApiCacheKey(request, lang) {
  const cacheUrl = new URL(request.url);
  cacheUrl.searchParams.set('__sw_lang', lang);
  return new Request(cacheUrl.toString(), { method: 'GET' });
}

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(APP_SHELL_URLS))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => !ACTIVE_CACHES.includes(key))
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

function jsonErrorResponse(payload, status = 503) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
    },
  });
}

async function handleNonGetRequest(request) {
  try {
    return await fetch(request);
  } catch (_err) {
    const lang = detectRequestLang(request);
    return jsonErrorResponse(
      {
        error: OFFLINE_MESSAGES[lang].mutation,
        error_code: 'OFFLINE_MUTATION',
      },
      503
    );
  }
}

async function handlePhotoCacheFirst(request) {
  const cache = await caches.open(PHOTOS_CACHE);
  const cached = await cache.match(request);
  if (cached) {
    return cached;
  }
  const response = await fetch(request);
  if (response && response.ok) {
    cache.put(request, response.clone());
  }
  return response;
}

async function handleApiNetworkFirst(request) {
  const cache = await caches.open(API_CACHE);
  const lang = detectRequestLang(request);
  const cacheKey = buildApiCacheKey(request, lang);

  try {
    const response = await fetch(request);
    if (response && response.ok) {
      cache.put(cacheKey, response.clone());
    }
    return response;
  } catch (_err) {
    const cached = await cache.match(cacheKey);
    if (cached) {
      return cached;
    }
    return jsonErrorResponse(
      {
        error: OFFLINE_MESSAGES[lang].noCache,
        error_code: 'OFFLINE_NO_CACHE',
      },
      503
    );
  }
}

function isHtmlShellRequest(request, url) {
  return (
    request.mode === 'navigate' ||
    url.pathname === '/' ||
    url.pathname === '/index.html'
  );
}

async function handleStaticNetworkFirst(request) {
  const cache = await caches.open(SHELL_CACHE);
  const url = new URL(request.url);
  const isHtmlRequest = isHtmlShellRequest(request, url);

  try {
    const response = await fetch(request);
    const contentType = (response?.headers?.get('Content-Type') || '').toLowerCase();
    if (response && response.ok && !isHtmlRequest && !contentType.includes('text/html')) {
      cache.put(request, response.clone());
    }
    return response;
  } catch (_err) {
    if (!isHtmlRequest) {
      const cached = await cache.match(request);
      if (cached) {
        return cached;
      }
    }

    const lang = detectRequestLang(request);
    if (request.mode === 'navigate') {
      const fallback = (await cache.match('/index.html')) || (await cache.match('/'));
      if (fallback) {
        return fallback;
      }
      return new Response(
        `<!doctype html><html><head><meta charset="utf-8"><title>${OFFLINE_MESSAGES[lang].offlinePlain}</title></head><body><h1>${OFFLINE_MESSAGES[lang].offlinePlain}</h1><p>${OFFLINE_MESSAGES[lang].noCache}</p></body></html>`,
        {
          status: 503,
          headers: { 'Content-Type': 'text/html; charset=utf-8' },
        }
      );
    }

    return new Response(OFFLINE_MESSAGES[lang].offlinePlain, {
      status: 503,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }
}

self.addEventListener('message', (event) => {
  if (event?.data?.type === 'PURGE_AUTH_CACHES') {
    event.waitUntil(
      caches.keys().then((keys) =>
        Promise.all(
          keys
            .filter(
              (key) =>
                key.includes('-api-') ||
                key.startsWith('app-photos-') ||
                key.startsWith('app-shell-')
            )
            .map((key) => caches.delete(key))
        )
      )
    );
  }
});

self.addEventListener('fetch', (event) => {
  const { request } = event;
  const url = new URL(request.url);

  if (url.origin !== self.location.origin) {
    return;
  }

  if (request.method !== 'GET') {
    event.respondWith(handleNonGetRequest(request));
    return;
  }

  if (
    url.pathname.startsWith('/api/export/') ||
    url.pathname.startsWith('/api/ldraw/') ||
    url.pathname.startsWith('/api/templates/') ||
    url.pathname.startsWith('/api/integrations/') ||
    url.pathname.startsWith('/api/auth/') ||
    url.pathname === '/api/warehouses' ||
    url.pathname.startsWith('/api/warehouses/') ||
    url.pathname === '/api/locations' ||
    url.pathname.startsWith('/api/locations/') ||
    url.pathname === '/api/admin' ||
    url.pathname.startsWith('/api/admin/') ||
    url.pathname === '/api/portfolio' ||
    url.pathname.startsWith('/api/currency/') ||
    url.pathname.startsWith('/api/reports/')
  ) {
    return;
  }

  if (url.pathname.startsWith('/api/photos/')) {
    event.respondWith(handlePhotoCacheFirst(request));
    return;
  }

  if (url.pathname.startsWith('/api/')) {
    event.respondWith(handleApiNetworkFirst(request));
    return;
  }

  event.respondWith(handleStaticNetworkFirst(request));
});
