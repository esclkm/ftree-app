// «Лица в одном возрасте»: кнопка у человека и окно, где рядом он и его родня в выбранном возрасте. Есть ли что сравнивать, видно по общему
// списку (ages в index.json); сами снимки — в time.json, он большой и грузится, только когда окно открыли. Расчёт — ages.ts.
import {type KeyboardEvent, useEffect, useMemo, useState} from 'react'
import {createPortal} from 'react-dom'
import {Link} from 'react-router'
import {Icon} from '../../components/Icon'
import type {Id, TimePerson} from '../../data/schema.gen'
import {kin} from '../../kin'
import {useTimeQuery} from '../api'
import {DOUBTFUL, plural} from '../FamilyDates'
import {nameIn, useLang, useT} from '../i18n'
import {Status} from '../Layout'
import {useFocusInside, useLightbox} from '../Lightbox'
import {shotYear} from '../shotYear'
import {type Lookup, useLinks} from '../useIndex'
import {type AgedPhoto, type Choice, choices, cropBox, type Group, photosAt, type Relative, relatives} from './ages'
import './sameAge.scss'

export function SameAge({id, ix}: {id: Id; ix: Lookup}) {
  const t = useT(), [open, setOpen] = useState(false)
  const found = useMemo(() => {
    const ages = (x: Id) => ix.people.get(x)?.ages ?? []
    if (!ages(id).length) return null
    const rows = relatives(kin, id, ix.index.people.filter(p => p.ages).map(p => p.id), x => DOUBTFUL.has(ix.people.get(x)?.kinship))
    const choice = choices(ages(id), rows.map(r => ages(r.id)))
    return choice && {rows, choice}
  }, [id, ix])
  if (!found) return null
  return <>
    <button type="button" className="btn tonal" aria-haspopup="dialog" onClick={() => setOpen(true)}>
      <Icon name="pics" /><span className="long">{t('sa_open')}</span><span className="short">{t('sa_short')}</span></button>
    {open && createPortal(<Box id={id} ix={ix} {...found} close={() => setOpen(false)} />, document.body)}
  </>
}

function Box({id, ix, rows, choice, close}: {id: Id; ix: Lookup; rows: Relative[]; choice: Choice; close: () => void}) {
  const t = useT(), lang = useLang(), {box, tab} = useFocusInside()
  const {data, isError} = useTimeQuery(ix.index.built), [age, setAge] = useState(choice.start)
  const by = useMemo(() => new Map(data?.people.map(p => [p.id, p])), [data])
  useEffect(() => {  // страница под окном не прокручивается
    const was = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.body.style.overflow = was }
  }, [])
  // клавиши — только свои: пока поверх открыт снимок целиком, Esc закрывает его, а не это окно
  const key = (e: KeyboardEvent) => {
    if (e.key === 'Escape') close()
    if (e.key === 'Tab') tab(e.nativeEvent)
  }
  const at = choice.ages.indexOf(age), go = (i: number) => { if (choice.ages[i] !== undefined) setAge(choice.ages[i]) }
  const years = t(`tm_age_${plural(lang, age)}`, age)
  const there = rows.filter(r => photosAt(by.get(r.id)?.photos, age).length)
  const card = (x: Id, self?: true) => <Card key={`${x} ${age}`} p={by.get(x)} id={x} self={self} me={id} age={age} ix={ix} close={close} />
  return <div className="sa-back" onKeyDown={key} onClick={e => { if (e.target === e.currentTarget) close() }}>
    <div className="sa" ref={box} role="dialog" aria-modal="true" aria-labelledby="sa-title" tabIndex={-1}>
      <header>
        <h2 id="sa-title">{t('sa_title')}</h2>
        <button type="button" className="icon-btn sa-x" aria-label={t('lb_close')} onClick={close}>×</button>
        <div className="sa-age">
          <button type="button" className="btn tonal" aria-label={t('sa_younger')} aria-disabled={at === 0} onClick={() => go(at - 1)}>−</button>
          <input type="range" min={0} max={choice.ages.length - 1} value={at} aria-label={t('sa_age')} aria-valuetext={years} onChange={e => go(Number(e.target.value))} />
          <button type="button" className="btn tonal" aria-label={t('sa_older')} aria-disabled={at === choice.ages.length - 1} onClick={() => go(at + 1)}>+</button>
          <output>{years}</output>
        </div>
        <p className="note">{t('sa_note')}</p>
      </header>
      <div className="sa-body">
        {!data ? <Status state={isError ? 'error' : 'loading'} /> : <>
          <section><h3>{nameIn(ix.people.get(id)!.names, lang)}</h3><div className="sa-row">{card(id, true)}</div></section>
          {[...new Set(there.map(r => r.group))].map(g => <section key={g}>
            <h3>{t(`sa_${g satisfies Group}`)}</h3>
            <div className="sa-row">{there.filter(r => r.group === g).map(r => card(r.id))}</div>
          </section>)}
        </>}
      </div>
    </div>
  </div>
}

/** Один человек (сам — без имени: оно над карточкой): ближайший к возрасту снимок, остальные подходящие — стрелками. self — чья это страница: снимка нет — так и пишем */
function Card({p, id, self, me, age, ix, close}: {p?: TimePerson; id: Id; self?: true; me: Id; age: number; ix: Lookup; close: () => void}) {
  const t = useT(), lang = useLang(), href = useLinks(), lightbox = useLightbox(), [i, setI] = useState(0)
  const x = ix.people.get(id)!, name = nameIn(x.names, lang), photos = photosAt(p?.photos, age), n = photos.length, photo = photos[i]
  if (!photo) return <article className="sa-card none"><div className="sa-face">{t('sa_no_photo')}</div></article>
  const old = ({age: [from, to], approx}: AgedPhoto) =>
    (approx || p?.born?.approx || from !== to ? '≈ ' : '') + t(`tm_age_${plural(lang, to)}`, from === to ? to : `${from}–${to}`)
  const term = self ? undefined : kin.relation(me, id, lang)?.term?.nom
  const show = () => lightbox(photos.map(s => ({src: s.whole ?? s.url, caption: [name, term, old(s), shotYear(s, t), s.guess && t('sa_guess')].filter(Boolean).join(' · '),
    faces: s.box ? [{name, box: s.box}] : []})), i)
  return <article className="sa-card">
    <button type="button" className="sa-face" aria-label={t('sa_whole', `${name}, ${old(photo)}`)} onClick={show}><Crop key={photo.url} photo={photo} /></button>
    {n > 1 && <div className="sa-turn">
      <button type="button" aria-label={`${t('lb_prev')}: ${name}`} onClick={() => setI((i + n - 1) % n)}>‹</button>
      <span aria-live="polite">{t('vp_time', i + 1, n)}</span>
      <button type="button" aria-label={`${t('lb_next')}: ${name}`} onClick={() => setI((i + 1) % n)}>›</button>
    </div>}
    {!self && <b><Link to={href.person(x.slug)} onClick={close}>{name}</Link></b>}
    {term && <span>{term}</span>}
    <span className="sa-when">{old(photo)} · {shotYear(photo, t)}</span>
    {photo.guess && <span className="sa-guess">{t('sa_guess')}</span>}
  </article>
}

/** Размеры уже загруженных снимков: двигают возраст — знакомое лицо встаёт сразу, не мигая */
const SIZES = new Map<string, [number, number]>()
/** Вырезка без отдельного файла: снимок сдвинут и увеличен так, что в квадрате — голова и плечи. Размер снимка известен, только когда он
 *  загрузился. Рамки нет — на снимке один человек: показываем его весь, лишнее по краям обрезано */
function Crop({photo}: {photo: AgedPhoto}) {
  const [size, setSize] = useState(SIZES.get(photo.url))
  const img = (style?: object) => <img src={photo.url} alt="" loading="lazy" style={style} className={photo.box ? 'cut' : undefined}
    onLoad={e => { SIZES.set(photo.url, [e.currentTarget.naturalWidth, e.currentTarget.naturalHeight]); setSize(SIZES.get(photo.url)) }} />
  if (!photo.box) return img()
  if (!size) return img({opacity: 0})
  const [w, h] = size, {x, y, side} = cropBox(photo.box, w, h), pct = (v: number) => `${v / side * 100}%`
  return img({width: pct(w), height: pct(h), left: pct(-x), top: pct(-y)})
}
