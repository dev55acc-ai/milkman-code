/** Phosphor CRT sampled from the approved still. Luminance becomes hex glyphs that follow the silhouette. */

export const PHOSPHOR_WIDTH = 54
export const PHOSPHOR_HEIGHT = 30

const BODY = "0123456789ABCDEFXSK"
const FADE = ".:·"

/** 0 is black. 1-15 are sampled phosphor density from the approved computer. */
const DENSITY = [
  "000000000000000000000112222333467777788777400000000000",
  "000000000000001223335789aabcc8acddadcccaca641000000000",
  "0000000000234589abcddddddddcdccbaa98779bca631100000000",
  "0000000003accccaccddcbcca9877655443445acc9533310000000",
  "0000000015bdba987777878976555433222236acda533441000000",
  "0000000025bc9543367889a999877655433337ccdb632454200000",
  "0000000028cc843479abccdcccbbb887655449ddda522334530000",
  "0000000039cb9649bcdedddddddddaa976655addda532233442100",
  "0000000139bba75bdeefeeeeeedddcba976559dcca532222343100",
  "000000014abcb88cddeeeeeeeeddccba97656adcb9532222332100",
  "000000014bbcb99ddcddddddddddcbba97656adbb9532222232100",
  "000000014ccba78cccddcdddcccccba9875559cbb9532222232100",
  "000000025ccc966abbcddcdccbbbba99865548cbb9531222232100",
  "000000015cca74489ababbaaa9988877765548ba98521222331000",
  "000000014dc963367898888867767767655569a986322222231000",
  "000000014ab9863557778788778798a98878abba97432232321000",
  "000000024bbacb889889bcccdedddcddddbdeeca97443222231000",
  "000000025accddcdebcddeedeedddcdddcbbbba996443222231100",
  "000000025adcbbbddcbbbccabdcbaaaaa998898754332222331000",
  "000000002565555557666776776775555555544343322110000000",
  "0000000003799acddcccbbbcaaaa999a99a99999a99a6432331000",
  "00000000149accddededdddcddda76687676677689884322221000",
  "00000012369bbbcedeeddeedddca88bcaaa9aaaaba995321233200",
  "0000037bbcdddedddddddddcddddbbdcbdcbbacccba96322232200",
  "000049cdcdedddccdccddddbcddecdeccecddcdddddcbb84332100",
  "0004adddbbcccbbbddcddccbbbbcbcccddbddcccccdbbc73231000",
  "0037bbaa999aaaaba9aaabb999aba9aabb9bb99a9ba89842110000",
  "0257a9888888888888899a98899999999999999889787521000000",
  "024577776676666667777887788887887777776556675310000000",
  "002344443444444445555555566665666655544444553100000000",
].map((row) => [...row].map((digit) => Number.parseInt(digit, 16)))

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3; screen: boolean }

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  return DENSITY.map((row, y) =>
    row.map((density, x) => {
      if (density === 0) return { glyph: " ", glow: 0, screen: false }
      const seed = hash(x, y, 0)
      const drift = animate && density >= 4 && (seed + tick) % 31 === 0
      const palette = density <= 2 ? FADE : BODY
      const glyph = palette[(seed + (drift ? tick : 0)) % palette.length]!
      const screen = y >= 3 && y <= 17 && density >= 9
      return { glyph, glow: glowFor(density, seed, tick, animate), screen }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(density: number, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  const base = density >= 9 ? 3 : density >= 4 ? 2 : 1
  if (!animate) return base
  const shimmer = (seed + Math.floor(tick / 2)) % 15
  if (base === 3) return shimmer === 0 ? 2 : 3
  if (base === 2) return shimmer === 0 ? 3 : 2
  return shimmer === 0 ? 2 : 1
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}
