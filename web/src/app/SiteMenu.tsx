// Меню телефона: кнопка с названием нынешнего раздела и список разделов под шапкой. На широком экране скрыто (_appbar.scss).
import {type FocusEvent, useEffect, useId, useRef, useState} from 'react'
import {Link, useLocation} from 'react-router'
import {Icon} from '../components/Icon'
import type {Lang} from '../data/schema.gen'
import {useLang, useT} from './i18n'
import {GROUPS, present, SECTIONS, sectionOf, SETTINGS} from './sections'
import {LANGS} from './ui'
import {useIndex, useLinks} from './useIndex'

export function SiteMenu({switchTo}: {switchTo: (lang: Lang) => void}) {
  const t = useT(), lang = useLang(), href = useLinks(), {pathname, key} = useLocation(), id = useId(), {ix} = useIndex()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null)
  const now = sectionOf(pathname), label = now && t(now.label)
  /** Закрыть и вернуть фокус на кнопку */
  const close = () => { setOpen(false); button.current?.focus() }

  useEffect(() => setOpen(false), [key])  // перешли на другую страницу, в том числе кнопкой «назад»
  useEffect(() => {
    if (!open) return
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    const wide = window.matchMedia('(min-width: 701px)')  // $phone в _mixins.scss; повернули телефон — меню на экране нет
    const hide = () => setOpen(false)
    document.addEventListener('click', outside); document.addEventListener('keydown', esc); wide.addEventListener('change', hide)
    return () => { document.removeEventListener('click', outside); document.removeEventListener('keydown', esc); wide.removeEventListener('change', hide) }
  }, [open])
  // клавишей Tab ушли за край списка — закрыть, иначе фокус окажется на странице под ним
  const left = (e: FocusEvent) => { if (e.relatedTarget && !box.current?.contains(e.relatedTarget)) setOpen(false) }

  const item = (s: {label: string; to: string; icon: string}) =>
    <Link to={href.at(s.to)} className={s === now ? 'on' : undefined} aria-current={s === now ? 'page' : undefined} onClick={close}>
      <Icon name={s.icon} />{t(s.label)}
    </Link>
  return <div className="menu" ref={box} onBlur={left}>
    <button ref={button} className="menu-btn" aria-expanded={open} aria-controls={open ? id : undefined}
      aria-label={label ? `${t('nav_menu')}: ${label}` : undefined} onClick={() => setOpen(!open)}>
      <span>{label ?? t('nav_menu')}</span><Icon name="next" />
    </button>
    {open && <>
      <div className="menu-back" onClick={close} />
      <nav className="menu-list" id={id} aria-label={t('nav_menu')}>
        {Object.entries(GROUPS).map(([group, title]) => <section key={group} aria-labelledby={id + group}>
          <h2 id={id + group}>{t(title)}</h2>
          <ul>{present(SECTIONS, ix?.index).filter(s => s.group === group).map(s => <li key={s.to}>{item(s)}</li>)}</ul>
        </section>)}
        <div className="menu-foot">
          <div className="menu-langs" role="group" aria-label={t('set_lang')}>
            {LANGS.map(l => <button key={l} lang={l} aria-pressed={l === lang} onClick={() => { close(); switchTo(l) }}>{l.toUpperCase()}</button>)}
          </div>
          {item(SETTINGS)}
        </div>
      </nav>
    </>}
  </div>
}
