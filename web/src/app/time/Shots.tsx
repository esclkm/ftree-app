// Снимки на странице «Машина времени»: каким человек был в эти годы (time.json, shots) и как тогда выглядели места, где жили (gallery.json).
import {useState} from 'react'
import {Icon} from '../../components/Icon'
import type {Id, TimePerson} from '../../data/schema.gen'
import {useGalleryQuery} from '../api'
import {useT} from '../i18n'
import {useLightbox} from '../Lightbox'
import {Md} from '../Md'
import {PhotoGrid} from '../pages/Gallery'
import {shotYear} from '../shotYear'
import type {Lookup} from '../useIndex'
import {shotsIn, type Years} from './time'

/** Снимок места подходит, если снят не дальше стольких лет: деревня за это время почти не меняется */
const PAD = 5, VIEWS = 6, FIRST = 12

/** inside — внутри карточки человека: без рамки и без имён */
export function Shots({people, w, name, onPerson, inside}: {people: TimePerson[]; w: Years; name: (id: Id) => string; onPerson?: (id: Id) => void; inside?: boolean}) {
  const t = useT(), open = useLightbox(), [all, setAll] = useState(false), rows = shotsIn(people, w)
  if (!rows.length || (!inside && rows[0].near > 0)) return null
  const year = (x: typeof rows[number]) => shotYear(x.shot, t)
  const big = rows.map(x => ({src: x.shot.url, caption: <>{year(x)} · {x.ids.map(name).join(', ')}{x.shot.unsure && ` (${t('tm_shot_maybe')})`}{x.shot.text && <> · <Md text={x.shot.text} /></>}</>}))
  const title = t(rows[0].near > 0 ? 'tm_shots_near' : 'tm_shots')
  const list = <><ul className="tm-shots">{(all ? rows : rows.slice(0, FIRST)).map((x, i) => <li key={x.shot.url}>
    <button onClick={() => open(big, i)} aria-label={`${year(x)} · ${x.ids.map(name).join(', ')}`}><img src={x.shot.url} alt="" loading="lazy" /></button>
    <small><b>{year(x)}</b>{x.shot.unsure && ` · ${t('tm_shot_maybe')}`}</small>
    {!inside && <span>{x.ids.map((id, n) => <span key={id}>{n > 0 && ', '}<button onClick={() => onPerson?.(id)}>{name(id)}</button></span>)}</span>}
  </li>)}</ul>
  {rows.length > FIRST && <button className="btn tonal small tm-all" aria-expanded={all} onClick={() => setAll(!all)}>{all ? t('fd_less') : t('tm_more', rows.length - FIRST)}</button>}</>
  return inside ? <div className="tm-part"><h3>{title}</h3>{list}</div> : <section className="card tm-late"><h2><Icon name="pics" />{title}</h2>{list}</section>
}

export function Views({places, w, ix}: {places: Id[]; w: Years; ix: Lookup}) {
  const t = useT(), {data} = useGalleryQuery(ix.index.built), here = new Set(places)
  const far = (y: number) => Math.max(w.from - y, y - w.to, 0)
  const found = (data?.albums ?? []).filter(a => a.kind === 'place' && a.place && here.has(a.place)).flatMap(a => a.photos.filter(p => p.year && far(p.year) <= PAD))
  const photos = [...new Map(found.map(p => [p.url, p])).values()].sort((a, b) => far(a.year!) - far(b.year!)).slice(0, VIEWS)
  return photos.length ? <section className="card tm-late"><h2><Icon name="pics" />{t('tm_views')}</h2><PhotoGrid photos={photos} where={t('tm_views')} /></section> : null
}
