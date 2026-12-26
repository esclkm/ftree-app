// «Отправить владельцу сайта»: SendBox — «Посмотреть и отправить», предпросмотр (Preview.tsx) с входом через Google и итог (и в панели
// заметок, и в форме);
// useSend — сама отправка: ею пользуется и SendBox, и полоса под снимком «Кто на фото?» (who/Bar.tsx);
// FixForm — «Заметили ошибку?» на странице человека и места, работает и на телефоне.
// Отправка не настроена (сервер ответил не «on») — не видно ни того, ни другого.
import {type ChangeEvent, useCallback, useEffect, useMemo, useRef, useState} from 'react'
import {useLocation} from 'react-router'
import {Icon} from '../../components/Icon'
import {useLogin} from '../Account'
import {useSenderQuery} from '../api'
import {useLang, useT} from '../i18n'
import {useSubject} from './scope'
import {type Collected, draftKey, fit, keep, keepStash, type Outcome, pageOf, type Picks, pick, post, recall, recallStash, rows, selected, type Stash, UNPICKED, type What} from './outbox'
import {Preview} from './Preview'

const NAME = 'sender-name', WAIT = 'send-wait', PAUSE = 15 * 60  // сервер берёт одну отправку в 15 минут с одной учётной записи (_notes.js)

// Чьё ожидание — отпечаток почты: вошли с другой, и ждать не надо. Самой почты в памяти браузера нет.
const mark = (mail: string) => String([...mail].reduce((h, c) => Math.imul(h, 31) + c.charCodeAt(0) | 0, 7))
/** Сколько минут этому человеку ждать (в конце — 0) и «ждать столько-то секунд»: пересчитывается само. Помнит и другая страница. */
function useWait(mail: string): [number, (seconds: number) => void] {
  const [{until, whose, now}, set] = useState(() => { const [end, by = ''] = recall(WAIT).split(':'); return {until: Number(end) || 0, whose: by, now: Date.now()} })
  // дольше четверти часа сервер не держит: больше — значит, на устройстве перевели часы, и ждать нечего
  const left = whose === mark(mail) && until - now <= PAUSE * 1000 ? Math.max(0, until - now) : 0, on = left > 0
  useEffect(() => {
    if (!on) return
    const timer = setInterval(() => set(x => ({...x, now: Date.now()})), 5000)
    return () => clearInterval(timer)
  }, [on])
  const wait = useCallback((seconds: number) => {
    const at = Date.now(), end = at + seconds * 1000, by = mark(mail)
    keep(WAIT, `${end}:${by}`)
    set({until: end, whose: by, now: at})
  }, [mail])
  return [Math.ceil(left / 60_000), wait]
}

/** Отправить и узнать итог: send → что ушло, только если сервер подтвердил, иначе null. Не влезло всё (fit) — уходит, сколько берёт сервер;
 *  sum — сколько заметок ушло и сколько осталось. minutes — сколько ждать до следующей отправки. */
export function useSend() {
  const {data: me, isError, refetch} = useSenderQuery(), login = useLogin().google
  const [sending, setSending] = useState(false), [done, setDone] = useState<Outcome['kind'] | null>(null), [minutes, wait] = useWait(me?.mail ?? '')
  const [sum, setSum] = useState({sent: 0, left: 0})
  const going = useRef(false)  // второе нажатие, пока идёт первое: кнопка ещё не успела погаснуть
  const send = useCallback(async (all: What, name = recall(NAME), trap = ''): Promise<What | null> => {
    if (going.current) return null
    const what = fit(all, name)
    going.current = true
    setSending(true)
    setDone(null)
    const r = await post({...what, name, leave_empty: trap})
    going.current = false
    setSending(false)
    if (!r) return null
    setSum({sent: what.notes.length, left: all.notes.length - what.notes.length})
    setDone(r.kind)
    if (r.kind === 'limit') wait(r.seconds)
    if (r.kind === 'sent') wait(PAUSE)
    if (r.kind === 'login') void refetch()
    return r.kind === 'sent' ? what : null
  }, [refetch, wait])
  return {me, isError, login, sending, done, setDone, sum, minutes, send}
}

interface SendBoxProps {
  from: Collected   // всё собранное; что из него уйдёт, решают в предпросмотре
  store: string     // под каким именем помнить выбор: у панели и у каждой формы — своё
  all?: boolean     // отметить всё, а не только заметки этой страницы («Кто на фото?»: отвечают на много снимков, отправляют раз)
  single?: boolean  // форма: одна заметка, и без слов она не отправляется
  onComment: (key: string, text: string) => void
  onSent: (sent: Collected) => void  // убрать отправленное; зовётся только после успеха
}

/** Кнопка «Посмотреть и отправить», окно предпросмотра и итог. Отправляет только последняя кнопка в окне. */
export function SendBox({from, store, all = false, single = false, onComment, onSent}: SendBoxProps) {
  const t = useT(), lang = useLang(), loc = useLocation(), page = all ? '' : pageOf(loc.pathname)
  const {me, login, sending, done, setDone, sum, minutes, send: ship} = useSend()
  const [{open, picks}, setStash] = useState<Stash>(() => recallStash(store) ?? {open: false, picks: UNPICKED})
  const [name, setName] = useState(() => recall(NAME)), [trap, setTrap] = useState('')
  const opener = useRef<HTMLButtonElement>(null), status = useRef<HTMLParagraphElement>(null)
  const stash = useCallback((x: Stash) => { setStash(x); keepStash(store, x) }, [store])
  const rename = useCallback((e: ChangeEvent<HTMLInputElement>) => { setName(e.target.value); keep(NAME, e.target.value) }, [])
  const caught = useCallback((e: ChangeEvent<HTMLInputElement>) => setTrap(e.target.value), [])
  const change = useCallback((p: Picks) => stash({open: true, picks: p}), [stash])
  const look = useCallback(() => { setDone(d => d === 'limit' ? d : null); stash({open: true, picks: pick(from, page, picks)}) }, [stash, picks, page, from, setDone])
  const back = useCallback(() => stash({open: false, picks}), [stash, picks])
  const list = rows(from, picks, lang), what = selected(from, picks, lang)
  const ready = single ? what.notes.filter(n => n.comment.trim()).length : what.notes.length + (what.general.trim() ? 1 : 0)
  const total = from.items.length + (from.general.trim() ? 1 : 0)
  const send = useCallback(async () => {
    const out = selected(from, picks, lang)
    const on = from.items.filter(n => picks.on.includes(n.key)), gone = await ship(out, name, trap)
    if (!gone) return
    onSent({general: gone.general, items: on.filter((_, i) => gone.notes.includes(out.notes[i]))})
    setStash({open: false, picks: UNPICKED})
    keepStash(store, null)
  }, [from, picks, lang, name, trap, onSent, ship, store])
  // Окно закрылось — курсор на «Отправлено» или обратно на кнопку. Раньше нельзя: под открытым окном браузер фокус не ставит.
  const was = useRef(false)
  useEffect(() => {
    if (was.current && !open) (done === 'sent' ? status : opener).current?.focus()
    was.current = open
  }, [open, done])
  if (!me?.on) return null
  const message = done === 'limit' ? minutes > 0 && t('s_limit', minutes) : done && t(`s_${done}`) + (done === 'sent' && sum.left ? ` ${t('s_left', sum.left)}` : '')
  const result = message && <p ref={status} tabIndex={-1} className={`send-status ${done}`} role={done === 'sent' ? 'status' : 'alert'}>{message}</p>
  return <div className="send-box">
    <button type="button" ref={opener} className="btn send-btn" onClick={look} disabled={!total || (single && !from.items[0].comment.trim())}>
      <Icon name="review" />{t('s_look')}</button>
    {!open && result}
    {open && total > 0 && <Preview rows={list} general={from.general} picks={picks} single={single} onPicks={change} onComment={onComment} onBack={back}
      actions={<>
        {result}
        {me.mail ? <button type="button" className="btn send-btn" onClick={send} disabled={!ready || sending || (done === 'limit' && minutes > 0)}>
          <Icon name="note" />{sending ? t('s_sending') : single ? t('s_send') : t('s_count', ready, total)}</button>
          : <a className="btn send-btn" href={login}>{t('s_google')}</a>}
      </>}>
      <div className="send-box">
        {me.mail && <label><span>{t('s_name')}</span><input type="text" value={name} onChange={rename} maxLength={80} autoComplete="name" /></label>}
        <input className="send-trap" type="text" name="leave_empty" value={trap} onChange={caught} tabIndex={-1} autoComplete="off" aria-hidden="true" />
        <p className="send-hint">{me.mail ? <>{t('s_mail', me.mail)} <a href={login}>{t('s_other')}</a></> : <>{t('s_why')} {t('s_seen')} {t('s_hint')}</>}</p>
      </div>
    </Preview>}
  </div>
}

/** «Заметили ошибку?» — одна заметка о странице целиком. Есть черновик — форма уже открыта (вернулись из Google). */
export function FixForm() {
  const s = useSubject(), {data: me} = useSenderQuery()
  return s && me?.on ? <Fix key={draftKey(s)} /> : null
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
  const from = useMemo<Collected>(() => ({general: '', items: [{key, subject: s, kind: 'whole', lang, comment: text, at: 0}]}), [key, s, lang, text])
  const comment = useCallback((_: string, v: string) => { setText(v); keep(key, v) }, [key])
  const sent = useCallback((x: Collected) => setText(now => {  // дописали, пока шла отправка, — дописанное остаётся
    if (now !== x.items[0].comment) return now
    keep(key, '')
    return ''
  }), [key])
  return <section className="fix">
    <button type="button" className="btn small tonal" aria-expanded={open} onClick={toggle}><Icon name="note" />{t('s_fix')}</button>
    {open && <div className="card fix-form">
      <label><span>{t('s_fix_text')}</span>
        <textarea ref={field} value={text} onChange={change} rows={4} maxLength={4000} placeholder={t('n_comment_ph')} /></label>
      <SendBox from={from} store={key} single onComment={comment} onSent={sent} />
    </div>}
  </section>
}
