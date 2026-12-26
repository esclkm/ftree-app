// «Что уйдёт владельцу»: окно перед отправкой. Показывает ровно то, что уйдёт (строки — из outbox.ts, rows), с галочкой у каждой
// заметки; тут же правят комментарий, убирают текст страницы, пишут имя. Одно и то же окно у панели и у формы «Заметили ошибку?».
// Настоящее модальное окно браузера (<dialog>): клавиатура и чтение с экрана из него не выходят, Escape — «Назад».
import {type ChangeEvent, type ReactNode, type SyntheticEvent, useCallback, useId, useLayoutEffect, useRef} from 'react'
import {useT} from '../i18n'
import type {WhoOut} from './model'
import type {OutRow, Picks} from './outbox'

export interface PreviewProps {
  rows: OutRow[]
  general: string
  picks: Picks
  single: boolean  // форма: заметка одна, выбирать не из чего
  onPicks: (p: Picks) => void
  onComment: (key: string, text: string) => void
  onBack: () => void
  children: ReactNode  // имя и почта — внизу списка
  actions: ReactNode   // последняя кнопка (или вход) и итог
}

const toggled = (list: string[], key: string) => list.includes(key) ? list.filter(k => k !== key) : [...list, key]

export function Preview({rows, general, picks, single, onPicks, onComment, onBack, children, actions}: PreviewProps) {
  const t = useT(), title = useId()
  const box = useRef<HTMLDialogElement>(null), head = useRef<HTMLHeadingElement>(null)
  useLayoutEffect(() => {
    const d = box.current
    d?.showModal()
    head.current?.focus()
    return () => d?.close()
  }, [])
  const cancel = useCallback((e: SyntheticEvent) => { e.preventDefault(); onBack() }, [onBack])
  const tick = useCallback((key: string) => onPicks({...picks, on: toggled(picks.on, key)}), [picks, onPicks])
  const bare = useCallback((key: string) => onPicks({...picks, bare: toggled(picks.bare, key)}), [picks, onPicks])
  const tickGeneral = useCallback(() => onPicks({...picks, general: !picks.general}), [picks, onPicks])
  const all = useCallback(() => onPicks({...picks, on: rows.map(r => r.key), general: true}), [picks, rows, onPicks])
  const none = useCallback(() => onPicks({...picks, on: [], general: false}), [picks, onPicks])
  const groups = new Map<string, OutRow[]>()
  for (const r of rows) { const k = `${r.out.type}:${r.out.id}`; groups.set(k, [...(groups.get(k) ?? []), r]) }
  return <dialog className="send-preview" ref={box} aria-labelledby={title} onCancel={cancel}>
    <header>
      <h2 id={title} ref={head} tabIndex={-1}>{t('s_preview')}</h2>
      <button type="button" className="btn small tonal" onClick={onBack}>{t('s_back')}</button>
    </header>
    <div className="preview-body">
      {!single && <p className="send-hint">{t('s_keep')}</p>}
      {!single && <div className="preview-all">
        <button type="button" className="linkbtn" onClick={all}>{t('s_all')}</button>
        <button type="button" className="linkbtn" onClick={none}>{t('s_none')}</button>
      </div>}
      {general.trim() && <div className={`preview-note${picks.general ? '' : ' off'}`}>
        <label className="preview-tick"><input type="checkbox" checked={picks.general} onChange={tickGeneral} /><b>{t('n_general')}</b></label>
        <p className="preview-text">{general}</p>
      </div>}
      {[...groups].map(([k, list]) => <section key={k}>
        <h3>{list[0].out.title}</h3>
        {list.map(r => <Row key={r.key} r={r} single={single} dropped={picks.bare.includes(r.key)} onTick={tick} onBare={bare} onComment={onComment} />)}
      </section>)}
      {children}
    </div>
    <footer>{actions}</footer>
  </dialog>
}

interface RowProps { r: OutRow; single: boolean; dropped: boolean; onTick: (key: string) => void; onBare: (key: string) => void; onComment: (key: string, text: string) => void }

function Row({r: {key, on, out}, single, dropped, onTick, onBare, onComment}: RowProps) {
  const t = useT()
  const tick = useCallback(() => onTick(key), [onTick, key]), bare = useCallback(() => onBare(key), [onBare, key])
  const comment = useCallback((e: ChangeEvent<HTMLTextAreaElement>) => onComment(key, e.target.value), [onComment, key])
  return <article className={`preview-note${on ? '' : ' off'}`}>
    {single ? <p className="preview-what">{out.what}</p>
      : <label className="preview-tick"><input type="checkbox" checked={on} onChange={tick} /><b>{out.what}</b></label>}
    <p className="send-hint">{out.page}</p>
    {out.photo && <p className="preview-text">{t('nk_photo')}: {out.photo}</p>}
    {out.who && <WhoLines w={out.who} />}
    {out.quote && <blockquote>{out.quote}</blockquote>}
    {dropped && <p className="send-hint">{t('s_frag_gone')}</p>}
    {(out.quote || dropped) && <button type="button" className="linkbtn" onClick={bare}>{t(dropped ? 's_frag_back' : 's_frag_drop')}</button>}
    <label className="preview-comment"><span>{t('s_comment')} {!out.comment.trim() && !out.who && <em className="chip none">{t('s_bare')}</em>}</span>
      <textarea rows={2} value={out.comment} onChange={comment} maxLength={4000} placeholder={t('n_comment_ph')} /></label>
  </article>
}

/** Ответы о снимке: «5 — да, это …» — по строке на человека */
function WhoLines({w}: {w: WhoOut}) {
  const t = useT()
  return <ul className="preview-who">
    {w.people.map((p, i) => <li key={p.n ?? `+${i}`}><b>{p.n ?? t('w_new')}</b> — {t(`w_out_${p.answer}`, p.label ?? '')}</li>)}
    {(['what', 'when', 'where'] as const).map(k => (w[k].trim() || w.lost.includes(k)) && <li key={k}><b>{t(`w_${k}`)}</b> — {w[k].trim() || t('w_lost')}</li>)}
    {w.collection && <li><b>{t('w_coll')}</b> — {w.collection}</li>}
  </ul>
}
