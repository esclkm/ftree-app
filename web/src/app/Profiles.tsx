// «В соцсетях» у человека: последние фото из Инстаграма и ссылка на Фейсбук. Только взрослые — отбирает выгрузка
// (site_data/profiles.py); видят владелец и вошедшие через Google с привязанной почтой — остальным хостинг файла не даёт, и раздела нет.
// До нажатия к Инстаграму не уходит ни одного запроса; после — его собственное окошко, на нашем сайте ничего не хранится.
// Закрыт ли профиль и открылся ли Инстаграм вообще, из чужого окошка не узнать — поэтому ссылка и пояснение есть всегда.
import {type ReactNode, useEffect, useState} from 'react'
import {Icon} from '../components/Icon'
import {useProfilesQuery} from './api'
import {useT} from './i18n'

const SLOW = 15_000  // обычно открывается до 10 секунд
// ready — окошко открылось, но фото в нём появляются ещё через несколько секунд, а у закрытого профиля Инстаграм пишет,
// что ссылка не работает (проверено 23.12.2026). Сигнала об этом он не даёт — поэтому подсказка остаётся над окошком.
export const embedUrl = (name: string) => `https://www.instagram.com/${encodeURIComponent(name)}/embed/`

export function Profiles({id, v}: {id: string; v: string}) {
  const t = useT(), me = useProfilesQuery(v).data?.[id]
  const instagram = me?.instagram ?? [], facebook = me?.facebook ?? []
  if (!instagram.length && !facebook.length) return null
  return <section className="card social">
    <h2><Icon name="person" />{t('social')}</h2>
    {instagram.map(name => <Instagram key={name} name={name} several={instagram.length > 1} />)}
    {facebook.map((name, i) => <p key={name}>
      <Out href={`https://www.facebook.com/${name}`}>{t('fb_open')}{facebook.length > 1 && ` (${i + 1})`}</Out></p>)}
    <p className="social-note">{t('social_note')}</p>
  </section>
}

function Out({href, children}: {href: string; children: ReactNode}) {
  return <a href={href} target="_blank" rel="noreferrer noopener">{children}</a>
}

function Instagram({name, several}: {name: string; several: boolean}) {
  const t = useT()
  const [open, setOpen] = useState(false)
  return <div className="insta">
    {open ? <InstagramFrame name={name} />
      : <button type="button" className="btn tonal" onClick={() => setOpen(true)}><Icon name="pics" />{t('ig_show')}{several && ` — @${name}`}</button>}
    <p><Out href={`https://www.instagram.com/${encodeURIComponent(name)}/`}>{t('ig_open')}{several && ` — @${name}`}</Out></p>
  </div>
}

export function InstagramFrame({name}: {name: string}) {
  const t = useT()
  const [state, setState] = useState<'loading' | 'slow' | 'ready'>('loading')
  useEffect(() => {
    const timer = setTimeout(() => setState(s => s === 'loading' ? 'slow' : s), SLOW)
    return () => clearTimeout(timer)
  }, [])
  return <div className="insta-box" aria-busy={state === 'loading'}>
    <p className="insta-wait" role="status">{t({loading: 'ig_loading', slow: 'ig_slow', ready: 'ig_ready'}[state])}</p>
    <iframe src={embedUrl(name)} title={t('ig_frame')} referrerPolicy="no-referrer" onLoad={() => setState('ready')}
      sandbox="allow-scripts allow-same-origin allow-popups allow-popups-to-escape-sandbox" />
  </div>
}
