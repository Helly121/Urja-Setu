import React, { useState } from 'react';
import { Fan, Zap, CheckCircle2 } from 'lucide-react';
import {
  linkLabel,
  zoneState,
  zones,
  type Detail,
  type PanelProps,
  type Zone,
  type Sample,
} from '../../../services/prototype';
import { Equipment } from './Equipment';

const channels: Record<string, [string, string, number]> = {
  rpm: ['Speed', 'rpm', 0],
  rms_g: ['Vibration', 'g RMS', 3],
  peak_g: ['Peak', 'g', 3],
  temp_c: ['Temperature', '°C', 1],
  volts: ['Voltage', 'V', 2],
  ma: ['Current', 'mA', 1],
  mw: ['Power', 'mW', 0],
};
const actions = {
  industrial: [
    ['reset', 'Reset latch'],
    ['on1', 'Start motor'],
    ['off', 'Stop'],
  ],
  energy: [
    ['reset', 'Reset latch'],
    ['on1', 'Enable 1'],
    ['on2', 'Enable 2'],
    ['shed', 'Shed 2'],
    ['off', 'All off'],
  ],
};

export function Sensor({ device, focus }: { device: Detail; focus: string }) {
  const [title, unit, precision] = channels[focus],
    values = device.traces[focus] ?? [];
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const points = values
    .map((v, i) =>
      [
        (i * 360) / Math.max(1, values.length - 1),
        hi === lo ? 26 : 49 - (46 * (v - lo)) / (hi - lo),
      ].join(','),
    )
    .join(' ');
  return (
    <div className="trace">
      <div className="row">
        <strong>{title}</strong>
        <span>
          {values.length
            ? lo.toFixed(precision) + ' – ' + hi.toFixed(precision) + ' ' + unit
            : 'Waiting for healthy telemetry'}
        </span>
      </div>
      {values.length > 0 && (
        <svg
          role="img"
          aria-label={title + ' over ' + values.length + ' samples'}
          className="plot"
          viewBox="0 0 360 52"
          preserveAspectRatio="none"
        >
          <polygon points={'0,52 ' + points + ' 360,52'} fill="currentColor" opacity=".09" />
          <polyline points={points} stroke="currentColor" strokeWidth="1.8" fill="none" />
        </svg>
      )}
      {values.length > 0 && (
        <div className="row minor">
          <span>{values.length} readings · auto scale</span>
          <span>latest</span>
        </div>
      )}
    </div>
  );
}
export function Trend({ rows }: { rows: Sample[] }): React.ReactElement {
  const path = rows
    .map((r, i) => {
      if (r.prediction === 'unavailable') return '';
      const gap = !i || rows[i - 1].prediction === 'unavailable' || r.ts - rows[i - 1].ts > 2500;
      return (gap ? 'M' : 'L') + [(i * 400) / Math.max(1, rows.length - 1), 100 - r.severity].join(',');
    })
    .join(' ');
  return (
    <figure className="trace">
      <figcaption className="row">
        <strong>Anomaly score · 0–100</strong>
        <span>Warning at 40</span>
      </figcaption>
      <svg
        role="img"
        className="plot"
        aria-label="Score history with warning threshold. Values below."
        viewBox="0 0 400 100"
        preserveAspectRatio="none"
      >
        <path d="M0 60H400" stroke="#fbbe61" strokeDasharray="4 4" />
        <path d={path} fill="none" stroke="currentColor" strokeWidth="3" />
      </svg>
      <details>
        <summary>Samples and alerts ({rows.length})</summary>
        <ol className="log">
          {[...rows].reverse().map((r) => (
            <li key={r.ts} className={r.rule !== 'ok' || r.prediction === 'warning' ? 'warn' : ''}>
              {new Date(r.ts).toLocaleTimeString()} · {r.prediction === 'unavailable' ? '—' : r.severity}{' '}
              · {r.prediction} / {r.reason} · {r.rule}
            </li>
          ))}
        </ol>
      </details>
    </figure>
  );
}
export function ResponseLine({ device: d }: { device: Detail }) {
  return (
    <div className="response" aria-live="polite">
      {d.confirmed === true && <CheckCircle2 size={14} />} {d.ack}
      {d.confirmed === true ? ' · telemetry matched' : d.confirmed === false ? ' · output changed' : ''}
    </div>
  );
}
function ZoneTwin({ zone, props }: { zone: Zone; props: PanelProps }) {
  const { data, send } = props;
  const { rows, last, device: d, stale, locked } = zoneState(props, zone);
  const motor = zone === 'industrial';
  const [focus, setFocus] = useState(motor ? 'rpm' : 'mw');
  const mask = stale || !last ? null : last.state;
  const health =
    mask === null
      ? 'Unknown'
      : motor
        ? mask
          ? 'Enabled'
          : 'Off'
        : ['All off', 'Load 1', 'Load 2', 'Both on'][mask];
  const score = last && last.prediction !== 'unavailable' ? last.severity : '—';
  const Icon = motor ? Fan : Zap;
  const local = d && !stale && Object.keys(d.readings).length > 0;
  return (
    <article className={'box twin ' + zone}>
      <header className="row">
        <div className="identity">
          <span>
            <Icon size={21} />
          </span>
          <div>
            <small>{motor ? '01 / Rotary drive' : '02 / DC distribution'}</small>
            <h2>{motor ? 'Industrial' : 'Energy'}</h2>
          </div>
        </div>
        <span className={'pill ' + (stale ? 'warn' : '')}>
          {d ? linkLabel(d, data.mode) + ' · ' : ''}
          {stale ? 'Stale / offline' : d ? 'Online' : data.mode === 'replay' ? 'Replay' : last?.source}
        </span>
      </header>
      <Equipment
        zone={zone}
        mask={mask}
        focus={focus}
        select={setFocus}
        rpm={local ? d.readings.rpm : undefined}
      />
      <div className="facts three">
        <div>
          Output<b>{health}</b>
        </div>
        <div>
          Interlock
          <b className={last?.rule !== 'ok' ? 'warn' : ''}>
            {stale
              ? 'Unknown'
              : last?.rule === 'sensor' && d?.health === (motor ? 3 : 1)
                ? 'Reset needed'
                : last?.rule}
          </b>
        </div>
        <div>
          Anomaly
          <b className={last?.prediction === 'warning' ? 'warn' : ''}>
            {stale ? '—' : score + ' · ' + last?.prediction}
          </b>
        </div>
      </div>
      {local ? (
        <>
          <div className="readings">
            {Object.entries(d.readings)
              .filter(([k]) => channels[k])
              .map(([key, v]) => {
                const [label, unit, places] = channels[key];
                return (
                  <button key={key} onClick={() => setFocus(key)} aria-pressed={focus === key}>
                    <span>{label}</span>
                    <strong>
                      {v.toFixed(places)} <em>{unit}</em>
                    </strong>
                  </button>
                );
              })}
            {!motor && (
              <div>
                <span>Session</span>
                <strong>
                  {d.wh.toFixed(4)} <em>Wh</em>
                </strong>
              </div>
            )}
          </div>
          <Sensor device={d} focus={focus} />
        </>
      ) : (
        <p className="hint">
          {stale
            ? 'No current sample. Outputs unknown.'
            : d
              ? 'Check the sensor connection and health mask.'
              : channels[focus][0] + ' · Raw readings stay on the local edge.'}
        </p>
      )}
      {d && (
        <div>
          <div className="buttons">
            {actions[zone].map(([op, label]) => {
              const bit = Number(op.at(-1));
              return (
                <button
                  type="button"
                  key={op}
                  className={op === 'off' ? 'stop' : op.startsWith('on') ? 'primary' : ''}
                  disabled={
                    locked ||
                    (op.startsWith('on') &&
                      (last?.rule !== 'ok' || !(d.enabled & bit) || !!(last.state & bit))) ||
                    (op === 'shed' && !(last?.state && last.state & 2)) ||
                    (op === 'reset' && !!last?.state)
                  }
                  onClick={() => {
                    if (
                      window.confirm(
                        'Approve ' +
                          label +
                          ' on ' +
                          data.mode +
                          ' ' +
                          zone +
                          '? Check switches and clear the area.',
                      )
                    )
                      void send('command', {
                        source: data.mode,
                        zone,
                        op,
                        nonce: d.nonce,
                        approved: true,
                      });
                  }}
                >
                  {label}
                </button>
              );
            })}
          </div>
          <ResponseLine device={d} />
        </div>
      )}
      <Trend rows={rows} />
      {d && Object.keys(d.impacts).length > 0 && !stale && (
        <details>
          <summary>Feature contributions · {last?.reason} leads</summary>
          <p>
            Deviation from the profile for this output state. A value of 4 or more triggers a warning.
          </p>
          {Object.entries(d.impacts)
            .sort((a, b) => b[1] - a[1])
            .map(([k, v]) => (
              <div key={k} className="bar">
                <span>{k}</span>
                <progress max={Math.max(8, ...Object.values(d.impacts))} value={v} />
                <b>{v.toFixed(2)}</b>
              </div>
            ))}
        </details>
      )}
    </article>
  );
}

export function Twin(props: PanelProps) {
  return (
    <div className="duo">
      {zones.map((zone) => (
        <ZoneTwin key={zone} zone={zone} props={props} />
      ))}
    </div>
  );
}
