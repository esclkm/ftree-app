// Вход в шапке каждой страницы: гостю — «Войти» (страница /login: через Google или по имени и паролю), вошедшему — меню: кто он,
// подтверждён ли доступ, «Выйти». Кто вошёл, говорит сервер (GET /api/notes) — тем же ответом живёт и отправка заметок.
import {useEffect, useMemo, useRef} from 'react'
import {Link, useLocation} from 'react-router'
import {Icon} from '../components/Icon'
import {Popover} from '../components/Popover'
import {type Me, useSenderQuery} from './api'
import {useLang, useT} from './i18n'
import {useIndex, useLinks} from './useIndex'

const to = (path: string, back: string): string => `${path}?back=${encodeURIComponent(back)}`
/** Адреса входа и выхода; после них человек возвращается на ту же страницу */
export function useLogin() {
  const {pathname, search, hash} = useLocation(), back = pathname + search + hash
  return useMemo(() => ({page: to('/login', back), google: to('/login/google', back), hello: to('/login/hello', back), out: to('/logout', back)}), [back])
}

export function Account() {
  const t = useT(), {data: me, isLoading, isError, refetch} = useSenderQuery(), login = useLogin(), {pathname} = useLocation()
  // Не ответил или ответил не сервер входа (сеть гостиницы подсунула свою страницу) — на следующей странице спросить ещё раз
  const unsure = isError || me?.who === 'none', asked = useRef(pathname)
  useEffect(() => {
    if (asked.current === pathname) return
    asked.current = pathname
    if (unsure) void refetch()
  }, [pathname, unsure, refetch])
  if (isLoading || me?.who === 'none') return null
  if (!me || me.who === 'guest') return <a className="account-btn" href={login.page}><Icon name="person" />{t('a_login')}</a>
  return <LoggedIn me={me} />
}

function LoggedIn({me}: {me: Me}) {
  const t = useT(), login = useLogin(), {ix} = useIndex(), href = useLinks(), lang = useLang()
  const person = me.person ? ix?.people.get(me.person) : undefined, name = person && (person.names[lang] ?? person.names.ru)
  const google = me.google && <><a className="btn tonal" href={login.google}>{t('s_google')}</a>{me.on && <p className="account-hint">{t('s_seen')}</p>}</>
  const label = name ? name.split(' ')[0] : me.mail?.split('@')[0] ?? t('a_menu')  // по паролю имени нет — «Вы вошли»
  return <Popover icon="person" title={t('a_menu')} label={label} className="account">
    {me.who === 'linked' && <p>{person ? <Link to={href.person(person.slug)}><b>{name}</b></Link> : <b>{me.mail}</b>}</p>}
    {me.who !== 'linked' && me.mail && <p><b>{me.mail}</b></p>}
    {me.who === 'password' && <p>{t('a_password')}</p>}
    {me.who !== 'linked' && me.mail && <p>{t(me.granted ? 'a_granted' : 'a_wait')}</p>}
    {me.told === false && <a className="btn tonal" href={login.hello}>{t('a_hello')}</a>}
    {(me.granted || (me.who === 'password' && !me.mail)) && google}
    <a className="btn tonal" href={login.out}>{t('a_out')}</a>
  </Popover>
}
