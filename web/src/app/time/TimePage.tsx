// «Машина времени», /<язык>/time: несколько лет жизни рода — кто жил, сколько ему было, где он жил и что случилось. Что показать, решает time.ts;
// годы, род и выбранный человек — в адресе: y, of=me|spouse|both|<человек>, sib=1, p — человек или at — место. Пункт меню — в sections.ts.
import {type CSSProperties, type ReactNode, useEffect, useMemo, useRef, useState} from 'react'
import {Link, useSearchParams} from 'react-router'
import {Icon} from '../../components/Icon'
import {PersonSearch} from '../../components/PersonSearch'
import {tree} from '../../data'
import type {Id, TimeEvent, TimeFile, TimePerson, TimePhoto} from '../../data/schema.gen'
import {fmtGed} from '../../gdate'
import {kin, relation} from '../../kin'
import {setMe, useMe} from '../../me'
import {useTimeQuery} from '../api'
import {plural} from '../FamilyDates'
import {nameIn, useLang, useT} from '../i18n'
import {Status} from '../Layout'
import {Md} from '../Md'
import {shotYear} from '../shotYear'
import {type Lookup, useIndex, useLinks} from '../useIndex'
import {ageIn, branches, eventText, families, familyEvents, isApprox, lineage, mainSpouse, ongoing, personEvents, personOf, portrait, rootsOf,
  periods, type State, stateIn, type Told, undated, type Years} from './time'
import {Shots, Views} from './Shots'
import './time.scss'
import {insideOf, kinHome, statesIn, type Was, whereabouts} from './where'
import {useWasNote, WherePart} from './WherePart'

const parents = (id: Id): Id[] => kin.P[id]?.p ?? []
const SHORT = 12, THIS_YEAR = new Date().getFullYear()
/** Сдвиг снимка в кружке: центр лица — в середине, но край снимка внутрь кружка не заходит */
const shift = (centre: number, full: number) => `${Math.min(0, Math.max(100 - full, 50 - centre * full))}%`

type Where = (p: TimePerson, w: Years) => Was[]
/** Где был — по своим записям, а нет их — по родне. Один расчёт на карту, список мест и карточку */
function useWhere(ix: Lookup, by: Map<Id, TimePerson>): Where {
  return useMemo(() => {
    const inside = insideOf(ix.places)
    return (p, w) => { const own = whereabouts(p, w, inside); return own.length ? own : kinHome(p, w, by, id => kin.P[id]) }
  }, [ix, by])
}

export function TimePage() {
  const t = useT(), {ix} = useIndex(), q = useTimeQuery(ix?.index.built ?? '', {skip: !ix})
  useEffect(() => { document.title = `${t('tm_title')} — ${t('site')}` }, [t])
  if (q.isError) return <Status state="error" />
  if (!ix || !q.data) return <Status state="loading" />
  return <Time ix={ix} file={q.data} />
}

export function Time({ix, file}: {ix: Lookup; file: TimeFile}) {
  const t = useT(), lang = useLang(), me = useMe(), [params, setParams] = useSearchParams()
  const of = params.get('of') ?? 'me', siblings = params.get('sib') === '1', picked = params.get('p')
  const by = useMemo(() => new Map(file.people.map(p => [p.id, p])), [file])
  const where = useWhere(ix, by)
  const {roots, note} = rootsOf(kin, me, of)
  const [root, second] = roots, last = THIS_YEAR
  const line = useMemo(() => new Set([root, second].flatMap(r => (r ? [...lineage(kin, r, siblings)] : []))), [root, second, siblings])
  const born = root ? by.get(root)?.born?.year : undefined
  const asked = Number(params.get('y')), start = born ? born - 50 : 1940
  const y = Number.isInteger(asked) && asked >= 1000 && asked <= last ? asked : start
  const first = Math.min(y, ...[...line].flatMap(id => by.get(id)?.born?.year ?? []))
  const scale = periods(first, last), at = scale.findIndex(x => x.to >= y), w = scale[at]

  const set = (patch: Record<string, string | null>) => setParams(old => {
    for (const [k, v] of Object.entries(patch)) if (v === null) old.delete(k); else old.set(k, v)
    return old
  }, {replace: true, preventScrollReset: true})
  const go = (i: number) => set({y: String(scale[i].from)})
  const pick = (id: Id) => { const slug = kin.P[id].x.slug; set({p: slug === picked ? null : slug, at: null}) }
  const spot = ix.placeBySlug.get(params.get('at') ?? '')?.id
  const pickPlace = (id: Id) => set({at: id === spot ? null : ix.places.get(id)!.slug, p: null})

  const states = new Map([...line].flatMap(id => { const p = by.get(id); return p ? [[id, stateIn(p, w)] as const] : [] }))
  const shown = [...states].filter(([, s]) => s !== 'nodate' && s !== 'hidden').map(([id]) => id)
  const nodate = [...states].filter(([, s]) => s === 'nodate').map(([id]) => id)
  const alive = shown.filter(id => states.get(id) === 'alive').length, there = shown.filter(id => states.get(id) !== 'unknown')
  const person = picked ? by.get(kin.bySlug[picked] ?? '') : undefined
  const homes = families(shown, file, by, w, parents), folk = there.map(id => by.get(id)!)
  const here = (id: Id) => spot !== undefined && there.includes(id) && where(by.get(id)!, w).some(x => x.place === spot)
  const tile = (id: Id) => <Tile key={id} p={by.get(id)!} state={states.get(id)!} w={w} ix={ix} me={me} on={id === person?.id} here={here(id)} onPick={pick} />

  const name = (id: Id) => nameIn(ix.people.get(id)!.names, lang)

  return <div className="tm" key={lang}>
    <h1 className="page-title">{t('tm_title')}</h1>
    <Whose me={me} of={of} siblings={siblings} set={set} ix={ix} />
    {!me && <section className="card tm-who"><h2><Icon name="person" />{t('tm_who')}</h2><p className="life">{t('set_me_hint')}</p>
      <PersonSearch people={tree() ?? []} placeholder={t('set_me_find')} onPick={setMe} /></section>}
    {note === 'no_spouse' && <p className="card status">{t('tm_no_spouse')}</p>}
    {root && <>
      <section className="card tm-scale">
        <button className="btn tonal" disabled={at === 0} onClick={() => go(at - 1)}>← {t('tm_earlier')}</button>
        <b className="tm-years">{w.from}–{w.to}</b>
        <button className="btn tonal" disabled={at === scale.length - 1} onClick={() => go(at + 1)}>{t('tm_later')} →</button>
        <input type="range" min={0} max={scale.length - 1} value={at} aria-label={t('tm_years')} aria-valuetext={`${w.from}–${w.to}`}
          onChange={e => go(Number(e.target.value))} />
        <span className="life">{t('tm_count', alive)}{there.length > alive && ` · ${t('tm_count_likely', there.length - alive)}`}{shown.some(id => states.get(id) !== 'alive' || isApprox(by.get(id)!)) && ` · ${t('tm_dashed')}`}</span>
      </section>
      <div className="tm-cols">
      <div className="tm-side">
      {picked && <PersonCard key={picked} p={person} state={person && stateIn(person, w)} w={w} ix={ix} file={file} me={me} where={where} close={() => set({p: null})} />}
      {there.length > 0 && <WherePart people={folk} w={w} ix={ix} file={file} where={where}
        person={person?.id} place={spot} onPerson={pick} onPlace={pickPlace} />}
      <Shots people={folk} w={w} name={name} onPerson={pick} />
      <Views places={folk.flatMap(p => where(p, w).flatMap(x => x.place ?? []))} w={w} ix={ix} />
      </div>
      <div className="tm-tree">
      {shown.length > 0 && <p className="note">{t('tm_boxes')}</p>}
      <div className="tm-branches">{branches(homes, kin, roots).map(b => <section key={b.head} className="tm-families">
        <h2>{t('tm_branch', name(b.head))} <Kin me={me} id={b.head} /></h2>
        {b.homes.map(({family: f, path, beside}) => <div key={f.key} className="card tm-family">
          {f.adults.length > 0 && <div className="tm-row">{f.adults.map(tile)}</div>}
          {f.pair && f.pair.basis !== 'card' && <p className="tm-guess">{f.pair.year ? t('tm_pair_by', f.pair.year) : t('tm_pair_unknown')}</p>}
          {f.children.length > 0 && <div className="tm-row kids">{f.children.map(tile)}</div>}
          {beside ? <p className="tm-guess">{t('tm_beside', name(beside))}</p> : path.length > 0 && <p className="tm-guess">{t('tm_path', path.map(name).join(' → '))}</p>}
        </div>)}
      </section>)}</div>
      {!shown.length && <p className="card status">{t('tm_nobody')}</p>}
      {nodate.length > 0 && <section className="card tm-nodate"><h2>{t('tm_nodate')}</h2><div className="tm-row">{nodate.map(tile)}</div></section>}
      {lang !== 'ru' && <p className="note">{t('ru_note')}</p>}
      <Events title={t('tm_events')} rows={familyEvents(shown, file, w, parents)} w={w} ix={ix} names />
      </div></div>
    </>}
  </div>
}

type Set = (patch: Record<string, string | null>) => void
function Whose({me, of, siblings, set, ix}: {me: Id | null; of: string; siblings: boolean; set: Set; ix: Lookup}) {
  const t = useT(), lang = useLang(), [other, setOther] = useState(false)
  const main = me && mainSpouse(kin, me), rest = me ? kin.P[me].s.filter(id => id !== main && kin.P[id]) : []
  const someone = personOf(kin, of)
  const name = (id: Id) => nameIn(ix.people.get(id)!.names, lang)
  const chip = (value: string, text: string) => <button key={value} className={`chip${of === value ? ' active' : ''}`} aria-pressed={of === value}
    onClick={() => { setOther(false); set({of: value === 'me' ? null : value}) }}>{text}</button>
  return <section className="tm-whose">
    <div className="tm-chips">
      {me && <>{chip('me', t('tm_mine'))}
        {chip('spouse', t(main && kin.P[main].g === 'M' ? 'tm_husband' : main ? 'tm_wife' : 'tm_spouse'))}
        {rest.map(id => chip(kin.P[id].x.slug, t('tm_line_of', name(id))))}
        {chip('both', t('tm_both'))}</>}
      <button className={`chip${someone && !rest.includes(someone) ? ' active' : ''}`} aria-expanded={other} onClick={() => setOther(!other)}>
        {someone && !rest.includes(someone) ? t('tm_line_of', name(someone)) : t('tm_other')}</button>
    </div>
    {other && <PersonSearch autoFocus people={tree() ?? []} placeholder={t('tm_find')}
      onPick={id => { setOther(false); set({of: kin.P[id].x.slug}) }} />}
    {me && <label className="set-check"><input type="checkbox" checked={siblings} onChange={e => set({sib: e.target.checked ? '1' : null})} /> {t('tm_siblings')}</label>}
  </section>
}

/** Лицо в кружке: вырезка — целиком, со снимка — по рамке лица. Дорисовывать нечем и незачем: нет снимка — инициалы */
function Portrait({photo, id, ix}: {photo?: TimePhoto; id: Id; ix: Lookup}) {
  const lang = useLang(), p = ix.people.get(id)!, [size, setSize] = useState<[number, number]>()
  if (!photo) return <span className={`tm-face ph c${p.color ?? 0}`} aria-hidden="true">{p.initials ? nameIn(p.initials, lang) : '?'}</span>
  if (!photo.box) return <span className="tm-face"><img className="whole" src={photo.url} alt="" loading="lazy" /></span>
  const [x1, y1, x2, y2] = photo.box
  let style: CSSProperties = {visibility: 'hidden'}
  if (size) {
    const side = Math.min(Math.max((x2 - x1) * size[0], (y2 - y1) * size[1]) * 1.6, ...size), [wide, high] = size.map(n => n / side * 100)
    style = {width: `${wide}%`, height: `${high}%`, left: shift((x1 + x2) / 2, wide), top: shift((y1 + y2) / 2, high)}
  }
  return <span className="tm-face"><img src={photo.url} alt="" style={style} onLoad={e => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} /></span>
}

function useAge() {
  const t = useT(), lang = useLang()
  return (p: TimePerson, w: Years): string | null => {
    const age = ageIn(p, w)
    if (!age) return null
    return (isApprox(p) ? '≈ ' : '') + t(`tm_age_${plural(lang, age[1])}`, age[0] === age[1] ? age[1] : `${age[0]}–${age[1]}`) + (p.born?.spread ? ` (±${p.born.spread})` : '')
  }
}

/** «Родился в 1938» — если это было в эти годы; «умер в 1940» — тоже. Более позднего года не называем */
function useLifeNotes() {
  const t = useT()
  return (p: TimePerson, w: Years): string[] => {
    const g = kin.P[p.id].g === 'F' ? 'f' : 'm', out: string[] = []
    if (p.born?.basis === 'card' && p.born.year >= w.from) out.push(t(`tm_born_${g}`, (p.born.approx ? '≈ ' : '') + p.born.year))
    if (p.died && p.died.year <= w.to) out.push(t(`tm_died_${g}`, (p.died.approx ? '≈ ' : '') + p.died.year))
    return out
  }
}

/** Точных записей о нём за эти годы уже нет */
function useFate() {
  const t = useT()
  return (id: Id, state?: State): string | null => (state === 'unknown' ? t('tm_fate') : state === 'likely' ? t(`tm_likely_${kin.P[id].g === 'F' ? 'f' : 'm'}`) : null)
}

function usePhotoNote() {
  const t = useT()
  return (got: ReturnType<typeof portrait>): string | null => !got || !got.far && !got.photo.guess ? null : t(got.photo.approx ? 'tm_photo_years' : 'tm_photo_year', shotYear(got.photo, t))
}

interface TileProps { p: TimePerson; state: State; w: Years; ix: Lookup; me: Id | null; on: boolean; here: boolean; onPick: (id: Id) => void }
function Tile({p, state, w, ix, me, on, here, onPick}: TileProps) {
  const lang = useLang(), age = useAge(), notes = useLifeNotes(), photoNote = usePhotoNote(), fate = useFate(), got = state === 'nodate' ? null : portrait(p, w)
  const lines = [state === 'nodate' ? null : age(p, w), ...(state === 'nodate' ? [] : notes(p, w)), fate(p.id, state)].filter(Boolean)
  return <button className={`tm-tile${isApprox(p) || state === 'likely' ? ' approx' : ''}${state === 'unknown' ? ' faint' : ''}${on ? ' on' : ''}${here ? ' here' : ''}`} aria-pressed={on} onClick={() => onPick(p.id)}>
    <Portrait photo={got?.photo} id={p.id} ix={ix} />
    <span className="tm-text"><b>{nameIn(ix.people.get(p.id)!.names, lang)}</b>
      <Kin me={me} id={p.id} />
      {lines.map(s => <span key={s}>{s}</span>)}
      {got?.far && <small>{photoNote(got)}</small>}</span>
  </button>
}

function Kin({me, id}: {me: Id | null; id: Id}) {
  const t = useT()
  const term = me && (id === me ? t('kin_self') : relation(me, id)?.term?.nom)
  return term ? <span className="tm-kin">{term}</span> : null
}

function PersonCard({p, state, w, ix, file, me, where, close}: {p?: TimePerson; state?: State; w: Years; ix: Lookup; file: TimeFile; me: Id | null; where: Where; close: () => void}) {
  const t = useT(), lang = useLang(), href = useLinks(), age = useAge(), notes = useLifeNotes(), photoNote = usePhotoNote(), fate = useFate()
  const x = p && ix.people.get(p.id), box = useRef<HTMLElement>(null)
  useEffect(() => {  // нажали внизу страницы — карточка вверху: прокручиваем к её началу, если его не видно
    const top = box.current?.getBoundingClientRect().top ?? 0
    if (top < 0 || top > innerHeight) void box.current?.scrollIntoView({block: 'start'})
  }, [])
  if (!p || !x) return null
  const shut = <button className="btn tonal small tm-close" onClick={close}>{t('lb_close')}</button>
  const name = <h2><Link to={href.person(x.slug)}>{nameIn(x.names, lang)}</Link></h2>
  if (!state || state === 'nodate' || state === 'hidden')  // не говорим, почему: «ещё не родился» и «уже умер» — тоже сведения из других лет
    return <section className="card tm-person" ref={box}>{shut}<div>{name}<p className="life">{t('tm_not_here')}</p></div></section>
  const got = portrait(p, w), {work, now, before} = personEvents(p, file, w, parents), home = where(p, w), extra = undated(p, w)
  return <section className="card tm-person" ref={box}>
    {shut}
    <div className="tm-head"><Portrait photo={got?.photo} id={p.id} ix={ix} />
      <div>{name}<Kin me={me} id={p.id} />
        <span>{[age(p, w), ...notes(p, w), fate(p.id, state)].filter(Boolean).join(' · ')}</span>
        {isApprox(p) && <small>{t(!p.born ? 'tm_basis_none' : p.born.basis === 'card' ? 'tm_basis_card' : 'tm_basis_kin', p.born?.spread ?? '')}</small>}
        {got?.far && <small>{photoNote(got)}</small>}</div></div>
    <Part title={t('tm_lived')}>{home.length > 0 ? <ul>{home.map(x => <Home key={x.key} id={p.id} x={x} w={w} ix={ix} file={file} />)}</ul> : <p className="life">{t('tm_unknown')}</p>}</Part>
    <Part title={t('tm_work')}>{work.length > 0 ? <EventList rows={work} w={w} /> : <p className="life">{t('tm_unknown')}</p>}</Part>
    <Events title={t('tm_now')} rows={now} w={w} ix={ix} />
    <Shots people={[p]} w={w} name={id => nameIn(ix.people.get(id)!.names, lang)} inside />
    {extra && <figure className="tm-extra"><Portrait photo={extra} id={p.id} ix={ix} /><figcaption>{t('tm_photo_undated')}</figcaption></figure>}
    {before.length > 0 && <details><summary>{t('tm_before', before.length)}</summary><EventList rows={before} w={w} /></details>}
  </section>
}

const Part = ({title, children}: {title: string; children: ReactNode}) => <div className="tm-part"><h3>{title}</h3>{children}</div>

function Home({id: who, x, w, ix, file}: {id: Id; x: Was; w: Years; ix: Lookup; file: TimeFile}) {
  const lang = useLang(), href = useLinks(), note = useWasNote(), states = x.place ? statesIn(file, x.place, w) : []
  const link = (id: Id) => { const p = ix.places.get(id); return p && <Link key={id} to={href.place(p.slug)}>{nameIn(p.names, lang)}</Link> }
  return <li>{x.place ? link(x.place) : x.name}{x.at.map(id => <span key={id}> · {link(id)}</span>)}{' '}
    <span className="life">{note(x, who, w)}{states.length > 0 && ` · ${states.map(n => nameIn(file.states[n], lang)).join(' → ')}`}</span></li>
}

function When({e, w}: {e: TimeEvent; w: Years}) {
  const t = useT(), lang = useLang()
  return <span className="tm-when">{ongoing(e, w) ? t('tm_since', e.from) : fmtGed(e.date + (e.words && lang === 'ru' ? ` (${e.words})` : ''), lang)}</span>
}
function EventText({e, w}: {e: TimeEvent; w: Years}) {
  const t = useT(), lang = useLang()
  return <><Md text={eventText(e, w, lang)} />{e.low && <span className="life"> ({t('tm_low')})</span>}</>
}
const EventList = ({rows, w}: {rows: TimeEvent[]; w: Years}) =>
  <ul className="tm-events">{rows.map((e, i) => <li key={i}><When e={e} w={w} /><span><EventText e={e} w={w} /></span></li>)}</ul>  // eslint-disable-line react/no-array-index-key

function Events({title, rows, w, ix, names}: {title: string; rows: Told[]; w: Years; ix: Lookup; names?: boolean}) {
  const t = useT(), lang = useLang(), href = useLinks(), [all, setAll] = useState(false)
  const who = (id: Id) => { const p = ix.people.get(id)!; return <Link to={href.person(p.slug)}>{nameIn(p.names, lang)}</Link> }
  const what = (r: Told) => {
    if (r.kind === 'event') return <>{names && <>{who(r.id)}: </>}<EventText e={r.event!} w={w} /></>
    if (r.pair) return <>{who(r.pair.a)} {t('fd_and')} {who(r.pair.b)} — {t('ev_marriage').toLowerCase()}</>
    return <>{who(r.id)} — {t(`${r.kind}_${kin.P[r.id].g === 'F' ? 'f' : 'm'}`).toLowerCase()}</>
  }
  const body = rows.length ? <ul className="tm-events">{(all ? rows : rows.slice(0, SHORT)).map((r, i) => <li key={i} /* eslint-disable-line react/no-array-index-key */>
    {r.event ? <When e={r.event} w={w} /> : <span className="tm-when">{r.date ? fmtGed(r.date, lang) : r.year}</span>}<span>{what(r)}</span></li>)}</ul>
    : <p className="life">{t('tm_no_events')}</p>
  const more = rows.length > SHORT && <button className="btn tonal small" aria-expanded={all} onClick={() => setAll(!all)}>{all ? t('fd_less') : t('tm_more', rows.length - SHORT)}</button>
  return names ? <section className="card"><h2>{title}</h2>{body}{more}</section> : <Part title={title}>{body}{more}</Part>
}
