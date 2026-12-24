/** Hex phosphor CRT sampled from the approved still. Glyphs are 0-9 and A-F only. */

export const PHOSPHOR_WIDTH = 58
export const PHOSPHOR_HEIGHT = 34

const HEX = "0123456789ABCDEF"

/** 0 is black. 1-15 are sampled phosphor density from the approved computer. */
const DENSITY = [
  "0000000000000000000000112222333346788788887353100000000000",
  "0000000000000011223333678999abb89acccbcbcbbbb3111000000000",
  "00000000001223467889aaabbccccccbbbbba9988abbb3111000000000",
  "000000000047789aabcdddcccccbaaaa9887665569cca7111100000000",
  "00000000028cccdb9abbcbaaaa9775564443223359cda6311110000000",
  "0000000013adda997656677788765554333222346addc8331221000000",
  "00000000149cc6432368999bbbaaa987656444349ddec8433122200000",
  "0000000026bdc74358abcdddddddccba98766545adeec7322341221000",
  "0000000026aca8559bcdedcdddddddcba9866655adddb6322233111100",
  "0000000037aba966bcdefededeeddddcba976655addcb6322222111100",
  "0000000137abb977cddefeeeeeedccccbba86656adcbb6322222111100",
  "000000013abcccabdedefdeedefedddccaa97657bedda7432222111100",
  "000000014accca9addddeddeeedddeddbaa97656accca7332322111100",
  "000000014bdcc878bccdeeddeddcccdcba9766659ccbb7422222111200",
  "000000014abba6569aabcccbbbbaa9a9888765548bba96322232111100",
  "000000014aca954489aaaaa9a9998788777655548ba985322222111100",
  "000000014aca85336689888788777677767555569a9974222222111100",
  "0000000148bb885355777777887777899987778abbaa85333332111100",
  "0000000139bbaca889889abbccdeededdddddceeedba85343222111100",
  "0000000259bccddcdeccddeeeefededdeddddcccbbaa74443222111100",
  "0000000258ccaccccdcccbcdcbddcbabbabaaa99988753332222111100",
  "0000000136997888999998998899988777877766655543322221111000",
  "0000000013666667788888888888787666666666655655443211110000",
  "0000000002689abcddccdcbcbcaaaa9999a99a99999aa9985431111000",
  "00000000137abddedeeeeeeddcdddb7667966767777898874322111100",
  "00000012358bcbcceeeeedeeeeedca99bcbbbbaaaabcb9985322111200",
  "00001369abcccddcddddddcddcdddcbacdaccbbb9bccaa985322111200",
  "000137accdddcddccdcccccdcbddddccddacccccbcddbbbb9863111100",
  "00038bddccccbcccbcccdccccacccdccdcbdccddccddccdccb84111100",
  "0027cddcbabbcbbbbcccddcbbbbbbbbbbbdccbcdbbccbcc9ba61111000",
  "0159caaaaa99abaaba9ababbb9a9abaaaaabbaba99a9ab989711110000",
  "1478998888887788888898aa98899999a9989999998897682111000000",
  "1255777766665565666777788788888778777766655565631110000000",
  "0123444434444444444444455555666666565555444445111100000000",
].map((row) => [...row].map((digit) => Number.parseInt(digit, 16)))

export type PhosphorCell = { glyph: string; glow: 0 | 1 | 2 | 3 }

export function phosphorFrame(tick: number, animate = true): PhosphorCell[][] {
  return DENSITY.map((row, y) =>
    row.map((density, x) => {
      if (density === 0) return { glyph: " ", glow: 0 }
      const seed = hash(x, y, 0)
      const drift = animate && density >= 4 && (seed + tick) % 31 === 0
      const glyph = HEX[(seed + (drift ? tick : 0)) % HEX.length]!
      return { glyph, glow: glowFor(density, seed, tick, animate) }
    }),
  )
}

export function phosphorLines(tick: number, animate = true) {
  return phosphorFrame(tick, animate).map((row) => row.map((cell) => cell.glyph).join(""))
}

function glowFor(density: number, seed: number, tick: number, animate: boolean): 0 | 1 | 2 | 3 {
  const base = density >= 9 ? 3 : density >= 4 ? 2 : 1
  if (!animate) return base
  const shimmer = (seed + Math.floor(tick / 2)) % 19
  if (base === 3) return shimmer === 0 ? 2 : 3
  if (base === 2) return shimmer === 0 ? 3 : 2
  return shimmer === 0 ? 2 : 1
}

function hash(x: number, y: number, tick: number) {
  return Math.abs((x * 374761393 + y * 668265263 + tick * 1274126177) | 0)
}
