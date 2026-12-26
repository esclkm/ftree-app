// Разделы сайта — единственный список: из него и меню на телефоне (SiteMenu.tsx), и ряд в шапке широкого экрана (Layout.tsx).
// Новый раздел — одна строка здесь (и маршрут в App.tsx). label — ключ надписи (I18N_ROWS), icon — ключ ICONS в site_export.py;
// group — где стоит в меню; row — каким по счёту стоит в ряду широкого экрана (нет — только в меню);
// when — раздел есть, только если его данные выгружены (поле index.json).

/** Группы меню по порядку: ключ → надпись */
export const GROUPS = {family: 'family', places: 'nav_places', search: 'nav_search'} as const

export interface Section {label: string; to: string; icon: string; group: keyof typeof GROUPS; row?: number; when?: 'time_machine'}

export const SECTIONS: Section[] = [
  {label: 'nav_home', to: '/', icon: 'home', group: 'family'},
  {label: 'nav_tree', to: '/tree', icon: 'tree', group: 'family', row: 1},
  {label: 'nav_fan', to: '/fan', icon: 'fan', group: 'family'},
  {label: 'nav_people', to: '/people', icon: 'fam', group: 'family', row: 3},
  {label: 'nav_lifelines', to: '/lifelines', icon: 'event', group: 'family', row: 4},
  {label: 'tm_title', to: '/time', icon: 'time', group: 'family', row: 5, when: 'time_machine'},
  {label: 'nav_who', to: '/who', icon: 'person', group: 'family', row: 7},
  {label: 'nav_map', to: '/map', icon: 'map', group: 'places', row: 2},
  {label: 'nav_gallery', to: '/gallery', icon: 'pics', group: 'places', row: 6},
  {label: 'nav_sources', to: '/sources', icon: 'source', group: 'search', row: 8},
  {label: 'research_title', to: '/sources/next', icon: 'search', group: 'search'},
  {label: 'nav_news', to: '/news', icon: 'history', group: 'search', row: 9},
  {label: 'stats_title', to: '/progress', icon: 'stats', group: 'search'},
]

/** «Настройки» — не раздел: в меню стоят внизу, отдельно от групп */
export const SETTINGS = {label: 'set_title', to: '/settings', icon: 'settings'}

/** Ряд широкого экрана */
export const ROW = SECTIONS.filter(s => s.row).sort((a, b) => a.row! - b.row!)

/** Разделы, которые есть на этом сайте */
export const present = (list: Section[], index?: {time_machine?: true}) => list.filter(s => !s.when || index?.[s.when])

/** Пункт меню, к которому относится страница: /ru/people/<slug> → «Люди». Подходят два — берём более точный: /ru/sources/next
 *  — «Что ещё искать», а не «Источники». Главная — только сама. Своего пункта нет (место, заметка) — undefined. */
export function sectionOf(pathname: string) {
  const path = pathname.replace(/^\/\w\w(?=\/|$)/, '').replace(/\/+$/, '') || '/'
  return [...SECTIONS, SETTINGS]
    .filter(s => path === s.to || (s.to !== '/' && path.startsWith(s.to + '/')))
    .sort((a, b) => b.to.length - a.to.length)[0]
}
