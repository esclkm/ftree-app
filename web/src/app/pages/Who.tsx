// «Кто на фото?» (/who, /who/<номер снимка>): снимки, где узнаны не все. У каждого человека на снимке — постоянный номер; посетитель
// говорит, кто это. Список и номера собирает tools/scripts/photo_who.py → data/who.json, ответы хранит who/answers.ts,
// отправляет SendBox (та же отправка, что у заметок), issue разбирает tools/scripts/photo_answers.py.
import {useCallback, useEffect, useMemo} from 'react'
import {Link, useParams, useSearchParams} from 'react-router'
import type {WhoFile} from '../../data/schema.gen'
import {Icon} from '../../components/Icon'
import {matchesName, queryWords} from '../../nameSearch'
import {useSenderQuery, useWhoQuery} from '../api'
import {useLang, useT} from '../i18n'
import {Status} from '../Layout'
import {Md} from '../Md'
import type {Note} from '../notes/model'
import type {Collected} from '../notes/outbox'
import {SendBox} from '../notes/Send'
import {useAppDispatch, useAppSelector} from '../store'
import {type Lookup, useIndex, useLinks} from '../useIndex'
import {answered, plainText, type PhotoAnswer, toNote, whoActions, type WhoPhoto, type WhoState} from '../who/answers'
import {PhotoForm} from '../who/PhotoForm'
import {GalleryTabs, SearchBox} from './Gallery'

const FILTERS = ['todo', 'guess', 'place'] as const

function useWho() {
  const {ix} = useIndex()
  const q = useWhoQuery(ix ? ix.index.built : '', {skip: !ix})
  return {...q, ix, photos: (q.data as WhoFile | undefined)?.photos}
}

/** Отбор — в адресе (?f=todo&q=…): «дальше» на странице снимка идёт по тому же отбору */
function useFilter(photos: WhoPhoto[] | undefined, ix: Lookup | undefined) {
  const [sp, setSp] = useSearchParams(), f = sp.get('f') ?? '', q = sp.get('q') ?? ''
  const set = useCallback((k: 'f' | 'q', v: string) => setSp(was => {
    const next = new URLSearchParams(was)
    if (v) next.set(k, v); else next.delete(k)
    return next
  }, {replace: true}), [setSp])
  const shown = useMemo(() => {
    const words = queryWords(q)
    return (photos ?? []).filter(p => (!f || p.state === f) && (!words.length || matchesName(textOf(p, ix), words)))
  }, [photos, ix, f, q])
  return {f, q, set, shown, query: sp.toString() ? `?${sp.toString()}` : ''}
}
const textOf = (p: WhoPhoto, ix: Lookup | undefined): string[] => [...[p.title, p.who, p.when, p.where].map(plainText),
  ...[...p.people.map(x => x.person), ...(p.others ?? [])].flatMap(id => { const x = id && ix?.people.get(id); return x ? Object.values(x.names) : [] })]

export function WhoList() {
  const t = useT(), href = useLinks(), {photos, ix, isError} = useWho(), answers = useAppSelector(s => s.who)
  const {f, q, set, shown, query} = useFilter(photos, ix)
  useEffect(() => { document.title = `${t('w_title')} — ${t('site')}` }, [t])
  const search = useCallback((v: string) => set('q', v), [set])
  if (isError) return <Status state="error" />
  if (!photos) return <Status state="loading" />
  return <div className="who">
    <h1 className="page-title">{t('w_title')}</h1>
    <GalleryTabs />
    <p className="who-intro">{t('w_intro')}</p>
    <SendAnswers photos={photos} answers={answers} />
    <SearchBox q={q} set={search} ph={t('w_search')} />
    <div className="who-filters">{['', ...FILTERS].map(k =>
      <button key={k} type="button" className="who-filter" aria-pressed={f === k} onClick={() => set('f', k)}>
        {t(`w_${k || 'all'}`)} <span>{k ? photos.filter(p => p.state === k).length : photos.length}</span></button>)}</div>
    {!shown.length && <p className="note">{t(photos.length ? 'search_none' : 'w_none')}</p>}
    <div className="who-grid">{shown.map(p => <Tile key={p.id} p={p} a={answers[p.id]} to={href.at(`/who/${p.id}`) + query} />)}</div>
  </div>
}

function Tile({p, a, to}: {p: WhoPhoto; a?: PhotoAnswer; to: string}) {
  const t = useT(), n = answered(p, a)
  return <Link className="who-tile" to={to}>
    <img loading="lazy" src={p.thumb} alt="" />
    <b>{plainText(p.title) || t('w_untitled')}</b>
    <span>{[t(`w_${p.state}`), p.people.length ? t('w_people_n', p.people.length) : ''].filter(Boolean).join(' · ')}</span>
    {a && <span className="who-done"><Icon name="check" />{t('w_answered', n)}</span>}
  </Link>
}

export function WhoPage() {
  const t = useT(), href = useLinks(), {id} = useParams(), {photos, ix, isError} = useWho(), answers = useAppSelector(s => s.who)
  const {shown, query} = useFilter(photos, ix)
  const p = photos?.find(x => x.id === id), title = p && (plainText(p.title) || t('w_untitled'))
  useEffect(() => { if (title) document.title = `${title} — ${t('w_title')} — ${t('site')}` }, [title, t])
  if (isError) return <Status state="error" />
  if (!photos || !ix) return <Status state="loading" />
  if (!p) return <Status state="not_found" />
  const list = shown.includes(p) ? shown : photos, i = list.indexOf(p), prev = list[i - 1], next = list[i + 1]
  const at = (x: WhoPhoto) => href.at(`/who/${x.id}`) + query
  return <div className="who">
    <nav className="who-nav"><Link className="btn tonal" to={href.at('/who') + query}><Icon name="prev" />{t('w_back')}</Link>
      <span className="life">{i + 1} / {list.length}</span></nav>
    <h1 className="who-title">{p.title ? <Md text={p.title} /> : t('w_untitled')}</h1>
    <PhotoForm key={p.id} p={p} a={answers[p.id]} ix={ix} />
    <SendAnswers photos={photos} answers={answers} />
    <nav className="who-nav">
      {prev ? <Link className="btn tonal" to={at(prev)}><Icon name="prev" />{t('w_prev')}</Link> : <span />}
      {next && <Link className="btn" to={at(next)}>{t('w_next')}<Icon name="next" /></Link>}
    </nav>
  </div>
}

/** Отправка всех отвеченных снимков разом. Ничего не отвечено — блока нет; отправка на сайте не настроена — так и сказано. */
function SendAnswers({photos, answers}: {photos: WhoPhoto[]; answers: WhoState}) {
  const t = useT(), lang = useLang(), dispatch = useAppDispatch(), {data: me, isError} = useSenderQuery()
  const {from, was} = useMemo(() => {
    const made = photos.flatMap(p => { const a = answers[p.id], n = a && toNote(p, a, lang); return n ? [[n, a] as [Note, PhotoAnswer]] : [] })
    return {from: {general: '', items: made.map(x => x[0])} as Collected, was: new Map(made)}
  }, [photos, answers, lang])
  const comment = useCallback((key: string, text: string) => dispatch(whoActions.write({id: key.replace('photo:', ''), field: 'comment', text})), [dispatch])
  const sent = useCallback((x: Collected) => dispatch(whoActions.sent(Object.fromEntries(
    x.items.flatMap(n => { const a = was.get(n); return a ? [[n.subject.id, a]] : [] })))), [dispatch, was])
  // блок остаётся и после отправки: в нём — «Отправлено»
  return <section className={from.items.length ? 'card who-send' : 'who-send empty'}>
    {from.items.length > 0 && <><b>{t('w_ready', from.items.length)}</b><p>{t(me?.on === false || isError ? 'w_off' : 'w_saved')}</p></>}
    <SendBox from={from} store="who" all onComment={comment} onSent={sent} />
  </section>
}
