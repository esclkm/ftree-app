import {useEffect, useRef, useState, type ReactNode} from 'react'
import {Icon} from './Icon'

/** Кнопка-значок (label — ещё и подпись) и окошко под ней. Закрывается кнопкой, клавишей Esc или нажатием мимо */
export function Popover({icon, title, label, className, children}: {icon: string; title: string; label?: string; className?: string; children: ReactNode}) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null), button = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    const outside = (e: MouseEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') { setOpen(false); button.current?.focus() } }
    document.addEventListener('click', outside); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('click', outside); document.removeEventListener('keydown', esc) }
  }, [open])
  return (
    <div className="popover" ref={box}>
      <button ref={button} className={(label ? 'account-btn' : 'icon-btn') + (open ? ' on' : '')} title={title} aria-label={label && label !== title ? `${title}: ${label}` : title} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={icon} />{label && <span>{label}</span>}
      </button>
      {open && <div className={'card popover-body ' + (className || '')}>{children}</div>}
    </div>
  )
}
