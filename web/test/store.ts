import type {AppStore} from '../src/app/store'

/** Хранилище для теста. Оно берёт requestAnimationFrame себе, и отложенный им вызов может прийти, когда окна теста уже нет: тогда
 *  нет и cancelAnimationFrame, которую он зовёт (так дважды упало на GitHub). Окна нет — вызов пропускаем. */
export function newStore(make: () => AppStore): AppStore {
  const frame = window.requestAnimationFrame
  window.requestAnimationFrame = run => frame.call(window, at => { if (typeof cancelAnimationFrame === 'function') run(at) })
  try { return make() } finally { window.requestAnimationFrame = frame }
}
