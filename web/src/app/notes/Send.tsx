// «Отправить владельцу сайта»: SendBox — вход через Google, имя, кнопка и итог (и в панели заметок, и в форме);
// FixForm — «Заметили ошибку?» на странице человека и места, работает и на телефоне.
// Отправка не настроена (сервер ответил не «on») — не видно ни того, ни другого.
import {type ChangeEvent, useCallback, useEffect, useRef, useState} from 'react'
import {useLocation} from 'react-router'
import {Icon} from '../../components/Icon'
import {useSenderQuery} from '../api'
import {useLang, useT} from '../i18n'
import {useSubject} from './scope'
import {draftKey, keep, loginUrl, type Outcome, post, recall, type What} from './outbox'

const NAME = 'sender-name'

/** Сколько минут ждать (в конце — 0) и «ждать столько-то секунд»: пересчитывается само */
function useWait(): [number, (seconds: number) => void] {
  const [{until, now}, set] = useState({until: 0, now: 0})
  useEffect(() => {
    if (!until) return
    const timer = setInterval(() => set(x => ({...x, now: Date.now()})), 5000)
    return () => clearInterval(timer)
  }, [until])
  const wait = useCallback((seconds: number) => { const at = Date.now(); set({until: at + seconds * 1000, now: at}) }, [])
  return [Math.max(0, Math.ceil((until - now) / 60_000)), wait]
}

/** what — что отправить; empty — отправлять нечего; onSent — убрать отправленное (зовётся только после успеха) */
export function SendBox({what, empty, onSent}: {what: () => What; empty: boolean; onSent: (sent: What) => void}) {
  const t = useT(), {data: me, refetch} = useSenderQuery(), loc = useLocation()
  const [name, setName] = useState(() => recall(NAME)), [trap, setTrap] = useState('')
  const [sending, setSending] = useState(false), [done, setDone] = useState<Outcome['kind'] | null>(null)
  const [minutes, wait] = useWait()
  const rename = useCallback((e: ChangeEvent<HTMLInputElement>) => { setName(e.target.value); keep(NAME, e.target.value) }, [])
  const caught = useCallback((e: ChangeEvent<HTMLInputElement>) => setTrap(e.target.value), [])
  const send = useCallback(async () => {
    const sent = what()
    setSending(true)
    setDone(null)
    const r = await post({...sent, name, leave_empty: trap})
    setSending(false)
    if (!r) return
    setDone(r.kind)
    if (r.kind === 'limit') wait(r.seconds)
    if (r.kind === 'sent') onSent(sent)
    if (r.kind === 'login') void refetch()
  }, [what, name, trap, onSent, refetch, wait])
  if (!me) return null
  const message = done === 'limit' ? minutes > 0 && t('s_limit', minutes) : done && !(done === 'sent' && !empty) && t(`s_${done}`)
  const status = message && <p className={`send-status ${done}`} role={done === 'sent' ? 'status' : 'alert'}>{message}</p>
  const login = loginUrl(loc.pathname + loc.search + loc.hash)
  if (!me.mail) return <div className="send-box">
    {status}
    <a className="btn send-btn" href={login}>{t('s_google')}</a>
    <p className="send-hint">{t('s_why')} {t('s_hint')}</p>
  </div>
  return <div className="send-box">
    <label><span>{t('s_name')}</span><input type="text" value={name} onChange={rename} maxLength={80} autoComplete="name" /></label>
    <input className="send-trap" type="text" name="leave_empty" value={trap} onChange={caught} tabIndex={-1} autoComplete="off" aria-hidden="true" />
    <p className="send-hint">{t('s_mail', me.mail)} <a href={login}>{t('s_other')}</a></p>
    <button type="button" className="btn send-btn" onClick={send} disabled={empty || sending || (done === 'limit' && minutes > 0)}>
      <Icon name="note" />{t(sending ? 's_sending' : 's_send')}</button>
    {status}
  </div>
}

/** «Заметили ошибку?» — одна заметка о странице целиком. Есть черновик — форма уже открыта (вернулись из Google). */
export function FixForm() {
  const s = useSubject(), {data: me} = useSenderQuery()
  return s && me ? <Fix key={draftKey(s)} /> : null
}

function Fix() {
  const t = useT(), lang = useLang(), s = useSubject()!, key = draftKey(s)
  const [text, setText] = useState(() => recall(key)), [open, setOpen] = useState(text !== '')
  const field = useRef<HTMLTextAreaElement>(null)
  const change = useCallback((e: ChangeEvent<HTMLTextAreaElement>) => { setText(e.target.value); keep(key, e.target.value) }, [key])
  const toggle = useCallback(() => setOpen(o => !o), [])
  const opened = useRef(open)
  useEffect(() => {  // курсор — в поле, но только когда форму открыли нажатием, а не когда вернулись со страницы Google
    if (open && !opened.current) field.current?.focus()
    opened.current = open
  }, [open])
  const what = useCallback((): What => ({general: '', notes: [{type: s.type, id: s.id, page: `/${lang}${s.path}`, title: s.name.slice(0, 300), comment: text}]}), [s, lang, text])
  const sent = useCallback((x: What) => setText(now => {  // дописали, пока шла отправка, — дописанное остаётся
    if (now !== x.notes[0].comment) return now
    keep(key, '')
    return ''
  }), [key])
  return <section className="fix">
    <button type="button" className="btn small tonal" aria-expanded={open} onClick={toggle}><Icon name="note" />{t('s_fix')}</button>
    {open && <div className="card fix-form">
      <label><span>{t('s_fix_text')}</span>
        <textarea ref={field} value={text} onChange={change} rows={4} maxLength={4000} placeholder={t('n_comment_ph')} /></label>
      <SendBox what={what} empty={!text.trim()} onSent={sent} />
    </div>}
  </section>
}
