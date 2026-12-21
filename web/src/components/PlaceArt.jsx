import { artKind } from '../lib/placeArt';

// Our own drawings for places without a real photo. Each is drawn past the edges
// of its 100 x 100 box, so a wide card shows more of the scene, not a crop. Colours are the --art-*
// tokens in index.css, so each drawing has a Day and a Night version.
const C = {
  sky: 'var(--art-sky)', far: 'var(--art-far)', mid: 'var(--art-mid)', near: 'var(--art-near)', hi: 'var(--art-hi)', light: 'var(--art-light)',
};

function Hut({ x, wall, roof }) {
  return (
    <>
      <path d={`M${x} 50 L${x + 13} 34 L${x + 26} 50Z`} fill={roof} />
      <rect x={x + 2} y="50" width="22" height="29" fill={wall} />
      <rect x={x + 9} y="60" width="8" height="19" fill={roof} />
    </>
  );
}

const DRAWINGS = {
  beach: (
    <>
      <rect x="-160" y="78" width="420" height="140" fill={C.hi} />
      <Hut x={-53} wall={C.mid} roof={C.near} /><Hut x={-23} wall={C.light} roof={C.mid} />
      <Hut x={7} wall={C.mid} roof={C.near} /><Hut x={37} wall={C.light} roof={C.mid} /><Hut x={67} wall={C.far} roof={C.near} />
      <Hut x={97} wall={C.mid} roof={C.near} /><Hut x={127} wall={C.light} roof={C.mid} />
    </>
  ),
  mountain: (
    <>
      <circle cx="74" cy="30" r="13" fill={C.hi} />
      <path d="M-160 74 H-10 L12 50 L20 38 L66 37 L74 54 L84 46 L110 74 H260 V220 H-160Z" fill={C.mid} />
      <path d="M-160 78 H-10 Q30 66 60 76 T110 74 H260 V220 H-160Z" fill={C.near} />
    </>
  ),
  harbour: (
    <>
      <circle cx="24" cy="26" r="9" fill={C.hi} />
      <path d="M-160 62 L-60 46 L-10 62 L26 44 L52 58 L82 40 L110 60 L170 44 L260 62Z" fill={C.far} />
      <rect x="-160" y="61" width="420" height="160" fill={C.near} />
      <path d="M50 22 V66 H26Z" fill={C.light} />
      <path d="M54 30 V66 H74Z" fill={C.mid} />
      <path d="M22 69 H80 L72 81 H31Z" fill={C.hi} />
    </>
  ),
  garden: (
    <>
      {[[-80, C.near], [80, C.near], [-54, C.far], [54, C.far], [-27, C.mid], [27, C.mid], [0, C.light]].map(([turn, fill]) => (
        <path key={turn} d="M50 60 C38 44 40 24 50 12 C60 24 62 44 50 60Z" transform={`rotate(${turn} 50 62)`} fill={fill} />
      ))}
      <path d="M47 68 H53 V220 H47Z" fill={C.near} />
      <circle cx="50" cy="60" r="10" fill={C.hi} />
    </>
  ),
  coffee: (
    <>
      <circle cx="50" cy="54" r="38" fill={C.far} />
      <path d="M24 46 H70 V60 A19 19 0 0 1 51 79 H43 A19 19 0 0 1 24 60Z" fill={C.light} />
      <path d="M70 50 H75 A8 8 0 0 1 75 67 H69" fill="none" stroke={C.light} strokeWidth="5" />
      <path d="M38 38 q-5 -7 0 -13 M52 38 q-5 -7 0 -13" fill="none" stroke={C.hi} strokeWidth="4" strokeLinecap="round" />
    </>
  ),
  wine: (
    <>
      <path d="M-160 74 Q-60 54 -10 70 Q30 50 60 66 T110 60 Q180 50 260 70 V220 H-160Z" fill={C.near} />
      <path d="M-160 92 Q50 62 260 92 M-160 108 Q50 78 260 108" stroke={C.far} strokeWidth="4" fill="none" />
      <path d="M34 16 H66 C70 40 64 54 50 54 C36 54 30 40 34 16Z" fill={C.light} />
      <path d="M32.5 32 H67.5 C67 46 62 54 50 54 C38 54 33 46 32.5 32Z" fill={C.mid} />
      <path d="M50 54 V80 M38 81 H62" stroke={C.light} strokeWidth="4" strokeLinecap="round" />
    </>
  ),
  club: (
    <>
      <path d="M50 44 L-160 130 V220 H-20Z" fill={C.far} />
      <path d="M50 44 L260 130 V220 H120Z" fill={C.mid} />
      <path d="M50 44 L14 220 H86Z" fill={C.hi} />
      <path d="M50 -80 V20" stroke={C.light} strokeWidth="2" />
      <circle cx="50" cy="42" r="23" fill={C.light} />
      <path d="M28 36 H72 M28 48 H72 M50 19 V65 M39 22 Q32 42 39 62 M61 22 Q68 42 61 62" stroke={C.near} strokeWidth="2" fill="none" />
    </>
  ),
  market: (
    <>
      <rect x="-160" y="84" width="420" height="140" fill={C.far} />
      <rect x="17" y="40" width="66" height="52" fill={C.near} />
      <rect x="28" y="56" width="44" height="24" fill={C.hi} />
      {[0, 1, 2, 3, 4].map((i) => (
        <path key={i} d={`M${12 + i * 15.2} 24 h15.3 v20 a7.6 7.6 0 0 1 -15.3 0Z`} fill={i % 2 ? C.light : C.mid} />
      ))}
    </>
  ),
  museum: (
    <>
      <rect x="-160" y="82" width="420" height="140" fill={C.far} />
      <path d="M14 40 L50 18 L86 40Z" fill={C.mid} />
      <rect x="18" y="42" width="64" height="38" fill={C.near} />
      {[22, 38, 54, 70].map((x) => <rect key={x} x={x} y="44" width="8" height="34" fill={C.light} />)}
      <rect x="12" y="78" width="76" height="8" fill={C.hi} />
    </>
  ),
  gallery: (
    <>
      <rect x="-160" y="86" width="420" height="140" fill={C.far} />
      <rect x="22" y="16" width="56" height="58" fill={C.near} />
      <rect x="28" y="22" width="44" height="46" fill={C.light} />
      <circle cx="42" cy="38" r="9" fill={C.hi} />
      <path d="M28 68 V56 Q42 44 52 56 T72 50 V68Z" fill={C.mid} />
    </>
  ),
  food: (
    <>
      <rect x="-160" y="78" width="420" height="140" fill={C.near} />
      <path d="M22 52 H78 A28 26 0 0 1 22 52Z" fill={C.light} />
      <path d="M26 52 A24 20 0 0 1 74 52Z" fill={C.mid} />
      <circle cx="42" cy="42" r="6" fill={C.hi} /><circle cx="58" cy="40" r="7" fill={C.hi} />
      <path d="M66 18 L52 44 M74 20 L58 45" stroke={C.light} strokeWidth="3" strokeLinecap="round" />
    </>
  ),
  drinks: (
    <>
      <circle cx="72" cy="30" r="13" fill={C.hi} />
      <rect x="-160" y="80" width="420" height="140" fill={C.near} />
      <path d="M22 24 H74 L48 54Z" fill={C.light} />
      <path d="M31 34 H65 L48 54Z" fill={C.mid} />
      <path d="M48 54 V78 M36 79 H60" stroke={C.light} strokeWidth="4" strokeLinecap="round" />
    </>
  ),
  city: (
    <>
      <circle cx="72" cy="28" r="12" fill={C.hi} />
      <path d="M-160 60 H-90 V44 H-60 V58 H-24 V48 H4 V38 H24 V58 H40 V30 H58 V50 H74 V42 H94 V60 H130 V46 H160 V60 H260 V220 H-160Z" fill={C.mid} />
      <path d="M-160 74 H-70 V64 H-40 V76 H-4 V62 H18 V74 H36 V60 H52 V78 H70 V66 H90 V76 H140 V64 H176 V74 H260 V220 H-160Z" fill={C.near} />
    </>
  ),
};

export default function PlaceArt({ category = 'place', text = '' }) {
  const kind = artKind(category, text);
  return (
    <svg className="place-art" data-art={kind} viewBox="0 0 100 100" preserveAspectRatio="xMidYMid meet" aria-hidden="true" focusable="false">
      <rect x="-160" y="-160" width="420" height="420" fill={C.sky} />
      {DRAWINGS[kind]}
    </svg>
  );
}
