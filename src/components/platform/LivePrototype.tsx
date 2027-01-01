import React, { useEffect, useState } from 'react';
import { Activity, Cpu, Download, Radio, ShieldCheck } from 'lucide-react';

import { summaryReport, type Sample, type Snapshot } from '../../services/prototype';
const card = 'rounded-xl border border-[#1E3352] bg-[#0A1422] p-5 min-w-0 space-y-4';
const button =
  'rounded-md border border-sky-800 px-3 py-2 text-sky-200 hover:bg-sky-900 disabled:opacity-40 disabled:cursor-not-allowed';
const scenes = ['normal', 'failure', 'disconnect', 'missing', 'malformed', 'invalid', 'reject', 'delay'];

function LocalTrace({ name, values }: { name: string; values: number[] }) {
  if (values.length < 2) return null;
  const lo = Math.min(...values),
    hi = Math.max(...values);
  const points = values
    .map((v, i) =>
      [(i * 240) / (values.length - 1), hi === lo ? 25 : 48 - (46 * (v - lo)) / (hi - lo)].join(','),
    )
    .join(' ');
  const label = name + ' · ' + lo.toFixed(3) + ' to ' + hi.toFixed(3);
  return (
    <div className="min-w-0 text-xs font-mono text-slate-300">
      {label}
      <svg
        role="img"
        aria-label={label}
        viewBox="0 0 240 50"
        preserveAspectRatio="none"
        className="w-full h-14 bg-slate-950 mt-1"
      >
        <polyline fill="none" stroke="#b8ff65" strokeWidth="1.5" points={points} />
      </svg>
    </div>
  );
}

export function Trend({ rows }: { rows: Sample[] }): React.ReactElement {
  const points = rows
    .map((r, i) => {
      if (r.prediction === 'unavailable') return '';
      const move = !i || rows[i - 1].prediction === 'unavailable' || r.ts - rows[i - 1].ts > 2500;
      return (move ? 'M' : 'L') + [(i * 400) / Math.max(1, rows.length - 1), 100 - r.severity].join(',');
    })
    .join(' ');
  return (
    <figure>
      <figcaption className="flex justify-between text-slate-400">
        <span>Anomaly score · 0–100</span>
        <span>{rows.length} samples</span>
      </figcaption>
      <svg
        className="w-full h-28 bg-[#06101D] mt-2 rounded"
        viewBox="0 0 400 100"
        preserveAspectRatio="none"
        role="img"
        aria-label="Anomaly score history. Dashed line at 40. Values available below."
      >
        <path d="M0 60 H400" stroke="#F59E0B" strokeDasharray="4 4" />
        <path fill="none" stroke="#38BDF8" strokeWidth="2" d={points} />
      </svg>
      <details>
        <summary className="cursor-pointer text-sky-300 mt-2">Samples and alerts</summary>
        <ol className="max-h-36 overflow-auto font-mono">
          {[...rows].reverse().map((r) => (
            <li
              key={r.ts}
              className={r.rule !== 'ok' || r.prediction === 'warning' ? 'text-amber-300' : ''}
            >
              {new Date(r.ts).toLocaleTimeString()} · {r.prediction === 'unavailable' ? '—' : r.severity}{' '}
              · {r.prediction} / {r.reason} · {r.rule}
            </li>
          ))}
        </ol>
      </details>
    </figure>
  );
}

export function LivePrototype() {
  const [token, setToken] = useState('');
  const [data, setData] = useState<Snapshot>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    if (!token) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const response = await fetch('/prototype/status', {
          headers: { Authorization: 'Bearer ' + token },
          signal: AbortSignal.timeout(3000),
          cache: 'no-store',
        });
        if (!response.ok) throw Error();
        const body: Snapshot = await response.json();
        if (active) {
          setData(body);
          setError('');
        }
      } catch {
        if (active) setError('Offline or invalid key · readings stale · controls locked');
      }
      if (active) timer = setTimeout(poll, 750);
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [token]);
  async function send(path: string, body: object) {
    try {
      const res = await fetch('/prototype/' + path, {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
        signal: AbortSignal.timeout(2500),
      });
      setNotice(
        res.ok
          ? path === 'command'
            ? 'Submitted · check the board response below'
            : 'Virtual scenario selected'
          : 'Rejected · verify permission and refresh approval',
      );
    } catch {
      setNotice('No confirmation received · verify the board locally');
    }
  }
  return (
    <section className="overflow-y-auto flex-1 p-4 md:p-7 text-sm text-slate-200">
      <div className="mx-auto max-w-7xl space-y-5">
        <header className="flex flex-wrap gap-4 items-center justify-between">
          <div>
            <p className="uppercase text-xs tracking-widest text-sky-300 flex items-center gap-2">
              <Radio size={15} /> PS-06 · Edge operations
            </p>
            <h1 className="text-2xl font-semibold mt-1">Live Prototype</h1>
          </div>
          {token && (
            <button
              className={button}
              onClick={() => {
                setToken('');
                setData(undefined);
                setError('');
                setNotice('');
              }}
            >
              Disconnect view
            </button>
          )}
        </header>
        {!token && (
          <form
            className={card}
            onSubmit={(e) => {
              e.preventDefault();
              setToken(String(new FormData(e.currentTarget).get('key')).trim());
            }}
          >
            <h2 className="text-lg">Connect to this service</h2>
            <p>
              Use the viewer key for summaries or the local operator key for USB readings and manual
              approval. Simulation accounts cannot control boards.
            </p>
            <label className="block">
              Service key{' '}
              <input
                className="bg-slate-950 border border-slate-600 rounded p-2 ml-2"
                type="password"
                required
                name="key"
                autoComplete="off"
              />
            </label>
            <button className={button}>Connect</button>
          </form>
        )}
        <p role="status" className="text-amber-300">
          {error || notice}
        </p>
        {data && (
          <>
            <div className="flex flex-wrap items-center gap-4">
              <strong className="uppercase text-lime-300">
                {data.mode} · {data.local ? 'local operator' : 'summary only'}
              </strong>
              <span>
                CPU {data.cpu}% · RSS {data.memory} MiB · {data.uptime}s online
              </span>
              <a
                className={button + ' flex gap-2 ml-auto'}
                download="prototype-report.json"
                href={
                  'data:application/json;charset=utf-8,' +
                  encodeURIComponent(JSON.stringify(summaryReport(data), null, 2))
                }
              >
                <Download size={16} /> Demo & benchmark report
              </a>
            </div>
            {data.local && data.mode === 'physical' && (
              <p>
                Available serial ports · {data.ports.join(', ') || 'none'} · Stop loads and restart the
                service with --industrial PORT or --energy PORT to change assignments.
              </p>
            )}
            <div className="grid xl:grid-cols-2 gap-4">
              {['industrial', 'energy'].map((zone, i) => {
                const rows = data.history[zone] || [],
                  last = rows.at(-1),
                  d = data.devices[zone];
                const stale =
                  !!error ||
                  !last ||
                  (data.mode !== 'replay' && (data.now - last.ts > 3000 || d?.online === false));
                const actions = i
                  ? [
                      ['reset', 'Reset latch'],
                      ['on1', 'Enable 1'],
                      ['on2', 'Enable 2'],
                      ['shed', 'Shed 2'],
                      ['off', 'All off'],
                    ]
                  : [
                      ['reset', 'Reset latch'],
                      ['on1', 'Start motor'],
                      ['off', 'Stop'],
                    ];
                return (
                  <article className={card} key={zone}>
                    <div className="flex items-center justify-between flex-wrap gap-2">
                      <h2 className="text-lg font-semibold flex gap-2 items-center">
                        <Cpu size={18} className="text-sky-300" />0{i + 1} ·{' '}
                        {i ? 'Energy' : 'Industrial'}
                      </h2>
                      <span
                        className={
                          'uppercase font-mono text-xs ' + (stale ? 'text-amber-300' : 'text-lime-300')
                        }
                      >
                        {last?.source || data.source} ·{' '}
                        {stale ? 'stale / offline' : data.mode === 'replay' ? 'replay' : 'streaming'}
                      </span>
                    </div>
                    {last ? (
                      <>
                        <div className="flex justify-between gap-3 flex-wrap">
                          <div>
                            Model<p className="text-xl">{last.prediction}</p>
                          </div>
                          <div>
                            Safety latch<p className="text-xl">{last.rule}</p>
                          </div>
                          <div>
                            Last output
                            <p className="text-xl">
                              {i
                                ? '1 ' +
                                  (last.state & 1 ? 'on' : 'off') +
                                  ' · 2 ' +
                                  (last.state & 2 ? 'on' : 'off')
                                : last.state
                                  ? 'running request'
                                  : 'off'}
                            </p>
                          </div>
                        </div>
                        <Trend rows={rows} />
                        <p>
                          {last.prediction === 'unavailable' ? (
                            'Check sensor health and calibration.'
                          ) : (
                            <>
                              Largest deviation · {last.reason} · Alert share (drift proxy) {last.drift}%
                            </>
                          )}
                        </p>
                        <p className="font-mono text-xs break-all text-slate-400">
                          Model {last.version} · p95{' '}
                          {last.version === 'uncalibrated' ? '—' : last.p95.toFixed(4) + ' ms'}
                        </p>
                      </>
                    ) : (
                      <p>No samples for this zone.</p>
                    )}
                    {d && (
                      <>
                        <div className="border-t pt-3 space-y-2">
                          <p>
                            {d.port || 'Virtual USB'} · Enable mask {d.enabled} · Health mask {d.health}
                          </p>
                          {!stale && (
                            <div className="flex flex-wrap gap-3 font-mono text-sky-200">
                              {Object.entries(d.readings)
                                .filter(([k]) => k !== 'reserved')
                                .map(([k, v]) => (
                                  <span key={k}>
                                    {k} {v.toFixed(3)}
                                  </span>
                                ))}
                              {i === 1 && <span>{d.wh.toFixed(5)} Wh</span>}
                            </div>
                          )}
                          {!stale && Object.values(d.traces).some((v) => v.length > 1) && (
                            <details>
                              <summary className="cursor-pointer text-sky-300">
                                Local sensor trends · last 60 valid readings
                              </summary>
                              <div className="grid sm:grid-cols-2 gap-3 mt-2">
                                {Object.entries(d.traces).map(([name, values]) => (
                                  <LocalTrace key={name} name={name} values={values} />
                                ))}
                              </div>
                            </details>
                          )}
                          <div className="flex flex-wrap gap-2">
                            {actions.map(([op, label]) => (
                              <button
                                key={op}
                                className={button}
                                disabled={
                                  stale ||
                                  !d.nonce ||
                                  !!d.queue ||
                                  (op.startsWith('on') &&
                                    (last?.rule !== 'ok' || !(d.enabled & Number(op.at(-1)))))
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
                                        '? Check manual switches and clear the area.',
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
                            ))}
                          </div>
                          <p aria-live="polite">Board response · {d.ack}</p>
                          {d.scene && (
                            <label>
                              Virtual fault lab{' '}
                              <select
                                value={d.scene}
                                className="bg-slate-900 p-2 rounded"
                                onChange={(e) => void send('scenario', { zone, scene: e.target.value })}
                              >
                                {[
                                  ...scenes,
                                  ...(i
                                    ? ['peak', 'overcurrent', 'unexpected']
                                    : ['vibration', 'heat', 'unstable', 'stall']),
                                ].map((s) => (
                                  <option key={s}>{s}</option>
                                ))}
                              </select>
                            </label>
                          )}
                        </div>
                        <details>
                          <summary className="cursor-pointer text-sky-300">
                            Model registry & service health
                          </summary>
                          <p>
                            {d.samples} samples · {d.errors} errors ({(100 * d.errorRate).toFixed(1)}%) ·{' '}
                            {d.gaps} gaps · queue {d.queue}/1
                          </p>
                          <p>
                            p50 / p95 / p99 ms · {d.latency.map((n) => n.toFixed(4)).join(' / ') || '—'}{' '}
                            · {d.throughput?.toFixed(0) || '—'} scores/s (compute only)
                          </p>
                          {d.training.length ? (
                            d.training.map((t, j) => (
                              <p key={j} className="break-all">
                                {new Date(t.created * 1000).toLocaleString()} · {t.rows} rows · ONNX p95{' '}
                                {t.p95.toFixed(4)} ms · {t.version}
                              </p>
                            ))
                          ) : (
                            <p>No saved training runs.</p>
                          )}
                        </details>
                      </>
                    )}
                  </article>
                );
              })}
            </div>
            <div className="grid lg:grid-cols-2 gap-4">
              <article className={card}>
                <h2 className="text-lg flex gap-2 items-center">
                  <Activity size={18} />
                  03 · Amravati · Simulation
                </h2>
                <p>Rajkamal Chowk · modeled queue length</p>
                {Object.entries(data.civic).map(([k, v]) => (
                  <label className="block capitalize" key={k}>
                    {k} · {v}
                    <meter
                      className="w-full block"
                      min="0"
                      max={Math.max(60, data.civic.baseline)}
                      value={v}
                    />
                  </label>
                ))}
                <a className="text-sky-300" href="#/amravati-command-center">
                  Open traffic simulation →
                </a>
              </article>
              <article className={card}>
                <h2 className="text-lg flex gap-2 items-center">
                  <ShieldCheck size={18} />
                  Privacy boundary
                </h2>
                <p>
                  Summary records · {data.accepted} accepted · {data.rejected} rejected
                </p>
                <p>
                  {data.forwarded === null
                    ? 'Outbound relay disabled'
                    : data.forwarded + ' forwarded · ' + data.networkErrors + ' network errors'}
                </p>
                <p className="text-slate-400">
                  Only status, model diagnostics and output states are eligible for sync. Local readings
                  and credentials are excluded from reports.
                </p>
              </article>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
