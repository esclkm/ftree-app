// «Кто где был» на странице «Машина времени»: карта, места с людьми, переезды, «где был, неизвестно». Выбор — общий со страницей:
// человек — p в адресе, место — at. Совпали место и годы — это не «были знакомы», так нигде и не пишем.
import {lazy, Suspense, useEffect, useRef, useState} from 'react'
import {Link} from 'react-router'
import {Icon} from '../../components/Icon'
import type {Id, TimeFile, TimePerson, TimeSpot} from '../../data/schema.gen'
import {kin} from '../../kin'
import {nameIn, useLang, useT} from '../i18n'
import {type Lookup, useLinks} from '../useIndex'
import type {Years} from './time'
import type {Arrow, Dot} from './mapGroups'
import {byPlace, type Here, type Span, spotKey, statesIn, trips, type Was} from './where'

const TimeMap = lazy(() => import('./TimeMap'))
/** Чем человек был занят в этом месте — слова вида записи; место жительства и «Линия жизни» в пояснении не нуждаются */
const SAY = new Set(['ev_birth', 'ev_child', 'ev_death', 'ev_marriage', 'ev_war', 'ev_occupation', 'ev_education', 'ev_kin'])

export function useYears() {
  const t = useT()
  return (s: Span, approx?: boolean) => (approx ? '≈ ' : '') + (s.open ? t('tm_since', s.from) : s.to ? `${s.from}–${s.to}` : String(s.from))
}

/** «с 1928» · «1937 · родился ребёнок» · «предположительно: жил здесь до этого (1923), записи за 1936–1940 нет». Одна подпись и в списке мест,
 *  и в карточке человека. «Временно» — о службе и отъезде; у работы и учёбы сказано только, что это работа и учёба */
export function useWasNote() {
  const t = useT(), years = useYears()
  return (x: Was, id: Id, w: Years): string => {
    if (x.kin) return t('tm_by_kin', `${w.from}–${w.to}`)
    const when = x.spans.map(s => years(s, x.approx)).join(', ')
    if (x.carried) return t(`tm_carried_${kin.P[id]?.g === 'F' ? 'f' : 'm'}`, when, `${w.from}–${w.to}`)
    return [when, x.kind === 'temp' && !['ev_occupation', 'ev_education'].includes(x.basis) && t('tm_temp'), SAY.has(x.basis) && t(x.basis).toLowerCase(), x.unsure && t('tm_presumed')].filter(Boolean).join(' · ')
  }
}

/** Карту грузим, когда до неё долистали: Leaflet и картинки карты нужны не всем */
function useSeen() {
  const ref = useRef<HTMLDivElement>(null), [seen, setSeen] = useState(false)
  useEffect(() => {
    if (!ref.current || typeof IntersectionObserver === 'undefined') return
    const eye = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { setSeen(true); eye.disconnect() } }, {rootMargin: '300px'})
    eye.observe(ref.current)
    return () => eye.disconnect()
  }, [])
  return [ref, seen] as const
}

interface Props { people: TimePerson[]; w: Years; ix: Lookup; file: TimeFile; where: (p: TimePerson, w: Years) => Was[]; person?: Id; place?: Id; onPerson: (id: Id) => void; onPlace: (id: Id) => void }
export function WherePart({people, w, ix, file, where, person, place, onPerson, onPlace}: Props) {
  const t = useT(), lang = useLang(), href = useLinks(), note = useWasNote(), years = useYears(), [ref, seen] = useSeen()
  const {places, unknown} = byPlace(people, w, where), moves = trips(people, w)
  const who = (id: Id) => nameIn(ix.people.get(id)!.names, lang)
  const spot = (s: TimeSpot) => (s.place ? nameIn(ix.places.get(s.place)!.names, lang) : s.name!)
  const lit = (g: {place?: Id; people: Here[]}) => (place ? g.place === place : g.people.some(x => x.id === person))
  const at = (id?: Id): [number, number] | null => { const p = id && ix.places.get(id); return p && p.lat !== undefined && p.lng !== undefined ? [p.lat, p.lng] : null }
  const names = (ids: Id[]) => ids.map((id, i) => <span key={id}>{i > 0 && ', '}<button aria-pressed={person === id} onClick={() => onPerson(id)}>{who(id)}</button></span>)
  const dots: Dot[] = places.flatMap(g => { const c = at(g.place)
    return c ? [{id: g.place!, at: c, name: spot(g), people: g.people.map(x => x.id), guess: g.people.every(x => x.was.carried || x.was.unsure), on: lit(g)}] : [] })
  const mapped = new Set(dots.map(d => d.id))
  const arrows: Arrow[] = moves.flatMap(m => (m.a.place && m.b.place && mapped.has(m.a.place) && mapped.has(m.b.place)
    ? [{key: m.key, a: m.a.place, b: m.b.place, temp: m.kind === 'temp', on: person !== undefined && m.people.includes(person),
      label: `${spot(m.a)} → ${spot(m.b)}, ${years(m.when, m.approx)}`}] : []))
  return <section className="card tm-where">
    <h2>{t('tm_where')}</h2>
    {dots.length > 0 && <div className="tm-map-box" ref={ref}>{seen && <Suspense fallback={null}><TimeMap dots={dots} arrows={arrows} focus={person} onPick={onPlace} /></Suspense>}</div>}
    {dots.length > 0 && <p className="tm-legend">{t('tm_map_legend')}{arrows.length > 0 && `. ${t('tm_map_lines')}`}</p>}
    {moves.length > 0 && <><h3>{t('tm_moves')}</h3><ul className="tm-events">{moves.map(m => <li key={m.key} className={person && m.people.includes(person) ? 'on' : undefined}>
      <span className="tm-when">{years(m.when, m.approx)}</span>
      <span><b>{spot(m.a)} → {spot(m.b)}</b>{m.kind && ` · ${t(`tm_move_${m.kind}`)}`}{m.unsure && ` · ${t('tm_presumed')}`}<br />{names(m.people)}</span></li>)}</ul></>}
    <h3>{t('tm_places')}</h3>
    <ul className="tm-places">{places.map(g => { const pl = g.place && ix.places.get(g.place), now = g.place ? statesIn(file, g.place, w) : []
      return <li key={spotKey(g)} className={lit(g) ? 'on' : undefined}>
        <div className="tm-place">{pl ? <button aria-pressed={place === g.place} onClick={() => onPlace(g.place!)}><Icon name="place" />{spot(g)}</button> : <b>{g.name}</b>}
          {pl && place === g.place && <Link to={href.place(pl.slug)}>{t('gal_place_page')}</Link>}
          {now.length > 0 && <small>{now.map(n => nameIn(file.states[n], lang)).join(' → ')}</small>}</div>
        <ul>{g.people.map(x => <li key={x.id} className={x.was.carried || x.was.unsure ? 'guess' : undefined}>
          <button aria-pressed={person === x.id} onClick={() => onPerson(x.id)}>{who(x.id)}</button> <small>{note(x.was, x.id, w)}</small></li>)}</ul></li> })}</ul>
    {unknown.length > 0 && <p className="tm-lost">{t('tm_where_unknown')}: {names(unknown)}</p>}
  </section>
}
