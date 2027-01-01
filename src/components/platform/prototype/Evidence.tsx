import { useState } from 'react';
import { Download, ShieldCheck } from 'lucide-react';
import {
  zones,
  zoneState,
  summaryCSV,
  summaryReport,
  type PanelProps,
  type Experiment,
  type Counts,
} from '../../../services/prototype';
import { Ledger } from './Operations';

function Confusion({ counts: c }: { counts: Counts }) {
  return (
    <div className="facts">
      <div>
        True positives<b>{c.tp}</b>
      </div>
      <div>
        False positives<b>{c.fp}</b>
      </div>
      <div>
        True negatives<b>{c.tn}</b>
      </div>
      <div>
        Missed faults<b>{c.fn}</b>
      </div>
    </div>
  );
}

function Result({ result: r }: { result: Experiment }) {
  return (
    <section className={'box ' + r.zone}>
      <div className="row">
        <h2>{r.zone === 'industrial' ? 'Industrial' : 'Energy'}</h2>
        <span>{new Date(r.ts).toLocaleString()}</span>
      </div>
      <p>
        Synthetic · {r.testRows} held-out frames · {r.durationMs.toFixed(1)} ms total
      </p>
      {r.kind === 'federation' ? (
        <>
          <h3>
            FedAvg · {r.client_count} clients · {r.trainRows} training frames
          </h3>
          <p>Features · {r.features.join(', ')}</p>
          <div className="table">
            <table>
              <thead>
                <tr>
                  <th>Round</th>
                  <th>Test loss</th>
                  <th>F1</th>
                  <th>F1 trend</th>
                </tr>
              </thead>
              <tbody>
                {r.rounds.map((s) => (
                  <tr key={s.round}>
                    <td>{s.round}</td>
                    <td>{s.loss.toFixed(4)}</td>
                    <td>{s.f1.toFixed(3)}</td>
                    <td>
                      <progress aria-label={'Round ' + s.round + ' F1'} max="1" value={s.f1} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Confusion counts={r.rounds[r.rounds.length - 1]} />
        </>
      ) : (
        <>
          <h3>Reference profile · NumPy</h3>
          <div className="facts">
            {r.latency.map((v, i) => (
              <div key={i}>
                {['p50', 'p95', 'p99'][i]} ms<b>{v.toFixed(4)}</b>
              </div>
            ))}
            <div>
              Scores/s<b>{Math.round(r.throughput)}</b>
            </div>
          </div>
          <Confusion counts={r} />
        </>
      )}
    </section>
  );
}
function Experiments({ props, kind }: { props: PanelProps; kind: Experiment['kind'] }) {
  const { data, send } = props;
  const [pending, setPending] = useState('');
  const runs = data.experiments.filter((r) => r.kind === kind);
  const training = kind === 'federation';
  return (
    <>
      <div className="box">
        <h2>{training ? 'Federated Learning' : 'Benchmark lab'}</h2>
        <p>
          {training
            ? 'Four in-process FedAvg rounds across three synthetic clients from one domain. Industrial and energy weights stay separate. The test client uses a separate seed.'
            : 'Measure reference scoring latency on balanced virtual normal and fault windows. Throughput covers compute only.'}
        </p>
        <p>
          Industrial · vibration and unstable speed. Energy · peak and unexpected demand. Synthetic
          results do not validate field performance or activate models.
        </p>
        {data.local && data.mode === 'virtual' ? (
          <div className="buttons">
            {zones.map((zone) => (
              <button
                className="primary"
                key={zone}
                disabled={props.offline || data.busy || !!pending}
                onClick={async () => {
                  setPending(zone);
                  try {
                    await send('experiment', { zone, kind });
                  } finally {
                    setPending('');
                  }
                }}
              >
                {pending === zone ? 'Running…' : (training ? 'Train ' : 'Benchmark ') + zone}
              </button>
            ))}
          </div>
        ) : (
          <p>Available to a virtual operator. Physical measurements never enter these jobs.</p>
        )}
      </div>
      {runs.length > 0 && (
        <div className="duo">
          {zones.map((zone) => {
            const result = runs.find((r) => r.zone === zone);
            return result ? <Result key={zone} result={result} /> : null;
          })}
        </div>
      )}
    </>
  );
}
export function Models(props: PanelProps) {
  return (
    <>
      <div className="row">
        <h2>MLOps Center</h2>
        <span>Approval required for every deployment</span>
      </div>
      <div className="duo">
        {zones.map((zone) => {
          const { last, device: d, stale } = zoneState(props, zone);
          return (
            <section className={'box ' + zone} key={zone}>
              <div className="row">
                <h2>{zone === 'industrial' ? 'Industrial' : 'Energy'}</h2>
                <span className="pill">{stale ? 'Stale' : last?.source}</span>
              </div>
              <h3>State-conditioned anomaly profile</h3>
              <code>{last?.version ?? 'No profile reported'}</code>
              {last?.version === 'uncalibrated' && (
                <p className="warn">
                  Collect normal frames for every output mask. Review and approve a profile locally
                  before inference.
                </p>
              )}
              <div className="row">
                Drift proxy · last 60 valid scores
                <b>{last && last.prediction !== 'unavailable' ? last.drift + '% alerts' : '—'}</b>
              </div>
              {last && last.prediction !== 'unavailable' && (
                <progress aria-label="Alert share" value={last.drift} max={100} />
              )}
              <div className="facts three">
                {[0, 1, 2].map((i) => (
                  <div key={i}>
                    {['p50', 'p95', 'p99'][i]} ms
                    <b>
                      {(
                        d?.latency[i] ??
                        (i === 1 && last?.prediction !== 'unavailable' ? last?.p95 : undefined)
                      )?.toFixed(4) ?? '—'}
                    </b>
                  </div>
                ))}
              </div>
              {d && (
                <>
                  <p>
                    {d.throughput
                      ? Math.round(d.throughput) + ' scores/s · local compute only'
                      : 'No measured throughput yet'}
                  </p>
                  <h3>Training history · local registry</h3>
                  {d.training.length ? (
                    [...d.training].reverse().map((t, j) => (
                      <details key={j}>
                        <summary>
                          {new Date(t.created * 1000).toLocaleString()} · {t.rows} rows
                        </summary>
                        <p>
                          ONNX p95 {t.p95.toFixed(4)} ms ·{' '}
                          {t.version === last?.version ? 'Active' : 'Stored'}
                        </p>
                        <code>{t.version}</code>
                      </details>
                    ))
                  ) : (
                    <p>
                      No saved candidates in this session. Train a profile locally, then restart to load
                      reviewed changes.
                    </p>
                  )}
                </>
              )}
            </section>
          );
        })}
      </div>
      <Experiments props={props} kind="federation" />
    </>
  );
}

type Checks = Record<string, { valid: boolean; entries: number; brokenAt: number | null }>;
export function Privacy({ props, verify }: { props: PanelProps; verify: () => Promise<Checks> }) {
  const { data } = props;
  const [checks, setChecks] = useState<Checks>();
  const [state, setState] = useState('');
  return (
    <>
      <div className="row">
        <h2>Privacy & Security</h2>
        <span className="pill">{data.local ? 'Local operator' : 'Read only'}</span>
      </div>
      <div className="duo">
        <section className="box">
          <h3>Data boundary</h3>
          <p>
            Raw samples, device connection details, fitted parameters and command credentials stay on the local edge.
          </p>
          <h3>Permitted summary fields</h3>
          <div className="buttons">
            {data.fields.map((k) => (
              <span key={k} className="tag">
                {k}
              </span>
            ))}
          </div>
          <p>
            {data.mode === 'central'
              ? 'Inbound snapshots require a zone key and a fresh timestamp.'
              : data.forwarded === null
                ? 'Outbound synchronization disabled.'
                : 'Verified HTTPS · latest fresh snapshot per zone.'}
          </p>
        </section>
        <section className="box">
          <h3>Service counters</h3>
          <div className="facts three">
            <div>
              Accepted<b>{data.accepted}</b>
            </div>
            <div>
              Rejected<b>{data.rejected}</b>
            </div>
            <div>
              Auth denied<b>{data.denied}</b>
            </div>
          </div>
          <p>
            Accepted and rejected count summary records. Access denials count failed authentication and
            role checks since startup.
          </p>
          {data.local && (
            <>
              <button
                disabled={props.offline || state === 'Verifying…'}
                onClick={async () => {
                  setState('Verifying…');
                  setChecks(undefined);
                  try {
                    setChecks(await verify());
                    setState('Checked ' + new Date().toLocaleTimeString());
                  } catch {
                    setState('Unable to verify');
                  }
                }}
              >
                <ShieldCheck size={15} /> Verify audit chains
              </button>
              <span role="status">{state}</span>
              {checks &&
                Object.entries(checks).map(([zone, v]) => (
                  <div className="row" key={zone}>
                    {zone} · {v.entries} entries
                    <b className={!v.valid ? 'warn' : ''}>
                      {v.valid
                        ? 'Chain intact'
                        : v.brokenAt === null
                          ? 'No verified entries'
                          : 'Break at ' + v.brokenAt}
                    </b>
                  </div>
                ))}
            </>
          )}
        </section>
      </div>
      {data.local && <Ledger {...props} />}
    </>
  );
}
export function Reports(props: PanelProps) {
  const { data } = props;
  const count = zones.reduce((n, z) => n + (data.history[z]?.length ?? 0), 0);
  return (
    <>
      <section className="box">
        <div className="row">
          <h2>Reports & Benchmarking</h2>
          <span>{count} summary rows</span>
        </div>
        <p>
          Download up to 120 recent summaries per zone. JSON includes available latency statistics and
          synthetic experiment results. Both formats exclude sensor readings, credentials, port names and
          command challenges.
        </p>
        <div className="buttons">
          <a
            download="urjasetu-report.json"
            href={
              'data:application/json;charset=utf-8,' +
              encodeURIComponent(JSON.stringify(summaryReport(data), null, 2))
            }
          >
            <Download size={15} /> Demo & benchmark report
          </a>
          <a
            download="urjasetu-summary.csv"
            href={'data:text/csv;charset=utf-8,' + encodeURIComponent(summaryCSV(data))}
          >
            <Download size={15} /> Summary CSV
          </a>
        </div>
      </section>
      <Experiments props={props} kind="benchmark" />
    </>
  );
}
