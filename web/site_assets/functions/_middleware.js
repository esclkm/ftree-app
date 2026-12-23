// Вход на сайт (Cloudflare Pages): у каждого человека своё имя и пароль. Срабатывает до любой страницы, картинки и файла.
// Пароли в код не пишем — это секреты проекта в Cloudflare (Workers & Pages → <проект: [site] project в ftree.toml> → Settings → Variables and Secrets):
//   USER_<ИМЯ> — пароль этого человека, например USER_MARIA для имени «maria» (имя без учёта регистра);
//   SITE_PASSWORD — пароль владельца; его имя — [site] owner_login в ftree.toml (нет — у сайта только USER_<ИМЯ>).
// Добавить человека:  npx wrangler pages secret put USER_ИМЯ --project-name <проект>  → и выложить сайт заново.
// Браузер запоминает вход до закрытия.
//
// ВТОРОЙ ВХОД — через Google (решено 23.12.2026), страница /login. Почта, которую подтвердил Google, ищется в списке LINKED: он
// собран из карточек (строка «Вход через Google» в «Контактах (не публикуются)»), и в нём не почты, а их отпечатки. Нашлась —
// человек свой: видит всё закрытое, и профили в соцсетях (SOCIAL_FILES) тоже. Не нашлась — он обычный посетитель. Список
// сверяется на каждый запрос: убрали строку из карточки и выложили сайт — доступа нет. Секреты проекта:
//   GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET — из Google Cloud (OAuth client, Web application);
//   SESSION_SECRET — своя случайная строка от 32 знаков, ею подписан вход; сменить её — значит выйдут все.
// Нет хотя бы одного или адрес сайта не из списка ORIGINS — входа через Google нет, остальное работает как без него.
// Кто что видит: пароль — PRIVATE_FILES; привязанная почта и пароль владельца — ещё и SOCIAL_FILES.
//
// ЗАМЕТКИ РОДНИ → issue в закрытом репозитории дерева ([tree] repo в ftree.toml), адрес /api/notes, код — _notes.js рядом.
// Отправляет любой, чью почту подтвердил Google, — и непривязанный тоже; одного пароля мало. Почта лежит у человека в
// зашифрованной метке SENDER: она даёт только отправку, закрытого не открывает. Одна отправка в 15 минут на аккаунт. Нужны:
//   вход через Google (три секрета выше);
//   GITHUB_ISSUES_TOKEN — ключ GitHub (fine-grained): только репозиторий дерева, только Issues: Read and write;
//   NOTES_DB — привязка базы Cloudflare D1 (не секрет): в ней счёт отправок.
// Нет хотя бы одного — кнопок отправки на сайте нет. Как завести всё это по шагам — web/README.md, «Заметки родни в GitHub».
//
// ВРЕМЕННО ОТКРЫТО: пожилой родне трудно вводить имя и пароль, поэтому посетители из стран OPEN_COUNTRIES входят без
// пароля — до даты OPEN_UNTIL включительно. После неё пароль снова спрашивается у всех, сам, без правок.
// Дата и страны — настройки дерева (ftree.toml, [site] open_until и open_countries); выгрузка кладёт их в site.json, сборщик вписывает сюда при
// сборке. Не вписал (пусто) — сайт закрыт паролем для всех. Закрыть раньше — open_until = '' и выложить сайт. Сколько
// осталось, пишет сводка в начале сессии (sync.py status). Тот же список стран — у зеркала (rodo site mirror
// читает его оттуда же).
// Даже при открытом входе пароль нужен: поисковым роботам и файлам из PRIVATE_FILES (PDF с почтами, телефонами и номерами
// домов — PDF не почистить, как страницы; сканы документов живых — свидетельства, паспорта, аттестаты; видео; список — из
// site.json выгрузки, вписывает сборщик). Такой файл открытому посетителю отдаётся ответом «нет доступа» без окна входа; войти, чтобы
// видеть и их, — по адресу /login.
import { notesApi, refusal } from './_notes.js'

const OWNER = '' // имя владельца для SITE_PASSWORD: сборщик — из site.json ([site] owner_login в ftree.toml)
const REALM = 'Family tree' // имя в окне входа: сборщик — из site.json ([site] realm в ftree.toml)
const OPEN_UNTIL = '' // сборщик (web/scripts/site.mjs) — из site.json выгрузки: [site] open_until
const OPEN_COUNTRIES = [/*OPEN_COUNTRIES*/]  // страна — по IP, её сообщает Cloudflare (request.cf.country)
const PRIVATE_FILES = [/*PRIVATE_FILES*/]
const SOCIAL_FILES = [/*SOCIAL_FILES*/]  // профили взрослых в соцсетях (data/private/) — не по общему паролю
const ORIGINS = [/*ORIGINS*/]  // адреса сайта (url целей [[site.target]]) — только на них возвращает Google
const LINKED = new Map([/*LINKED*/])  // отпечаток почты → номер человека (cr_id)
const NOTES = null  // куда слать заметки: сборщик — {repo, per_day} из site.json (notes)
const GOOGLE = { auth: 'https://accounts.google.com/o/oauth2/v2/auth', token: 'https://oauth2.googleapis.com/token',
  iss: ['https://accounts.google.com', 'accounts.google.com'] }
const SESSION = '__Host-ftree', ATTEMPT = '__Host-ftree-try', BY_PASSWORD = '__Host-ftree-pw', SENDER = '__Host-ftree-mail'  // __Host-: только этот адрес, только https
const SESSION_DAYS = 90, ATTEMPT_MINUTES = 10
// Роботы и программы без браузера — только по паролю, даже из открытых стран: поисковики (и их помощники вроде GoogleOther,
// YandexImages), ИИ-сборщики (GPTBot, ChatGPT-User, ClaudeBot, Perplexity, Meta, Cohere…), архивы, превью ссылок в
// мессенджерах и скачивалки (curl, python, Go, Java…). Пустое имя программы — тоже робот. Viber и браузер приложения Яндекса
// не трогаем: через них родня и открывает ссылки.
const BOT = new RegExp([
  'bot', 'crawl', 'spider', 'slurp', 'archiv', 'scrap', 'preview', 'embedly', 'facebookexternalhit', 'meta-external',
  'google', 'compatible; yandex', 'chatgpt', 'openai', 'gpt', 'claude', 'anthropic', 'perplexity', 'cohere', 'diffbot',
  'ai2', 'omgili', 'curl', 'wget', 'python', 'requests', 'aiohttp', 'httpx', 'urllib', 'go-http', 'axios', 'node-fetch',
  'undici', 'okhttp', 'java/', 'libwww', 'httpclient', 'http-client', 'headless', 'phantom', 'selenium', 'puppeteer',
  'playwright', '^whatsapp/', '^$',
].join('|'), 'i')
// никаких поисковиков, архивов, превью и обучения ИИ — ни при каком входе
const HIDDEN = { 'X-Robots-Tag': 'noindex, nofollow, noarchive, nosnippet, noimageindex, noai, noimageai', 'Referrer-Policy': 'no-referrer' }
// robots.txt: всем — нельзя; ИИ-сборщики, которые слушают только своё имя, названы отдельно
const ROBOTS = ['*', 'Googlebot', 'Google-Extended', 'GoogleOther', 'Bingbot', 'Yandex', 'Applebot', 'Applebot-Extended',
  'GPTBot', 'ChatGPT-User', 'OAI-SearchBot', 'ClaudeBot', 'Claude-User', 'Claude-SearchBot', 'anthropic-ai', 'CCBot',
  'PerplexityBot', 'Perplexity-User', 'Bytespider', 'meta-externalagent', 'FacebookBot', 'Amazonbot', 'cohere-ai',
  'Diffbot', 'ia_archiver', 'archive.org_bot', 'SemrushBot', 'AhrefsBot', 'MJ12bot', 'PetalBot', 'Timpibot', 'YouBot']
  .map(ua => `User-agent: ${ua}\nDisallow: /\n`).join('\n')

// Страна посетителя. Через адреса для Беларуси (зеркало на Netlify — web/site_assets/netlify,
// воркер *.workers.dev — web/site_assets/worker) запрос приходит от пересыльщика, и страну сообщает он — заголовком, которому верим только вместе с секретом PROXY_KEY
function country(request, env) {
  const key = request.headers.get('X-Proxy-Key')
  if (env.PROXY_KEY && key === env.PROXY_KEY) return request.headers.get('X-Visitor-Country')
  return request.cf?.country
}

// посетитель входит без пароля (открытая страна, до OPEN_UNTIL, не робот)
function isOpen(request, env) {
  if (!OPEN_UNTIL || new Date() > new Date(OPEN_UNTIL + 'T23:59:59Z')) return false
  if (!OPEN_COUNTRIES.includes(country(request, env))) return false
  return !BOT.test(request.headers.get('User-Agent') || '')
}

// Один файл можно попросить по-разному: «/data//private/x», «/DATA/private/x», «/books/..%2Fdata/private/x» — раздача
// файлов приводит такой адрес к настоящему, поэтому и список закрытых сверяем с приведённым (23.12.2026)
function plain(path) {
  const out = []
  for (const part of path.normalize('NFC').toLowerCase().split(/[/\\]+/)) {
    if (part === '..') out.pop()
    else if (part && part !== '.') out.push(part)
  }
  return '/' + out.join('/')
}
const CLOSED = new Set(PRIVATE_FILES.map(plain)), SOCIAL = new Set(SOCIAL_FILES.map(plain))
const isPrivate = path => CLOSED.has(plain(decodeURIComponent(path)))
const isSocial = path => SOCIAL.has(plain(decodeURIComponent(path)))

// вход по имени и паролю → 'owner' (владелец), 'user' или ''
function byPassword(request, env) {
  const auth = request.headers.get('Authorization') || ''
  if (!auth.startsWith('Basic ')) return ''
  // имя и пароль приходят в base64. Русские буквы браузеры кодируют по-разному (Chrome — UTF-8, Safari — бывает
  // Latin-1), поэтому пробуем оба прочтения; пробелы по краям (часто прилипают при вводе в Cloudflare) не считаем
  const raw = atob(auth.slice(6))
  const utf8 = new TextDecoder().decode(Uint8Array.from(raw, c => c.charCodeAt(0)))
  for (const text of [utf8, raw]) {
    const [user = '', pass = ''] = text.split(/:(.*)/s)
    const name = user.trim().toUpperCase()
    const owner = OWNER && name === OWNER.toUpperCase()
    const expected = env['USER_' + name] || (owner ? env.SITE_PASSWORD : undefined)
    if (expected && pass.trim() === String(expected).trim()) return owner ? 'owner' : 'user'
  }
  return ''
}

// ---------- вход через Google ----------

const bytes = s => new TextEncoder().encode(s)
const b64 = data => btoa(String.fromCharCode(...new Uint8Array(data))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
const unb64 = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0))
const hmacKey = env => crypto.subtle.importKey('raw', bytes(env.SESSION_SECRET), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign', 'verify'])
const hmac = async (env, text) => b64(await crypto.subtle.sign('HMAC', await hmacKey(env), bytes(text)))
// отпечаток почты: так же считает выгрузка (site_data/access.py)
const mailPrint = async mail => [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes('ftree:' + mail.trim().toLowerCase())))]
  .map(x => x.toString(16).padStart(2, '0')).join('')

// Подписанная метка «данные.подпись» со сроком. kind — для чего она: начатый вход нельзя выдать за готовый.
async function seal(env, kind, data, seconds) {
  const body = b64(bytes(JSON.stringify({ ...data, exp: Math.floor(Date.now() / 1000) + seconds })))
  return `${body}.${await hmac(env, `${kind}.${body}`)}`
}
async function unseal(env, kind, token) {
  try {
    const [body, sign, extra] = token.split('.')
    if (extra !== undefined || !await crypto.subtle.verify('HMAC', await hmacKey(env), unb64(sign), bytes(`${kind}.${body}`))) return null
    const data = JSON.parse(new TextDecoder().decode(unb64(body)))
    return data.exp > Date.now() / 1000 ? data : null
  } catch { return null }
}

// Метка отправителя заметок {mail, sub}: почта нужна в issue, но в cookie читаться не должна — поэтому шифр (AES-GCM, он же
// ловит подделку), а не подпись. sub — постоянный номер аккаунта Google: почту в аккаунте можно сменить, его — нет.
const senderKey = async env => crypto.subtle.importKey('raw', await crypto.subtle.sign('HMAC', await hmacKey(env), bytes('sender.key')), 'AES-GCM', false, ['encrypt', 'decrypt'])
const gcm = iv => ({ name: 'AES-GCM', iv, additionalData: bytes('sender') })
async function hide(env, data, seconds) {
  const iv = crypto.getRandomValues(new Uint8Array(12)), plain = bytes(JSON.stringify({ ...data, exp: Math.floor(Date.now() / 1000) + seconds }))
  return `${b64(iv)}.${b64(await crypto.subtle.encrypt(gcm(iv), await senderKey(env), plain))}`
}
async function senderOf(request, env) {
  try {
    const [iv, body] = cookie(request, SENDER).split('.').map(unb64)
    const data = JSON.parse(new TextDecoder().decode(await crypto.subtle.decrypt(gcm(iv), await senderKey(env), body)))
    return data.exp > Date.now() / 1000 && data.mail && data.sub ? data : null
  } catch { return null }
}

const cookie = (request, name) => (request.headers.get('Cookie') || '').split(/;\s*/).find(x => x.startsWith(name + '='))?.slice(name.length + 1)
const setCookie = (name, value, seconds) => `${name}=${value}; Path=/; HttpOnly; Secure; SameSite=Lax` + (seconds === undefined ? '' : `; Max-Age=${seconds}`)

// Каким адресом открыт сайт: зеркало называет свой заголовком (верим только вместе с PROXY_KEY). Адрес возврата всё равно
// берётся из ORIGINS: заголовок лишь выбирает строку списка, чужого адреса он дать не может.
function siteOrigin(request, env) {
  const key = request.headers.get('X-Proxy-Key')
  const said = key !== null ? (env.PROXY_KEY && key === env.PROXY_KEY ? request.headers.get('X-Visitor-Origin') : '') : new URL(request.url).origin
  return ORIGINS.find(o => o === said)
}
// Google-вход настроен и доступен этому посетителю → адрес сайта; роботам — никогда
function googleSite(request, env) {
  if (!env.GOOGLE_CLIENT_ID || !env.GOOGLE_CLIENT_SECRET || String(env.SESSION_SECRET || '').length < 32) return undefined
  return BOT.test(request.headers.get('User-Agent') || '') ? undefined : siteOrigin(request, env)
}
const linkedPerson = async (request, env) => {
  const token = cookie(request, SESSION), who = token && await unseal(env, 'session', token)
  return who ? LINKED.get(who.mail) : undefined
}

// Куда вернуть после входа: только страница этого же сайта. «//чужой.example» и «/..//чужой.example» — уже другой сайт
function backPath(back) {
  try {
    const u = new URL(back || '/', 'https://site.invalid')
    const path = u.pathname + u.search + u.hash
    return u.origin === 'https://site.invalid' && String(back).startsWith('/') && !/^\/[/\\]/.test(path) && !/^\/log(in|out)\b/.test(path) ? path : '/'
  } catch { return '/' }
}

const TEXTS = {
  ru: { title: 'Вход', google: 'Войти через Google', password: 'Войти по имени и паролю', home: 'На главную',
    intro: 'Если ваша почта Google привязана к человеку в дереве, вы увидите всё, что закрыто для гостей.',
    hint: 'Google не пускает, если сайт открыт внутри Telegram, WhatsApp, Viber, Facebook или Instagram. Тогда откройте эту страницу в Chrome или Safari.',
    failed: 'Войти не получилось. Попробуйте ещё раз.', cancelled: 'Вход через Google отменён.',
    unknown: 'Эта почта пока не привязана', unknown_text: 'Напишите владельцу сайта, что хотите войти с этой почтой: {mail}.' },
  pl: { title: 'Logowanie', google: 'Zaloguj się przez Google', password: 'Zaloguj się nazwą i hasłem', home: 'Strona główna',
    intro: 'Jeśli Twój adres Google jest powiązany z osobą w drzewie, zobaczysz wszystko, co jest zamknięte dla gości.',
    hint: 'Google nie wpuszcza, gdy strona jest otwarta wewnątrz aplikacji Telegram, WhatsApp, Viber, Facebook lub Instagram. Otwórz wtedy tę stronę w Chrome albo Safari.',
    failed: 'Nie udało się zalogować. Spróbuj jeszcze raz.', cancelled: 'Logowanie przez Google anulowano.',
    unknown: 'Ten adres nie jest jeszcze powiązany', unknown_text: 'Napisz do właściciela strony, że chcesz logować się tym adresem: {mail}.' },
  es: { title: 'Entrar', google: 'Entrar con Google', password: 'Entrar con nombre y contraseña', home: 'Inicio',
    intro: 'Si su correo de Google está vinculado a una persona del árbol, verá todo lo que está cerrado para los invitados.',
    hint: 'Google no permite entrar si el sitio está abierto dentro de Telegram, WhatsApp, Viber, Facebook o Instagram. En ese caso abra esta página en Chrome o Safari.',
    failed: 'No se pudo entrar. Inténtelo de nuevo.', cancelled: 'Se canceló la entrada con Google.',
    unknown: 'Este correo aún no está vinculado', unknown_text: 'Escriba al dueño del sitio que quiere entrar con este correo: {mail}.' },
  en: { title: 'Log in', google: 'Log in with Google', password: 'Log in with name and password', home: 'Home page',
    intro: 'If your Google email is linked to a person in the tree, you will see everything that is closed to guests.',
    hint: 'Google does not allow login while the site is open inside Telegram, WhatsApp, Viber, Facebook or Instagram. In that case open this page in Chrome or Safari.',
    failed: 'Login did not work. Please try again.', cancelled: 'Google login was cancelled.',
    unknown: 'This email is not linked yet', unknown_text: 'Write to the site owner that you want to log in with this email: {mail}.' },
}
const html = s => s.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`)

/** Страница входа. note — ключ строки сверху (failed, cancelled); mail — почта, которой нет в списке. */
function loginPage(request, back, { note = '', mail = '', status = 200, cookies = [] } = {}) {
  const asked = [back.split('/')[1], ...(request.headers.get('Accept-Language') || '').split(',').map(x => x.trim().slice(0, 2).toLowerCase())]
  const lang = asked.find(l => Object.hasOwn(TEXTS, l)) || 'ru', t = TEXTS[lang], q = `back=${encodeURIComponent(back)}`
  const headers = new Headers({ 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store', ...HIDDEN,
    'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'" })
  for (const c of cookies) headers.append('Set-Cookie', c)
  return new Response(`<!doctype html><html lang="${lang}"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${t.title}</title><style>
:root{color-scheme:light dark}body{font:18px/1.5 system-ui,sans-serif;max-width:26rem;margin:10vh auto;padding:0 1.2rem}
h1{font-size:1.6rem}a.btn{display:block;text-align:center;padding:.8rem 1rem;margin:.8rem 0;border:1px solid currentColor;border-radius:.6rem;text-decoration:none;color:inherit}
a.main{background:#1a5fb4;border-color:#1a5fb4;color:#fff}.note{padding:.7rem 1rem;border-left:4px solid #c64600}small{display:block;opacity:.8}
</style><body><h1>${mail ? t.unknown : t.title}</h1>
${note ? `<p class="note" role="alert">${t[note]}</p>` : ''}
<p>${mail ? t.unknown_text.replace('{mail}', () => `<b>${html(mail)}</b>`) : t.intro}</p>
<a class="btn main" href="/login/google?${q}">${t.google}</a><small>${t.hint}</small>
<a class="btn" href="/login?by=password&amp;${q}">${t.password}</a>
<p><a href="/">${t.home}</a></p></body></html>`, { status, headers })
}

const go = (to, cookies = []) => {
  const headers = new Headers({ Location: to, 'Cache-Control': 'no-store', ...HIDDEN })
  for (const c of cookies) headers.append('Set-Cookie', c)
  return new Response(null, { status: 302, headers })
}

// Шаг 1: на страницу Google. nonce и ключ PKCE выводятся из state и SESSION_SECRET — хранить их не нужно
async function toGoogle(env, site, back, notes) {
  const state = b64(crypto.getRandomValues(new Uint8Array(32)))
  const challenge = b64(await crypto.subtle.digest('SHA-256', bytes(await hmac(env, `pkce.${state}`))))
  const ask = new URLSearchParams({ client_id: env.GOOGLE_CLIENT_ID, redirect_uri: `${site}/login/google/return`, response_type: 'code',
    scope: 'openid email', state, nonce: await hmac(env, `nonce.${state}`), code_challenge: challenge, code_challenge_method: 'S256', prompt: 'select_account' })
  return go(`${GOOGLE.auth}?${ask}`, [setCookie(ATTEMPT, await seal(env, 'attempt', { state, back, notes }, ATTEMPT_MINUTES * 60), ATTEMPT_MINUTES * 60)])
}

// Шаг 2: Google вернул человека с кодом. Код меняем на id_token прямым запросом к Google по https — поэтому подпись токена
// отдельно не проверяем (OpenID Connect Core, 3.1.3.7, п. 6), а всё остальное проверяем. → {mail, sub} или null
async function accountFromGoogle(env, site, state, code) {
  try {
    const r = await fetch(GOOGLE.token, { method: 'POST', signal: AbortSignal.timeout(10_000), body: new URLSearchParams({
      grant_type: 'authorization_code', code, client_id: env.GOOGLE_CLIENT_ID, client_secret: env.GOOGLE_CLIENT_SECRET,
      redirect_uri: `${site}/login/google/return`, code_verifier: await hmac(env, `pkce.${state}`) }) })
    if (!r.ok) return null
    const id = JSON.parse(new TextDecoder().decode(unb64((await r.json()).id_token.split('.')[1])))
    const ok = GOOGLE.iss.includes(id.iss) && id.aud === env.GOOGLE_CLIENT_ID && id.exp > Date.now() / 1000 &&
      id.nonce === await hmac(env, `nonce.${state}`) && id.email_verified === true && typeof id.email === 'string' && id.email && typeof id.sub === 'string' && id.sub
    return ok ? { mail: id.email, sub: id.sub } : null
  } catch { return null }
}

// mayRead — сайт этому посетителю открыт и без Google (страна или пароль)
async function fromGoogle(request, env, site, mayRead) {
  const url = new URL(request.url), token = cookie(request, ATTEMPT)
  const attempt = token && await unseal(env, 'attempt', token), done = setCookie(ATTEMPT, '', 0)
  if (!attempt || attempt.state !== url.searchParams.get('state')) return loginPage(request, '/', { note: 'failed', status: 403, cookies: [done] })
  const back = backPath(attempt.back)
  if (url.searchParams.get('error') === 'access_denied') return loginPage(request, back, { note: 'cancelled', cookies: [done] })
  const account = await accountFromGoogle(env, site, attempt.state, url.searchParams.get('code') || '')
  if (!account) return loginPage(request, back, { note: 'failed', status: 403, cookies: [done] })
  const { mail } = account, print = await mailPrint(mail)
  const sender = setCookie(SENDER, await hide(env, account, SESSION_DAYS * 86400), SESSION_DAYS * 86400)
  // непривязанному вход не запоминаем и прежний снимаем: он обычный посетитель, может только отправить заметку
  if (!LINKED.has(print)) {
    const cookies = [done, setCookie(SESSION, '', 0), sender]
    return attempt.notes && mayRead ? go(back, cookies) : loginPage(request, back, { mail, status: 403, cookies })
  }
  return go(back, [done, sender, setCookie(SESSION, await seal(env, 'session', { mail: print }, SESSION_DAYS * 86400), SESSION_DAYS * 86400), setCookie(BY_PASSWORD, '', 0)])
}

// Видео — кусками (Range → 206): без этого Safari на iPhone не играет, а в других браузерах не мотается. Сам Cloudflare Pages
// на Range отдаёт файл целиком с кодом 200, поэтому кусок вырезаем здесь, уже после проверки пароля. Файл — не больше 25 МБ.
async function piece(request, res) {
  const m = /^bytes=(\d*)-(\d*)$/.exec(request.headers.get('Range') || '')
  if (res.status !== 200 || request.method !== 'GET' || !m || (!m[1] && !m[2])) return res
  const body = await res.arrayBuffer(), size = body.byteLength
  const from = m[1] ? +m[1] : Math.max(0, size - +m[2])
  const to = m[1] && m[2] ? Math.min(+m[2], size - 1) : size - 1
  const headers = new Headers(res.headers)
  headers.delete('Content-Length')
  headers.set('Accept-Ranges', 'bytes')
  if (from > to) {
    headers.set('Content-Range', `bytes */${size}`)
    return new Response(null, { status: 416, headers })
  }
  headers.set('Content-Range', `bytes ${from}-${to}/${size}`)
  return new Response(body.slice(from, to + 1), { status: 206, headers })
}

const hidden = res => { for (const [k, v] of Object.entries(HIDDEN)) res.headers.set(k, v); return res }

export async function onRequest({ request, env, next, waitUntil }) {
  const path = new URL(request.url).pathname
  // «страница 2.html» — копии, которые оставляет iCloud; у настоящих файлов сайта пробелов в имени нет
  if (/ \d+\.\w+$/.test(decodeURIComponent(path))) return new Response('Нет такой страницы', { status: 404, headers: HIDDEN })
  if (path === '/robots.txt') {
    return new Response(ROBOTS, { headers: { 'Content-Type': 'text/plain', ...HIDDEN } })
  }
  // Детские книжки (kids_book.py --web) — без пароля всегда: в них нет адресов и документов, ссылку шлют родне
  // в мессенджер, а пароль сайта вернётся после open_until. Поисковикам закрыто (robots.txt и noindex на странице).
  if (`${plain(decodeURIComponent(path))}/`.startsWith('/books/')) {  // по приведённому адресу: «/books/..%2Fdata/…» — не книжка
    const res = await next()
    const out = new Response(res.body, res)
    for (const [k, v] of Object.entries(HIDDEN)) out.headers.set(k, v)
    return out
  }
  const open = isOpen(request, env), pass = byPassword(request, env), site = googleSite(request, env)
  const linked = site ? await linkedPerson(request, env) : undefined
  const trusted = !!linked || pass === 'owner', user = trusted || !!pass  // trusted — видит и соцсети
  const refuse = text => new Response(text, { status: 403, headers: { 'Content-Type': 'text/plain; charset=utf-8', ...HIDDEN } })
  const askPassword = () => new Response('Нужны имя и пароль', {
    status: 401,
    headers: { 'WWW-Authenticate': `Basic realm="${REALM}", charset="UTF-8"`, 'Content-Type': 'text/plain; charset=utf-8', ...HIDDEN },
  })
  const query = new URL(request.url).searchParams, back = backPath(query.get('back'))
  // Вход. Адреса пересылки — без имени сайта: иначе через Netlify (адрес для Беларуси) браузер ушёл бы на адрес Cloudflare
  // Pages, который там режут. Имя и пароль спрашиваем по адресу именно /login: браузер сам подставляет их ко всему, что лежит
  // не глубже этого адреса, то есть ко всем файлам сайта; у /login/password подставлял бы только к /login/….
  if (site && path === '/login/google') return toGoogle(env, site, back, query.get('for') === 'notes')
  if (site && path === '/login/google/return') return fromGoogle(request, env, site, open || user)
  if (site && path === '/logout') return go('/login', [setCookie(SESSION, '', 0), setCookie(SENDER, '', 0), setCookie(BY_PASSWORD, '', 0)])
  if (path === '/login') {
    const wantsPassword = !site || query.get('by') === 'password'
    if (trusted || (user && wantsPassword)) return go(back, pass && site ? [setCookie(BY_PASSWORD, '1')] : [])
    return wantsPassword ? askPassword() : loginPage(request, back)
  }
  if (path === '/api/notes') {
    if (!NOTES || !site || !env.GITHUB_ISSUES_TOKEN || !env.NOTES_DB) return hidden(refusal(404, 'off'))
    if (!open && !user) return hidden(refusal(403, 'closed'))
    const who = await senderOf(request, env)
    const sender = who && { mail: who.mail, who: await hmac(env, `notes.${who.sub}`) }
    return hidden(await notesApi({ request, env, waitUntil, target: NOTES, site, sender, person: who && LINKED.get(await mailPrint(who.mail)) }))
  }
  // Профили в соцсетях — владельцу и тем, чья почта привязана. Остальным один ответ на всех, окна входа не открываем
  if (!trusted && isSocial(path)) return refuse('Этот файл — только для родных: /login')
  // Открытому посетителю закрытый файл (скан паспорта, PDF с телефонами) просто не отдаём — без окна входа. Иначе такая
  // картинка на странице или в дереве открывала окно имени и пароля на каждом шаге (28.09.2026).
  if (open && !user && isPrivate(path)) return refuse('Этот файл — только после входа: /login')
  if (!open && !user) {
    // Окно имени и пароля — тем, кто им пользуется (BY_PASSWORD), и когда Google-входа нет. Остальных — на страницу входа,
    // а картинкам и данным — отказ: иначе у вошедшего через Google, когда вход истёк, выскочило бы окно пароля.
    if (!site || cookie(request, BY_PASSWORD)) return askPassword()
    const page = request.method === 'GET' && (request.headers.get('Accept') || '').includes('text/html')
    return page ? go(`/login?back=${encodeURIComponent(path + new URL(request.url).search)}`) : refuse('Нужно войти: /login')
  }
  const file = await next()
  const res = path.startsWith('/media/v/') ? await piece(request, file) : file
  const out = new Response(res.body, res)
  for (const [k, v] of Object.entries(HIDDEN)) out.headers.set(k, v)
  // страницу не держат общие кэши по дороге; сам браузер может
  out.headers.set('Cache-Control', 'private, max-age=0, must-revalidate')
  return out
}
