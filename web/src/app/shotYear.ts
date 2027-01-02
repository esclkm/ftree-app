import type {useT} from './i18n'

/** Когда снято: year — одно число для порядка, from и to — если год не точный, guess — оценила программа */
export interface Taken { year?: number; from?: number; to?: number; approx?: true; guess?: true }

/** «1976», «≈ 1976–1980», «1930-е», «до 1965». Знак ≈ — у оценок и у «около 1965». Так же пишет _photo_dates.label */
export function shotYear(x: Taken, t: ReturnType<typeof useT>): string {
  const {from, to, year} = x, about = x.guess ? '≈ ' : ''
  if (from === undefined && to === undefined) return (x.approx ? '≈ ' : '') + year
  if (from === undefined || to === undefined) return about + t(from === undefined ? 'ph_until' : 'ph_after', from ?? to ?? '')
  if (from % 10 === 0 && to % 10 === 9) return about + t('gal_decade', from) + (to - from > 9 ? `–${t('gal_decade', to - 9)}` : '')
  if (!x.guess && year !== undefined && year - from === 5 && to - year === 5) return `≈ ${year}`
  return `${about}${from}–${to}`
}
