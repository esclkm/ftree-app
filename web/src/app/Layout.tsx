// Рамка каждой страницы: шапка с разделами, выбором языка и шестерёнкой «Настройки»; на широком экране — кнопка и панель заметок справа.
// На телефоне разделы, язык и «Настройки» — в выпадающем меню (SiteMenu.tsx).
import {useEffect, useRef} from 'react'
import {Link, NavLink, Outlet, useLocation, useNavigate} from 'react-router'
import type {Lang} from '../data/schema.gen'
import {Icon} from '../components/Icon'
import {Account} from './Account'
import {useLang, useT} from './i18n'
import {LightboxProvider} from './Lightbox'
import {NotesButton, NotesPanel} from './notes/NotesPanel'
import {QuoteButton} from './notes/Quote'
import {present, ROW} from './sections'
import {SiteMenu} from './SiteMenu'
import {LANGS} from './ui'
import {useIndex, useLinks} from './useIndex'

/** Другая страница — с её начала; первая — там, где её открыл браузер */
function useStartAtTop(path: string) {
  const shown = useRef(path)
  useEffect(() => {
    if (shown.current === path) return
    shown.current = path
    window.scrollTo(0, 0)
  }, [path])
}

export function Layout() {
  const t = useT(), lang = useLang(), href = useLinks(), loc = useLocation(), navigate = useNavigate(), {ix} = useIndex()
  useStartAtTop(loc.pathname)
  // другой язык — тот же адрес с другим языком спереди: /ru/people/x → /es/people/x
  const switchTo = (l: Lang) => navigate(loc.pathname.replace(/^\/\w\w(?=\/|$)/, `/${l}`) + loc.search + loc.hash)
  return <>
    <header className="appbar">
      <Link className="brand" to={href.home}><Icon name="tree" />{t('site')}</Link>
      <nav>
        {present(ROW, ix?.index).map(({label, to, icon}) =>
          <NavLink key={to} to={href.at(to)} title={t(label)} end className={({isActive}) => isActive ? 'on' : undefined}><Icon name={icon} /><span>{t(label)}</span></NavLink>)}
      </nav>
      <div className="actions">
        <NotesButton />
        <select id="lang" aria-label="Language" value={lang} onChange={e => switchTo(e.target.value as Lang)}>
          {LANGS.map(c => <option key={c} value={c}>{c.toUpperCase()}</option>)}
        </select>
        <NavLink className={({isActive}) => 'setlink' + (isActive ? ' on' : '')} to={href.at('/settings')} title={t('set_title')} aria-label={t('set_title')}><Icon name="settings" /></NavLink>
        <Account />
      </div>
      <SiteMenu switchTo={switchTo} />
    </header>
    <LightboxProvider>
      <main>
        <Outlet />
      </main>
      <NotesPanel />
      <QuoteButton />
    </LightboxProvider>
  </>
}

/** Загрузка, «нет такой страницы», ошибка связи — одинаково на всех страницах */
export function Status({state}: {state: 'loading' | 'not_found' | 'error'}) {
  const t = useT()
  return <section className="card status">{t(state === 'loading' ? 'loading' : state === 'not_found' ? 'not_found' : 'load_error')}</section>
}
