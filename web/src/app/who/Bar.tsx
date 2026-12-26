// Полоса внизу экрана под снимком «Кто на фото?»: что с ответом и что нажать дальше. Ответа нет — «Пропустить снимок»; есть — «Отправить
// и дальше»: уходит только этот снимок, открывается следующий. Отправляет useSend (notes/Send.tsx) — та же отправка, что у заметок.
// Все отложенные разом отправляют со списка снимков (SendAnswers в pages/Who.tsx).
import {type ReactNode, useCallback, useEffect, useRef, useState} from 'react'
import {Link, useNavigate} from 'react-router'
import {Icon} from '../../components/Icon'
import {useLang, useT} from '../i18n'
import {outgoing} from '../notes/outbox'
import {useSend} from '../notes/Send'
import {useAppDispatch} from '../store'
import {answered, type PhotoAnswer, toNote, whoActions, type WhoPhoto} from './answers'

interface BarProps {
  p: WhoPhoto; a?: PhotoAnswer; coll: string
  prev?: string; next?: {id: string; to: string}; all: string  // адреса соседних снимков того же отбора и всего списка
  waiting: number                                              // сколько других снимков с ответами ещё не отправлено
}

export function Bar({p, a, coll, prev, next, all, waiting}: BarProps) {
  const t = useT(), lang = useLang(), dispatch = useAppDispatch(), navigate = useNavigate()
  const {me, isError, login, sending, done, minutes, send} = useSend()
  const [thanks, setThanks] = useState(''), [tried, setTried] = useState('')  // номера снимков: где сказать «Отправлено» и где — почему не ушло
  const here = useRef('')
  useEffect(() => { here.current = p.id; return () => { here.current = '' } }, [p.id])
  const hush = useCallback(() => setThanks(''), [])
  const note = a ? toNote(p, a, lang, coll) : null
  const go = async () => {
    if (!a || !note) return
    setTried(p.id)
    if (!await send(outgoing({general: '', items: [note]}, lang))) return
    dispatch(whoActions.sent({[p.id]: a}))
    if (here.current !== p.id) return  // пока шло, человек ушёл сам — никуда его не ведём
    setThanks(next?.id ?? p.id)
    if (next) void navigate(next.to)
  }
  const onward = (label: string, main = false) => <Link className={`who-btn${main ? ' yes' : ''}`} to={next?.to ?? all} onClick={hush}>
    {next ? label : t('w_to_all')}{next && <Icon name="next" />}</Link>
  const back = (short: boolean) => prev && <Link className="who-btn who-prev" to={prev} onClick={hush} aria-label={t('w_prev')}><Icon name="prev" />{!short && t('w_prev')}</Link>
  const others = waiting > 0 && <Link to={all} onClick={hush}>{t('w_unsent', waiting)}</Link>

  if (!a) {
    const said = thanks === p.id
    return <section className="who-bar">
      <p className="who-bar-say" role="status">{said && <b className="who-ok"><Icon name="check" />{t('w_thanks')}</b>}{others}</p>
      <div className="who-bar-do">{back(false)}{onward(t('w_skip_photo'), said && !next)}</div>
    </section>
  }
  const faces = p.people.filter(f => a.people[f.n] || (f.status !== 'known' && f.status !== 'skip')).length + a.added.length
  const off = me?.on === false || isError, wait = !off && !sending && minutes > 0, failed = tried === p.id && done && done !== 'sent' && done !== 'limit'
  let hint: ReactNode, main: ReactNode
  if (off) hint = t('w_off')
  else if (wait) hint = t('w_wait', minutes)
  else {
    if (!note) hint = t('w_name_box')
    else if (me) hint = me.mail ? t('s_mail', me.mail) : t('s_why')
    main = me && !me.mail && note ? <a className="who-btn yes" href={login}>{t('w_login_send')}</a>
      : <button type="button" className="who-btn yes" disabled={!note || !me || sending} onClick={go}>
        <Icon name="note" />{t(sending ? 's_sending' : next ? 'w_send_next' : 's_send')}</button>
  }
  return <section className="who-bar">
    <div><p className="who-bar-say" role="status"><b>{faces ? t('w_count', answered(p, a), faces) : t('w_kept')}</b>{others}</p>
    {failed && <p className="send-status" role="alert">{t(`s_${done}`)}</p>}
    {hint && <p className="who-bar-hint">{hint}</p>}</div>
    <div className="who-bar-do">{back(true)}{main}{onward(t(main ? 'w_later' : 'w_onward'), !main)}</div>
  </section>
}
