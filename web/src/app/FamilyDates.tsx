// «Ближайшие даты» на главной: дни рождения, годовщины и памятные дни моей семьи на год вперёд. Кто семья и какие дни —
// upcoming.ts; «я» — из «Настроек». «Я» не выбран — одна строка со ссылкой туда, файл дат тогда не качаем.
import {Fragment, useMemo, useState} from 'react'
import {Link} from 'react-router'
import {Icon} from '../components/Icon'
import type {Lang} from '../data/schema.gen'
import {fmtDayMonth} from '../gdate'
import {kin, relation} from '../kin'
import {useMe} from '../me'
import {useDatesQuery} from './api'
import {Face} from './Faces'
import {type FamilyDate, familyOf, localToday, upcoming} from './upcoming'
import {nameIn, useLang, useT} from './i18n'
import {type Lookup, useLinks} from './useIndex'

const SHORT = 5
/** Родство под сомнением: такую родню в датах и сравнениях не показываем */
export const DOUBTFUL = new Set<string | undefined>(['no', 'unlikely', 'possible'])

/** Форма слова при числе: 1 год, 2 года, 5 лет; у языков с двумя формами третья — та же, что вторая */
export function plural(lang: Lang, n: number): 'one' | 'few' | 'many' {
  const form = new Intl.PluralRules(lang).select(n)
  return form === 'one' || form === 'few' ? form : 'many'
}

export function FamilyDates({ix}: {ix: Lookup}) {
  const t = useT(), href = useLinks(), me = useMe()
  return <section className="card fdates">
    <h2><Icon name="event" />{t('fd_title')}</h2>
    {me ? <Dates key={me} me={me} ix={ix} /> : <p className="life"><Link to={href.at('/settings')}>{t('fd_choose')}</Link></p>}
  </section>
}

function Dates({me, ix}: {me: string; ix: Lookup}) {
  const t = useT(), q = useDatesQuery(ix.index.built), [all, setAll] = useState(false)
  const today = localToday()
  const family = useMemo(() => familyOf(kin, me, id => DOUBTFUL.has(ix.people.get(id)?.kinship)), [me, ix])
  const rows = useMemo(() => (q.data ? upcoming(q.data, family, today) : []), [q.data, family, today])
  if (q.isError) return <p className="life">{t('load_error')}</p>
  if (!q.data) return <p className="life">{t('loading')}</p>
  if (!rows.length) return <p className="life">{t('fd_none')}</p>
  return <>
    <ul>{(all ? rows : rows.slice(0, SHORT)).map(d => <Row key={`${d.kind} ${d.ids}`} d={d} me={me} ix={ix} />)}</ul>
    {rows.length > SHORT && <button className="btn tonal small" aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? t('fd_less') : t('fd_more', rows.length - SHORT)}</button>}
  </>
}

function Row({d, me, ix}: {d: FamilyDate; me: string; ix: Lookup}) {
  const t = useT(), lang = useLang(), href = useLinks()
  const count = (key: string, n: number) => t(`${key}_${plural(lang, n)}`, n)
  const ids = [...d.ids].sort((a, b) => Number(b === me) - Number(a === me))  // свадьба: сначала «вы»
  const people = ids.flatMap(id => ix.people.get(id) ?? [])
  const and = ` ${t('fd_and')} `
  // свадьба: «отец и мать», своя — «вы и жена»
  const who = ids.map(id => (id !== me ? relation(me, id)?.term?.nom : t(ids.length > 1 ? 'kin_you' : 'kin_self').toLowerCase()))
  return <li className={d.days === 0 ? 'now' : undefined}>
    <span className="fd-when"><b>{d.days === 0 ? t('fd_today') : d.days === 1 ? t('fd_tomorrow') : count('fd_in', d.days)}</b>
      <time dateTime={d.on}>{fmtDayMonth(d.on, lang)}</time></span>
    <span className="fd-who">
      <span>{people.map((p, i) => <Fragment key={p.id}>{i > 0 && and}
        <Link to={href.person(p.slug)}><Face p={p} />{nameIn(p.names, lang)}</Link></Fragment>)}</span>
      <span className="life">{who.filter(Boolean).join(and)}</span></span>
    <span className="fd-what">{d.years ? count(`fd_${d.kind}`, d.years) : t(`fd_${d.kind}`)}</span>
  </li>
}
