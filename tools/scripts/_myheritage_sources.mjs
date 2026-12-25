/**
 * Совпадения MyHeritage, сложенные по чужим деревьям: разбор ответа сайта, отметка «следим / не следим», таблица.
 * Без браузера и сети — страницу открывает myheritage_tree.mjs (режим sources), тесты зовут эти функции напрямую.
 */
export const STATUSES = { 8: 'подтверждённые', 32: 'ждут решения', 64: 'новые', 16: 'отклонённые' };

/** Адрес списка на сайте: matchType=2 — только деревья (Smart Matches), без баз документов. */
export const listUrl = (ourSite, status) =>
  `https://www.myheritage.com/discovery-hub/${ourSite}/matches-by-source?matchType=2&matchStatus=${status}`;
const treeUrl = (ourSite, treeId, status) =>
  `https://www.myheritage.com/discovery-hub/${ourSite}/matches-for-source/${treeId}?matchType=2&matchStatus=${status}`;

/** Число совпадений: у списка сайт отдаёт {total}, у строки — [{total}]. Числа нет — ошибка, а не ноль. */
function countOf(x) {
  const n = (Array.isArray(x) ? x[0] : x)?.total;
  if (typeof n !== 'number') throw new Error('в ответе сайта нет числа совпадений — страница поменялась?');
  return n;
}

/** Ответы сайта (порциями, по мере прокрутки) → {trees, collections, total, matches, hidden}. Нет данных в ответе — ошибка. */
export function parseSources(pages, ourSite, status) {
  const trees = new Map(), collections = new Map();
  let total = 0, matches = 0, hidden = 0;
  for (const page of pages) {
    const site = page?.data?.site || page?.data?.tree;
    if (!site?.matched_collections || page.errors?.length) throw new Error('ответ сайта без списка деревьев — страница поменялась?');
    total = site.matched_collections.count ?? total;
    matches = countOf(site.matches_count);
    hidden = site.matches_count.ignored_sources || 0;
    for (const c of site.matched_collections.data || []) {
      const t = c.tree, count = countOf(c.matches_count);
      if (!t) { collections.set(c.id, { id: c.id, name: c.name || '', matches: count }); continue; }   // база документов
      trees.set(t.id, { id: t.id, site: (t.site?.id || t.id).replace(/^(site|tree)-/, '').replace(/-\d+$/, ''),
        site_name: t.site?.name || t.name || '', manager: t.site?.creator?.name || '', country: t.site?.creator?.country || '',
        people: t.individual_count ?? null, matches: count, url: treeUrl(ourSite, t.id, status) });
    }
  }
  const sorted = [...trees.values()].sort((a, b) => b.matches - a.matches || a.site_name.localeCompare(b.site_name));
  return { trees: sorted, collections: [...collections.values()], total, matches, hidden };
}

/**
 * Следит ли за деревом `watch` — по последнему снимку. У одного сайта бывает два разных номера (в снимке один, в ссылке
 * другой), поэтому номер не совпал — смотрим имя сайта и кто ведёт: тогда «похоже, да», а не уверенное «да».
 */
export function markWatched(trees, snapshot) {
  if (!snapshot) return trees.map((t) => ({ ...t, watched: 'неизвестно' }));
  const key = (name, manager) => (name && manager ? `${name}|${manager}`.toLowerCase() : null);
  const ids = new Set(), names = new Set();
  for (const p of Object.values(snapshot.people || {})) for (const m of p.matches || []) {
    if (m.site) ids.add(m.site);
    const k = key(m.site_name, m.manager);
    if (k) names.add(k);
  }
  return trees.map((t) => ({ ...t, watched: ids.has(t.site) ? 'да' : names.has(key(t.site_name, t.manager)) ? 'похоже, да' : 'нет' }));
}

const cell = (s) => String(s ?? '').replace(/\s+/g, ' ').replace(/\|/g, '\\|').trim() || '—';

/** Таблица для человека (markdown): и на экран, и в файл --report. snapshotDay — дата снимка watch или null. */
export function sourcesReport(r, { status, read, snapshotDay }) {
  const no = r.trees.filter((t) => t.watched === 'нет');
  const sum = (list) => list.reduce((a, x) => a + x.matches, 0), got = r.trees.length + r.collections.length;
  const L = [`# MyHeritage — с какими чужими деревьями у нас больше всего общих людей (${read.slice(0, 10)})`, '',
    `Совпадения: ${STATUSES[status]}. Деревьев: ${r.trees.length}, совпадений в них: ${sum(r.trees)}.`,
    snapshotDay ? `«Следим» — по снимку \`myheritage-tree watch\` от ${snapshotDay}; ещё не следим: ${no.length}.`
      : '«Следим» — неизвестно: снимка `myheritage-tree watch` ещё нет.'];
  if (r.trees.some((t) => t.watched === 'похоже, да')) L.push('«Похоже, да» — номер сайта другой, но название и хозяин те же.');
  if (got < r.total) L.push(`⚠️ Список неполный: прочитано ${got} из ${r.total}.`);
  else if (sum(r.trees) + sum(r.collections) !== r.matches) L.push(`⚠️ Сумма по строкам — ${sum(r.trees) + sum(r.collections)}, а сайт насчитал ${r.matches}: числам не верить, проверить на странице.`);
  if (r.hidden) L.push(`Скрыто на сайте («Ignore») и сюда не вошло источников: ${r.hidden}.`);
  L.push('');
  if (!r.trees.length) L.push('Деревьев с такими совпадениями нет.');
  else {
    L.push('| № | Дерево | Кто ведёт | Страна | Совпадений | Людей в дереве | Следим | Ссылка |', '|---|---|---|---|---|---|---|---|');
    r.trees.forEach((t, i) => L.push(`| ${i + 1} | ${cell(t.site_name)} | ${cell(t.manager)} | ${cell(t.country)} | ${t.matches} | ${cell(t.people)} | ${t.watched} | [открыть](${t.url}) |`));
  }
  if (r.collections.length) L.push('', `Не деревья, а базы документов (в таблицу не вошли): ${r.collections.map((c) => `${cell(c.name)} — ${c.matches}`).join('; ')}.`);
  return L.join('\n') + '\n';
}
