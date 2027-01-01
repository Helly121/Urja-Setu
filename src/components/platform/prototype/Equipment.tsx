import { useId } from 'react';
import type { Zone } from '../../../services/prototype';

type Props = {
  zone: Zone;
  mask: number | null;
  focus: string;
  select: (id: string) => void;
  rpm?: number;
};
const indices = (n: number) => Array.from({ length: n }, (_, i) => i);

export function Equipment({ zone, mask, focus, select, rpm }: Props) {
  const id = useId();
  const fill = (name: string) => 'url(#' + id + name + ')';
  const motor = zone === 'industrial';
  const on = !!mask;
  const rotating = on && (rpm === undefined || rpm > 0);
  const label =
    mask === null
      ? 'No current state'
      : motor
        ? on
          ? 'Motor output enabled'
          : 'Motor output off'
        : 'Output mask ' + mask;
  const controls = motor
    ? [
        ['rpm', 'RPM'],
        ['rms_g', 'MPU6050'],
        ['temp_c', 'DS18B20'],
      ]
    : [
        ['volts', 'INA219'],
        ['ma', 'CURRENT'],
        ['mw', 'POWER'],
      ];
  return (
    <div className="rig">
      <svg role="img" aria-label={label} viewBox="0 0 430 190">
        <defs>
          <linearGradient id={id + 'metal'} x2="0" y2="1">
            <stop stopColor="#49647c" />
            <stop offset=".17" stopColor="#233e58" />
            <stop offset=".46" stopColor="#17324c" />
            <stop offset=".86" stopColor="#0b192b" />
            <stop offset="1" stopColor="#253d54" />
          </linearGradient>
          <linearGradient id={id + 'fin'} x2=".8" y2=".8">
            <stop stopColor="#91c1dc" />
            <stop offset=".4" stopColor="#537894" />
            <stop offset="1" stopColor="#16283c" />
          </linearGradient>
          <radialGradient id={id + 'light'}>
            <stop stopColor="currentColor" stopOpacity=".55" />
            <stop offset="1" stopColor="currentColor" stopOpacity="0" />
          </radialGradient>
          <pattern id={id + 'grid'} width="16" height="16" patternUnits="userSpaceOnUse">
            <path d="M16 0H0V16" stroke="#28415a" strokeWidth=".65" fill="none" />
          </pattern>
        </defs>
        <rect width="430" height="190" fill={fill('grid')} opacity=".52" />
        {motor ? (
          <g>
            <ellipse cx="211" cy="156" rx="150" ry="14" fill="#020715" opacity=".7" />
            <path d="M96 146h198l12 9H84Z" fill="#476078" />
            <path d="M84 155h222v6H84Z" fill="#263e55" />
            <path d="M133 118l-13 31h33l10-31M233 118l-12 31h33l10-31" fill={fill('fin')} />
            <path
              d="M90 89H44V62H0 M90 101H34v24H0"
              fill="none"
              stroke={on ? 'currentColor' : '#44647d'}
              strokeWidth="3"
            />
            <rect x="68" y="72" width="40" height="46" rx="7" fill={fill('metal')} stroke="#52728c" />
            <rect x="85" y="48" width="196" height="93" rx="19" fill={fill('metal')} stroke="#6a859a" />
            {indices(11).map((i) => (
              <path key={i} d={'M' + (104 + i * 11) + ' 52v85'} stroke={fill('fin')} strokeWidth="6" />
            ))}
            <path d="M138 47V27h52v20" fill="#163f50" stroke="currentColor" />
            {indices(6).map((i) => (
              <rect key={i} x={144 + i * 7} y="31" width="3" height="5" fill="#d7b875" />
            ))}
            <path d="M221 45h37v5h-37Z" fill="#eca966" />
            <circle cx="286" cy="95" r="68" fill={fill('metal')} stroke="#718ba3" strokeWidth="2" />
            <circle
              cx="286"
              cy="95"
              r="58"
              fill="#061320"
              stroke={on ? 'currentColor' : '#426381'}
              strokeWidth="2"
            />
            <g transform="translate(286 95)">
              <g className={rotating ? 'turn' : ''}>
                {indices(7).map((i) => (
                  <path
                    key={i}
                    transform={'rotate(' + (i * 360) / 7 + ')'}
                    d="M-8 -12 Q-33 -35 -12 -50 Q-6 -54 14 -50 Q6 -36 9 -12Z"
                    fill={fill('fin')}
                    stroke="#7595ae"
                    strokeWidth=".5"
                  />
                ))}
              </g>
              <circle r="17" fill={fill('metal')} stroke="#a8c0d4" />
              <circle r="6" fill={on ? 'currentColor' : '#708499'} />
              {indices(12).map((i) => (
                <circle key={i} transform={'rotate(' + i * 30 + ')'} cy="-63" r="1.9" fill="#8aa2b6" />
              ))}
            </g>
            <path
              d="M163 28v-9H96 M240 45V13h40 M345 95h53v-23"
              fill="none"
              stroke="#7196ac"
              strokeDasharray="3 3"
            />
            <g className="engrave">
              <text x="47" y="22">
                ACCEL
              </text>
              <text x="287" y="16">
                TEMP
              </text>
              <text x="384" y="65">
                RPM
              </text>
            </g>
          </g>
        ) : (
          <g>
            <rect x="45" y="49" width="114" height="96" rx="8" stroke="#467782" fill="#0d333e" />
            <rect x="58" y="62" width="88" height="42" rx="3" fill="#0a1b2a" stroke="#478593" />
            <text x="102" y="87" textAnchor="middle" className="engrave">
              INA219
            </text>
            <rect x="76" y="114" width="52" height="20" fill="#091927" stroke="#7291a1" />
            <text x="102" y="128" textAnchor="middle" className="engrave">
              R100
            </text>
            <path d="M0 82H45M0 112H45" stroke="#7395ac" strokeWidth="3" />
            {indices(2).map((i) => {
              const live = !!((mask ?? 0) & (1 << i));
              const color = live ? 'currentColor' : '#597187';
              return (
                <g key={i} transform={'translate(0 ' + i * 82 + ')'}>
                  <path
                    d={'M159 ' + (i ? 36 : 75) + ' H175 V54 H200 M285 54H338'}
                    stroke={color}
                    strokeWidth="3"
                    fill="none"
                  />
                  <rect
                    x="199"
                    y="25"
                    width="88"
                    height="57"
                    rx="5"
                    fill={fill('metal')}
                    stroke="#648097"
                  />
                  <path
                    d={'M208 54H224 L258 ' + (live ? 54 : 41) + ' M258 54H277'}
                    fill="none"
                    stroke={color}
                    strokeWidth="2.5"
                  />
                  <circle cx="224" cy="54" r="3" fill={color} />
                  <circle cx="258" cy="54" r="3" fill={color} />
                  <text x="243" y="72" textAnchor="middle" className="engrave">
                    K{i + 1}
                  </text>
                  {live && <circle cx="363" cy="54" r="51" fill={fill('light')} />}
                  <circle
                    cx="363"
                    cy="54"
                    r="25"
                    fill={live ? '#304638' : '#0c1b2c'}
                    stroke={color}
                    strokeWidth="2"
                  />
                  {indices(8).map((j) => (
                    <circle
                      key={j}
                      transform={'rotate(' + j * 45 + ' 363 54)'}
                      cx="363"
                      cy="40"
                      r="3.5"
                      fill={live ? '#e4ffca' : '#42586a'}
                    />
                  ))}
                  <circle cx="363" cy="54" r="4" fill={color} />
                  <text x="363" y="20" className="engrave" textAnchor="middle">
                    {i ? 'LOW PRIORITY' : 'PRIMARY'}
                  </text>
                </g>
              );
            })}
          </g>
        )}
        <text x="13" y="181" className="engrave">
          {mask === null ? 'STATE UNKNOWN' : motor ? 'TB6612FNG   /   M1' : 'RELAY PAIR   /   K1 + K2'}
        </text>
        <text x="417" y="181" className="engrave" textAnchor="end">
          OUTPUT STATE
        </text>
      </svg>
      <div className="channels">
        {controls.map(([key, name]) => (
          <button key={key} type="button" aria-pressed={focus === key} onClick={() => select(key)}>
            {name}
          </button>
        ))}
      </div>
    </div>
  );
}
