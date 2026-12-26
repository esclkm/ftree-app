// Рамка вокруг человека на снимке — как при обрезке фото: протянуть, растянуть за угол или сторону, сдвинуть. Всё в долях снимка
// [x0, y0, x1, y1]: одинаково при любом увеличении. За край рамка не выходит, меньше min не становится.
import type {WhoPhoto} from './answers'

export type Box = number[]
/** За что взяли: стороны рамки буквами сторон света («nw» — левый верхний угол), move — вся рамка */
export const HANDLES = ['n', 'e', 's', 'w', 'nw', 'ne', 'se', 'sw'] as const
export type Grip = typeof HANDLES[number] | 'move'

const clamp = (v: number, a = 0, b = 1) => Math.min(Math.max(v, a), b)
export const round = (b: Box): Box => b.map(v => Math.round(v * 1e4) / 1e4)

/** Рамка между двумя точками — в какую сторону ни тяни; тоньше min — раздвигаем вокруг середины */
export function span([x, y]: number[], [x1, y1]: number[], min: number[]): Box {
  const side = (a: number, b: number, m: number) => {
    const lo = clamp(Math.min(a, b)), hi = clamp(Math.max(a, b)), from = hi - lo < m ? clamp((lo + hi - m) / 2, 0, 1 - m) : lo
    return [from, Math.max(hi, from + m)]
  }
  const [l, r] = side(x, x1, min[0]), [t, b] = side(y, y1, min[1])
  return [l, t, r, b]
}

/** Рамку b взяли за grip и увели на (dx, dy) */
export function pull(b: Box, grip: Grip, dx: number, dy: number, min: number[]): Box {
  if (grip === 'move') {
    const x = clamp(dx, -b[0], 1 - b[2]), y = clamp(dy, -b[1], 1 - b[3])
    return [b[0] + x, b[1] + y, b[2] + x, b[3] + y]
  }
  return [grip.includes('w') ? clamp(b[0] + dx, 0, b[2] - min[0]) : b[0], grip.includes('n') ? clamp(b[1] + dy, 0, b[3] - min[1]) : b[1],
    grip.includes('e') ? clamp(b[2] + dx, b[0] + min[0], 1) : b[2], grip.includes('s') ? clamp(b[3] + dy, b[1] + min[1], 1) : b[3]]
}

/** Рамка по щелчку: со среднее лицо на снимке, но не меньше least (доля ширины) — чтобы за неё можно было взяться */
export function boxAt(p: Pick<WhoPhoto, 'people' | 'w' | 'h'>, x: number, y: number, least = 0.1): Box {
  const sizes = p.people.map(f => f.box[2] - f.box[0]).sort((a, b) => a - b)
  const w = Math.min(0.5, Math.max(least, sizes[sizes.length >> 1] ?? 0)), h = Math.min(0.5, w * 1.2 * p.w / p.h)
  const x0 = clamp(x - w / 2, 0, 1 - w), y0 = clamp(y - h / 2, 0, 1 - h)
  return [x0, y0, x0 + w, y0 + h]
}
