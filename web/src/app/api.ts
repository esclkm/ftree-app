// Данные сайта — файлы data/*.json (их пишет tools/scripts/site_data/export.py, форма — web/schema/).
// RTK Query скачивает файл один раз и держит его, пока он нужен: вернулись к человеку — без нового запроса.
import {createApi, type BaseQueryFn} from '@reduxjs/toolkit/query/react'
import type {DatesFile, DocFile, GalleryFile, PersonFile, PlaceFile, ProfilesFile, ProgressFile, ResearchFile, ReviewFile, SiteIndex, SourceFile, TimeFile, WhoFile} from '../data/schema.gen'

/** refused — хостинг ответил «нет доступа» (401, 403), а не пропала связь */
export interface LoadError { status: 'not_found' | 'network' | 'bad_data'; path: string; refused?: true }

/** Файл data/…. Хостинг на адрес без файла отвечает главной страницей с кодом 200 (web/README.md) — поэтому
 *  «не JSON» значит «такого нет», а не «сломалось». */
export const dataQuery: BaseQueryFn<string, unknown, LoadError> = async path => {
  let r: Response
  try { r = await fetch(`/data/${path}`) } catch { return {error: {status: 'network', path}} }
  const json = (r.headers.get('content-type') ?? '').includes('json')
  if (r.status === 404 || (r.ok && !json)) return {error: {status: 'not_found', path}}
  if (r.status === 401 || r.status === 403) return {error: {status: 'network', path, refused: true}}
  if (!r.ok) return {error: {status: 'network', path}}
  try { return {data: await r.json()} } catch { return {error: {status: 'bad_data', path}} }
}

/** Кто открыл сайт — ответ сервера ему самому (GET /api/notes, whoAmI в functions/_middleware.js) */
export interface Me {
  on: boolean      // отправка заметок настроена
  google: boolean  // вход через Google настроен
  who: 'guest' | 'linked' | 'unlinked' | 'password' | 'none'  // none — сервера входа нет: копия сайта в папке, сервер разработки
  mail: string | null
  person?: string    // привязанному — его номер в дереве
  granted?: boolean  // почту уже привязали, осталось войти ещё раз
  told?: boolean     // представился ли владельцу
}

/** v — метка сборки из index.json: новая сборка — новая ссылка, браузер не покажет старый файл */
interface ById { id: string; v: string }
const file = (kind: string) => ({id, v}: ById) => `${kind}/${id}.json?v=${encodeURIComponent(v)}`

export const api = createApi({
  reducerPath: 'data',
  baseQuery: dataQuery,
  keepUnusedDataFor: 600,
  endpoints: b => ({
    index: b.query<SiteIndex, void>({query: () => 'index.json'}),
    person: b.query<PersonFile, ById>({query: file('people')}),
    place: b.query<PlaceFile, ById>({query: file('places')}),
    source: b.query<SourceFile, ById>({query: file('sources')}),
    doc: b.query<DocFile, ById>({query: file('docs')}),  // заметка проекта: расшифровка, находка, документ человека
    dates: b.query<DatesFile, string>({query: v => `dates.json?v=${encodeURIComponent(v)}`}),  // «Ближайшие даты»
    time: b.query<TimeFile, string>({query: v => `time.json?v=${encodeURIComponent(v)}`}),  // «Машина времени»
    gallery: b.query<GalleryFile, string>({query: v => `gallery.json?v=${encodeURIComponent(v)}`}),
    research: b.query<ResearchFile, string>({query: v => `research.json?v=${encodeURIComponent(v)}`}),  // «Что ещё искать»
    review: b.query<ReviewFile, string>({query: v => `review.json?v=${encodeURIComponent(v)}`}),  // «Сверка»
    progress: b.query<ProgressFile, string>({query: v => `progress.json?v=${encodeURIComponent(v)}`}),  // «Состояние дерева», «Что нового»
    who: b.query<WhoFile, string>({query: v => `who.json?v=${encodeURIComponent(v)}`}),  // «Кто на фото?»
    // Кто вошёл и можно ли отправить заметку владельцу. Один ответ и для шапки, и для отправки. Проверка входа всегда отвечает JSON;
    // вместо него страница или 404 — её здесь нет (none), «Войти» вело бы в никуда. Отказ — null, сбой связи или хостинга — ошибка: «Войти» остаётся.
    sender: b.query<Me | null, void>({
      queryFn: async () => {
        try {
          const r = await fetch('/api/notes'), json = (r.headers.get('content-type') ?? '').includes('json')
          if (!json && (r.ok || r.status === 404)) return {data: {on: false, google: false, who: 'none', mail: null}}
          if (!json && r.status >= 500) return {error: {status: 'network', path: 'api/notes'}}
          const x = r.ok && json ? await r.json() as Me : null
          return {data: x?.who ? x : null}
        } catch { return {error: {status: 'network', path: 'api/notes'}} }
      },
    }),
    // Профили взрослых в соцсетях — только владельцу и вошедшим через Google с привязанной почтой. Один файл на всех: остальным хостинг отвечает 403,
    // о ком бы ни шла речь. Отказ — это ответ «показывать нечего», а не ошибка: иначе спрашивали бы заново у каждого человека.
    profiles: b.query<ProfilesFile['people'], string>({
      queryFn: async (v, _api, _extra, load) => {
        const r = await load(`private/profiles.json?v=${encodeURIComponent(v)}`)
        if (r.error) return r.error.status === 'network' && !r.error.refused ? {error: r.error} : {data: {}}
        return {data: (r.data as ProfilesFile).people}
      },
    }),
  }),
})
export const {useIndexQuery, usePersonQuery, usePlaceQuery, useSourceQuery, useDocQuery, useDatesQuery, useTimeQuery, useGalleryQuery, useResearchQuery, useReviewQuery, useProgressQuery, useWhoQuery, useProfilesQuery, useSenderQuery} = api
