// «Кто на фото?» (/who, /who/<номер снимка>): снимки, где узнаны не все. У каждого человека на снимке — постоянный номер; посетитель
// говорит, кто это. Список и номера собирает tools/scripts/photo_who.py → data/who.json, ответы хранит who/answers.ts,
// Ясно всё — снимок уходит в «Хронику → Семейные снимки» (FamilyPhotos). Люди известны, а место или дата нет (state = place) — он и в
// галерее, и здесь, но только своим отбором: в «Все» и в счёт не входит. У снимка есть коллекция — чей альбом (?c=<номер>).
// отправляет SendBox (та же отправка, что у заметок), issue разбирает tools/scripts/photo_answers.py.
import {useCallback, useEffect, useMemo, useState} from 'react'
import {Link, Navigate, useParams, useSearchParams} from 'react-router'
import type {WhoFile} from '../../data/schema.gen'
import {Icon} from '../../components/Icon'
import {matchesName, queryWords} from '../../nameSearch'
import {useSenderQuery, useWhoQuery} from '../api'
import {nameIn, useLang, useT} from '../i18n'
import {Status} from '../Layout'
import {Md} from '../Md'
import type {Note} from '../notes/model'
import type {Collected} from '../notes/outbox'
import {SendBox} from '../notes/Send'
import {useAppDispatch, useAppSelector} from '../store'
import {type Lookup, useIndex, useLinks} from '../useIndex'
import {answered, isSent, plainText, type PhotoAnswer, toNote, whoActions, settled, type WhoPhoto, type WhoState} from '../who/answers'
import {Bar} from '../who/Bar'
import {PhotoForm} from '../who/PhotoForm'
import {GalleryTabs, SearchBox} from './Gallery'

const FILTERS = ['todo', 'guess', 'place'] as const

function useWho() {
  const {ix} = useIndex()
  const q = useWhoQuery(ix ? ix.index.built : '', {skip: !ix})
  const d = q.data as WhoFile | undefined, answers = useAppSelector(s => s.who), dispatch = useAppDispatch()
  useEffect(() => {  // отправленное и уже разобранное больше не помним
    const gone = d ? Object.keys(answers).filter(id => settled(answers[id], d.photos.find(p => p.id === id))) : []
    if (gone.length) dispatch(whoActions.forget(gone))
  }, [d, answers, dispatch])
  return {...q, ix, photos: d?.photos, done: d?.done, colls: d?.collections}
}

type Colls = WhoFile['collections'] | undefined
const collName = (colls: Colls, id?: string) => plainText(colls?.find(c => c.id === id)?.title)

/** Отбор — в адресе (?f=todo&q=…&c=<коллекция>): «дальше» на странице снимка идёт по тому же отбору */
function useFilter(photos: WhoPhoto[] | undefined, ix: Lookup | undefined, gallery = false) {
  const [sp, setSp] = useSearchParams(), f = sp.get('f') ?? '', q = sp.get('q') ?? '', c = sp.get('c') ?? ''
  const set = useCallback((k: 'f' | 'q' | 'c', v: string) => setSp(was => {
    const next = new URLSearchParams(was)
    if (v) next.set(k, v); else next.delete(k)
    return next
  }, {replace: true}), [setSp])
  const shown = useMemo(() => {
    const words = queryWords(q)
    return (photos ?? []).filter(p => (gallery || (f ? p.state === f : p.state !== 'place')) && (!c || p.collection === c) && (!words.length || matchesName(textOf(p, ix), words)))
  }, [photos, ix, f, q, c, gallery])
  return {f, q, c, set, shown, query: sp.toString() ? `?${sp.toString()}` : ''}
}
const textOf = (p: WhoPhoto, ix: Lookup | undefined): string[] => [...[p.title, p.who, p.when, p.where].map(plainText),
  ...[...p.people.map(x => x.person), ...(p.others ?? [])].flatMap(id => { const x = id && ix?.people.get(id); return x ? Object.values(x.names) : [] })]

export function WhoList() {
  const t = useT(), href = useLinks(), {photos, done, colls, ix, isError} = useWho(), answers = useAppSelector(s => s.who)
  const {f, q, c, set, shown, query} = useFilter(photos, ix)
  useEffect(() => { document.title = `${t('w_title')} — ${t('site')}` }, [t])
  const search = useCallback((v: string) => set('q', v), [set])
  if (isError) return <Status state="error" />
  if (!photos) return <Status state="loading" />
  const pool = photos.filter(p => (p.state === 'place') === (f === 'place'))  // «Все» — только вопросы о людях
  const mine = photos.filter(p => !c || p.collection === c), inColl = pool.filter(p => !c || p.collection === c)
  return <div className="who">
    <h1 className="page-title">{t('w_title')}</h1>
    <GalleryTabs />
    <p className="who-intro">{t('w_intro')}</p>
    <SendAnswers photos={photos} done={done} colls={colls} answers={answers} />
    <Collections colls={colls} photos={pool} c={c} set={set} />
    <SearchBox q={q} set={search} ph={t('w_search')} />
    <div className="who-filters">{['', ...FILTERS].map(k =>
      <button key={k} type="button" className="who-filter" aria-pressed={f === k} onClick={() => set('f', k)}>
        {t(`w_${k || 'all'}`)} <span>{mine.filter(p => k ? p.state === k : p.state !== 'place').length}</span></button>)}</div>
    {!shown.length && <p className="note">{t(inColl.length ? 'search_none' : c ? 'w_coll_done' : 'w_none')}</p>}
    {!inColl.length && <p><Link className="btn tonal" to={href.at('/gallery/family') + (c ? `?c=${c}` : '')}><Icon name="pics" />{t('w_to_gallery')}</Link></p>}
    <div className="who-grid">{shown.map(p => <Tile key={p.id} p={p} a={answers[p.id]} coll={collName(colls, p.collection)} to={href.at(`/who/${p.id}`) + query} />)}</div>
  </div>
}

/** Чья коллекция: выбор и адрес ?c=…, который можно послать хозяину снимков */
function Collections({colls, photos, c, set}: {colls: Colls; photos: WhoPhoto[]; c: string; set: (k: 'c', v: string) => void}) {
  const t = useT(), n = (id: string) => photos.filter(p => p.collection === id).length
  const shown = (colls ?? []).filter(x => x.id === c || n(x.id))
  if (!shown.length) return null
  return <label className="who-coll"><span>{t('w_coll')}</span>
    <select value={c} onChange={e => set('c', e.target.value)}><option value="">{t('w_coll_all')}</option>
      {shown.map(x => <option key={x.id} value={x.id}>{plainText(x.title)} ({n(x.id)})</option>)}</select></label>
}

/** «Хроника → Семейные снимки»: о снимке известно всё. По коллекциям — в том порядке, что в данных. */
export function FamilyPhotos() {
  const t = useT(), href = useLinks(), {photos, done: solved, colls, ix, isError} = useWho()
  const done = useMemo(() => solved && [...solved, ...(photos ?? []).filter(p => p.state === 'place')], [solved, photos])
  const {q, c, set, shown} = useFilter(done, ix, true)
  useEffect(() => { document.title = `${t('gal_family')} — ${t('site')}` }, [t])
  const search = useCallback((v: string) => set('q', v), [set])
  if (isError) return <Status state="error" />
  if (!done) return <Status state="loading" />
  const groups = [...(colls ?? []).map(x => ({id: x.id, title: plainText(x.title)})), {id: undefined, title: t('w_coll_none')}]
    .map(g => ({...g, ps: shown.filter(p => p.collection === g.id)})).filter(g => g.ps.length)
  return <div className="who">
    <h1 className="page-title">{t('gal_family')}</h1>
    <GalleryTabs />
    <Collections colls={colls} photos={done} c={c} set={set} />
    <SearchBox q={q} set={search} ph={t('w_search')} />
    {!shown.length && <p className="note">{t('search_none')}</p>}
    {groups.map(g => <section key={g.id ?? ''}><h2 className="who-group">{g.title}</h2>
      <div className="who-grid">{g.ps.map(p => <div key={p.id} className="who-cell"><Tile p={p} coll={g.title} to={href.at(`/who/${p.id}`)} />
        {p.state === 'place' && <Link className="who-suggest" to={href.at(`/who/${p.id}`)}>{t('w_suggest')}</Link>}</div>)}</div></section>)}
  </div>
}

/** Ссылка на разобранный снимок не пропадает: сам снимок, кто на нём, из какой коллекции и дорога в галерею */
function Solved({p, colls, ix}: {p: WhoPhoto; colls: Colls; ix: Lookup}) {
  const t = useT(), lang = useLang(), href = useLinks()
  const ids = [...new Set([...p.people.flatMap(f => f.person ?? []), ...(p.others ?? [])])].flatMap(id => ix.people.get(id) ?? [])
  const words = p.people.flatMap(f => f.name && !f.person ? [plainText(f.name)] : [])
  return <section className="who-solved">
    <p className="who-hint" role="status"><Icon name="check" /> {t('w_done')}</p>
    <div className="who-frame"><div className="who-pic" style={{width: `min(100%, 80vh * ${p.w / p.h})`}}><img src={p.url} width={p.w} height={p.h} alt={plainText(p.title)} /></div></div>
    <ul>{ids.map(x => <li key={x.id}><Link to={href.person(x.slug)}>{nameIn(x.names, lang)}</Link></li>)}{words.map(x => <li key={x}>{x}</li>)}</ul>
    {p.when && <p><b>{t(p.both ? 'w_both' : 'w_when')}:</b> <Md text={p.when} /></p>}
    {p.where && <p><b>{t('w_where')}:</b> <Md text={p.where} /></p>}
    {p.collection && <p><b>{t('w_coll')}:</b> {collName(colls, p.collection)}</p>}
    <p><Link className="btn" to={href.at('/gallery/family') + (p.collection ? `?c=${p.collection}` : '')}><Icon name="pics" />{t('w_to_gallery')}</Link></p>
  </section>
}

function Tile({p, a, coll, to}: {p: WhoPhoto; a?: PhotoAnswer; coll: string; to: string}) {
  const t = useT(), n = answered(p, a), asked = !p.people.length || p.people.some(f => f.status === 'guess' || f.status === 'unknown')  // люди известны, держит вопрос описи
  return <Link className="who-tile" to={to}>
    <img loading="lazy" src={p.thumb} alt="" />
    <b>{plainText(p.title) || t('w_untitled')}</b>
    <span>{[p.state === 'done' || p.state === 'place' ? '' : t(asked ? `w_${p.state}` : 'w_question'), p.people.length ? t('w_people_n', p.people.length) : ''].filter(Boolean).join(' · ')}</span>
    {coll && <span className="who-tile-coll">{coll}</span>}
    {a && <span className="who-done"><Icon name="check" />{isSent(a) ? t('w_sent') : t('w_answered', n)}</span>}
  </Link>
}

const dayMonth = (at: number, lang: string) => new Date(at).toLocaleDateString(lang === 'en' ? 'en-GB' : lang, {day: '2-digit', month: '2-digit'})

export function WhoPage() {
  const t = useT(), href = useLinks(), {id} = useParams(), {photos, done, colls, ix, isError} = useWho(), answers = useAppSelector(s => s.who)
  const {shown, query} = useFilter(photos, ix), lang = useLang(), [marking, setMarking] = useState(false)
  const {from, sent} = useOutgoing({photos, done, colls, answers})
  const solved = done?.find(x => x.id === id), p = photos?.find(x => x.id === id) ?? solved, title = p && (plainText(p.title) || t('w_untitled'))
  useEffect(() => { if (title) document.title = `${title} — ${t('w_title')} — ${t('site')}` }, [title, t])
  if (isError) return <Status state="error" />
  if (!photos || !ix) return <Status state="loading" />
  const now = p ? undefined : [...photos, ...(done ?? [])].find(x => x.old?.includes(id ?? ''))
  if (now) return <Navigate replace to={href.at(`/who/${now.id}`) + query} />  // тот же кадр теперь под другим номером
  if (!p) return <Status state="not_found" />
  const caption = <h1 className="who-title">{p.title ? <Md text={p.title} /> : t('w_untitled')}</h1>
  if (p === solved) return <div className="who">
    <nav className="who-nav"><Link className="btn tonal" to={href.at('/who')}><Icon name="prev" />{t('w_back')}</Link></nav>
    {caption}<Solved p={p} colls={colls} ix={ix} /></div>
  const coll = collName(colls, p.collection)
  // снимок не из отбора — идём по своим: вопросы о людях отдельно, место и дата отдельно; отправленные «дальше» пропускает
  const list = shown.includes(p) ? shown : photos.filter(x => (x.state === 'place') === (p.state === 'place')), i = list.indexOf(p)
  const prev = list[i - 1], next = list.slice(i + 1).find(x => !isSent(answers[x.id])), a = answers[p.id]
  const at = (x: WhoPhoto) => href.at(`/who/${x.id}`) + query
  return <div className="who">
    <nav className="who-nav"><Link className="btn tonal" to={href.at('/who') + query}><Icon name="prev" />{t('w_back')}</Link>
      <span className="life">{i + 1} / {list.length}</span></nav>
    {caption}
    {coll && <p className="who-from"><b>{t('w_coll')}:</b> <Link to={`${href.at('/who')}?c=${p.collection}`}>{coll}</Link></p>}
    {isSent(a) && <p className="who-hint who-ok" role="status"><Icon name="check" /><span>{t('w_sent_on', dayMonth(a.sent!.at, lang))}</span></p>}
    <PhotoForm key={p.id} p={p} a={a} ix={ix} marking={marking} onMarking={setMarking} />
    {/* обводят человека — главная кнопка тогда «Готово» у снимка, и полоса уступает ей место */}
    <div hidden={marking} className="who-dock"><Bar p={p} a={a} prev={prev && at(prev)} next={next && at(next)} all={href.at('/who') + query} from={from} onSent={sent} /></div>
  </div>
}

interface Asked { photos?: WhoPhoto[]; done?: WhoPhoto[]; colls: Colls; answers: WhoState }
/** Все отвеченные снимки одной отправкой — и списку, и полосе под снимком. sent — пометить ушедшее; что поменяли, пока шло, остаётся неотправленным */
function useOutgoing({photos, done, colls, answers}: Asked) {
  const lang = useLang(), dispatch = useAppDispatch()
  const {from, was} = useMemo(() => {
    // разобрали, пока человек отвечал, — его слова всё равно уходят
    const made = [...(photos ?? []), ...(done ?? [])].flatMap(p => { const a = answers[p.id], n = a && !isSent(a) && toNote(p, a, lang, collName(colls, p.collection)); return n ? [[n, a] as [Note, PhotoAnswer]] : [] })
    return {from: {general: '', items: made.map(x => x[0])} as Collected, was: new Map(made)}
  }, [photos, done, colls, answers, lang])
  const sent = useCallback((x: Collected) => dispatch(whoActions.sent({at: Date.now(), items: Object.fromEntries(
    x.items.flatMap(n => { const a = was.get(n); return a ? [[n.subject.id, a]] : [] }))})), [dispatch, was])
  return {from, sent}
}

/** На списке — отправка всех отвеченных снимков разом, с предпросмотром (без него то же делает полоса под снимком, who/Bar.tsx). Ничего не отвечено — блока нет; отправка на сайте не настроена — так и сказано. */
function SendAnswers({photos, done, colls, answers}: Asked) {
  const t = useT(), dispatch = useAppDispatch(), {data: me, isError} = useSenderQuery(), {from, sent} = useOutgoing({photos, done, colls, answers})
  const comment = useCallback((key: string, text: string) => dispatch(whoActions.write({id: key.replace('photo:', ''), field: 'comment', text})), [dispatch])
  // блок остаётся и после отправки: в нём — «Отправлено»
  return <section className={from.items.length ? 'card who-send' : 'who-send empty'}>
    {from.items.length > 0 && <><b>{t('w_ready', from.items.length)}</b><p>{t(me?.on === false || isError ? 'w_off' : 'w_saved')}</p></>}
    <SendBox from={from} store="who" all onComment={comment} onSent={sent} />
  </section>
}
