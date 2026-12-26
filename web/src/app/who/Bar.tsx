// Полоса внизу экрана под снимком «Кто на фото?»: что с ответом и что нажать дальше. Ответы копятся в браузере: «Готово, следующий
// снимок» только переходит, «Отправить всё (N)» шлёт все неотправленные снимки одной отправкой и оставляет на этом же снимке.
// Отправляет useSend (notes/Send.tsx) — та же отправка, что у заметок и у списка снимков (SendAnswers в pages/Who.tsx).
import {type ReactNode, useCallback} from 'react'
import {Link} from 'react-router'
import {Icon} from '../../components/Icon'
import {useLang, useT} from '../i18n'
import {type Collected, outgoing} from '../notes/outbox'
import {useSend} from '../notes/Send'
import {answered, type PhotoAnswer, toNote, type WhoPhoto} from './answers'

interface BarProps {
  p: WhoPhoto; a?: PhotoAnswer
  all?: PhotoAnswer; told: boolean                    // ответы вместе с уже отправленными; отправляли ли о снимке раньше
  prev?: string; next?: string; list: string          // адреса соседних снимков того же отбора и всего списка
  from: Collected; onSent: (sent: Collected) => void  // все неотправленные снимки, вместе с этим
}

export function Bar({p, a, all, told, prev, next, list, from, onSent}: BarProps) {
  const t = useT(), lang = useLang(), {me, isError, login, sending, done, setDone, sum, minutes, send} = useSend()
  const hush = useCallback(() => setDone(null), [setDone])  // ушли на другой снимок — прошлый итог там ни к чему
  const n = from.items.length, off = me?.on === false || isError, wait = !off && !sending && minutes > 0, sent = done === 'sent'
  const go = async () => {
    const what = outgoing(from, lang), gone = await send(what)
    if (gone) onSent({general: '', items: from.items.filter((_, i) => gone.notes.includes(what.notes[i]))})
  }
  const faces = all ? p.people.filter(f => all.people[f.n] || (f.status !== 'known' && f.status !== 'skip')).length + all.added.length : 0
  const main = !!a || sent || told, hints: ReactNode[] = []
  if (a && !toNote(p, a, lang)) hints.push(t('w_name_box'))
  if (off && (a || n)) hints.push(t('w_off'))
  else if (n && wait) hints.push(t('w_wait', minutes))
  else if (n && me) hints.push(me.mail ? t('s_mail', me.mail) : t('s_why'))
  return <section className="who-bar">
    <div>
      <p className="who-bar-say" role="status">
        {sent && <b className="who-ok"><Icon name="check" />{t('w_sent_n', sum.sent)}</b>}
        {sent && sum.left > 0 && <b>{t('s_left', sum.left)}</b>}
        {a && <b>{faces ? t('w_count', answered(p, all), faces) : t('w_kept')}</b>}
        {told && !a && !sent && <b className="who-ok"><Icon name="check" />{t('w_sent_here')}</b>}</p>
      {done && !sent && done !== 'limit' && <p className="send-status" role="alert">{t(`s_${done}`)}</p>}
      {hints.length > 0 && <p className="who-bar-hint">{hints.join(' ')}</p>}
    </div>
    <div className="who-bar-do">
      {prev && <Link className="who-btn who-prev" to={prev} onClick={hush} aria-label={t('w_prev')}><Icon name="prev" />{!n && !main && t('w_prev')}</Link>}
      {n > 0 && !off && (me && !me.mail ? <a className="who-btn" href={login}>{t('w_login_all', n)}</a>
        : <button type="button" className="who-btn" disabled={!me || sending || wait} onClick={go}><Icon name="note" />{sending ? t('s_sending') : t('w_send_all', n)}</button>)}
      <Link className={`who-btn${main ? ' yes' : ''}`} to={next ?? list} onClick={hush}>
        {t(!next ? 'w_to_all' : main ? 'w_next' : 'w_skip_photo')}{next && <Icon name="next" />}</Link>
    </div>
  </section>
}
