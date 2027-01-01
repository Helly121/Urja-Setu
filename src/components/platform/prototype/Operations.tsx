import { useState } from 'react';
import { linkLabel, zoneState, zones, type PanelProps, type Zone } from '../../../services/prototype';
import { ResponseLine } from './Twin';

export function Ledger({ data }: PanelProps) {
  const [filter, setFilter] = useState('all');
  const events = zones
    .flatMap((zone) => (data.devices[zone]?.events ?? []).map((e) => ({ ...e, zone })))
    .filter((e) => filter === 'all' || filter === e.zone)
    .sort((a, b) => b.ts.localeCompare(a.ts));
  return (
    <section className="box">
      <div className="row">
        <h2>Operator trail</h2>
        <select aria-label="Filter events" value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">Both zones</option>
          {zones.map((z) => (
            <option key={z}>{z}</option>
          ))}
        </select>
      </div>
      <div className="table">
        <table>
          <thead>
            <tr>
              <th>Time</th>
              <th>Zone</th>
              <th>Event</th>
              <th>Action</th>
              <th>Result</th>
              <th>Output mask</th>
            </tr>
          </thead>
          <tbody>
            {events.slice(0, 50).map((e) => (
              <tr key={e.zone + e.id}>
                <td>{new Date(e.ts).toLocaleTimeString()}</td>
                <td>{e.zone}</td>
                <td>{e.action}</td>
                <td>{e.op || '—'}</td>
                <td>{e.result || '—'}</td>
                <td>{e.state ?? '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!events.length && <p>No events recorded in this session.</p>}
    </section>
  );
}

export function Decisions(props: PanelProps) {
  const { data, send } = props;
  return (
    <>
      <div className="row">
        <h2>AI Decision Center</h2>
        <span>Manual approval · local control only</span>
      </div>
      <div className="duo">
        {zones.map((zone) => {
          const { device: d, last, stale, locked } = zoneState(props, zone);
          const plan = d?.decision;
          const action =
            plan?.op === 'shed'
              ? 'Shed low-priority load 2'
              : zone === 'energy'
                ? 'Switch off both loads'
                : 'Stop the motor';
          function review(answer: string) {
            if (!plan || !d || locked) return;
            if (
              answer === 'approve' &&
              !window.confirm('Approve on ' + data.mode + ' ' + zone + '? ' + action)
            )
              return;
            void send('review', {
              zone,
              source: data.source,
              decision: plan.id,
              nonce: d.nonce,
              answer,
            });
          }
          return (
            <section key={zone} className={'box ' + zone}>
              <div className="row">
                <h2>{zone === 'industrial' ? 'Industrial' : 'Energy'}</h2>
                <span className="pill">{stale ? 'stale' : (plan?.status ?? last?.prediction)}</span>
              </div>
              {stale ? (
                <p>Waiting for fresh telemetry. Verify outputs locally.</p>
              ) : last?.rule !== 'ok' ? (
                <p className="warn">
                  Safety latch · {last?.rule}. Check sensor health and the physical enable before a
                  manual reset.
                </p>
              ) : plan ? (
                <>
                  <h3>{action}</h3>
                  <p>
                    {new Date(plan.ts).toLocaleTimeString()} · {plan.reason} triggered this warning.
                    Current score {last?.severity}/100.{' '}
                    {plan.op === 'shed'
                      ? 'Channel 1 will keep its current state.'
                      : 'Confirm that the equipment can stop safely.'}
                  </p>
                  {plan.status === 'open' && (
                    <div className="buttons">
                      <button className="primary" disabled={locked} onClick={() => review('approve')}>
                        Approve action
                      </button>
                      <button disabled={locked} onClick={() => review('decline')}>
                        Decline
                      </button>
                    </div>
                  )}
                  {plan.status === 'declined' && <p>Declined for this warning. Outputs unchanged.</p>}
                </>
              ) : (
                <p>
                  {!d
                    ? 'Read-only summary. Review any warning at the local edge.'
                    : last?.prediction === 'unavailable'
                      ? 'A healthy sample and an approved profile are required.'
                      : last?.prediction === 'warning'
                        ? 'Warning with outputs off. Inspect for unexpected demand or movement.'
                        : 'No actionable warning. Monitoring continues.'}
                </p>
              )}
              {d && <ResponseLine device={d} />}
            </section>
          );
        })}
      </div>
      {data.local && <Ledger {...props} />}
    </>
  );
}

const common = {
  normal: 'Restore normal sampling without restarting outputs.',
  failure: 'Mark sensors unhealthy and latch the zone off.',
  disconnect: 'Lose the board connection. The board watchdog expires after three seconds.',
  missing: 'Drop sample frames.',
  malformed: 'Emit truncated JSON.',
  invalid: 'Send an out-of-range measurement.',
  reject: 'Reject new start commands.',
  delay: 'Withhold replies past the ACK deadline.',
};
const presets: Record<Zone, Record<string, string>> = {
  industrial: {
    normal: common.normal,
    vibration: 'Raise RMS to 0.55 g. With the motor enabled, review the recommended stop.',
    unstable: 'Alternate shaft speed to test stability detection.',
    heat: 'Simulate a 61 °C thermal trip.',
    stall: 'Remove RPM pulses after the startup allowance.',
    ...Object.fromEntries(Object.entries(common).slice(1)),
  },
  energy: {
    normal: common.normal,
    peak: 'Add 175 mA while a channel is enabled. Enable load 2 first to review shedding.',
    unexpected: 'Add 80 mA independently of relay commands.',
    overcurrent: 'Simulate a 610 mA interlock trip.',
    ...Object.fromEntries(Object.entries(common).slice(1)),
  },
};

export function Lab(props: PanelProps) {
  const { data, send } = props;
  const [seconds, setSeconds] = useState(10);
  if (!data.local || data.mode !== 'virtual')
    return (
      <section className="box">
        <h2>Scenario Lab locked</h2>
        <p>
          Only a local virtual operator may inject faults. Start the virtual service and connect with its
          operator key.
        </p>
      </section>
    );
  return (
    <>
      <div className="row">
        <h2>Virtual Hardware Scenario Lab</h2>
        <label>
          Duration{' '}
          <select value={seconds} onChange={(e) => setSeconds(Number(e.target.value))}>
            {[10, 30, 60, 0].map((n) => (
              <option key={n} value={n}>
                {n ? n + ' seconds' : 'Until cleared'}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="duo">
        {zones.map((zone) => {
          const { device: d, last, stale } = zoneState(props, zone);
          if (!d) return null;
          return (
            <section className={'box ' + zone} key={zone}>
              <div className="row">
                <h2>{zone === 'industrial' ? 'Industrial' : 'Energy'}</h2>
                <span className="pill">
                  {d.scene} {d.until && Math.max(0, Math.ceil((d.until - data.now) / 1000)) + 's'}
                </span>
              </div>
              <div className="facts three">
                <div>
                  Link<b>{stale ? 'Offline' : 'Streaming'}</b>
                </div>
                <div>
                  Model<b>{stale ? '—' : last?.prediction}</b>
                </div>
                <div>
                  Latch<b>{stale ? '—' : last?.rule}</b>
                </div>
              </div>
              <div className="scenes">
                {Object.entries(presets[zone]).map(([scene, help]) => (
                  <button
                    key={scene}
                    aria-pressed={scene === d.scene}
                    onClick={() => void send('scenario', { zone, scene, seconds })}
                  >
                    <strong>{scene}</strong>
                    <span>{help}</span>
                  </button>
                ))}
              </div>
            </section>
          );
        })}
      </div>
      <p>
        Restoring normal input never clears a safety latch. Review the decision or reset the latch in
        Digital twin after recovery.
      </p>
    </>
  );
}

function duration(ms: number) {
  return [Math.floor(ms / 3600000), Math.floor(ms / 60000) % 60, Math.floor(ms / 1000) % 60]
    .map((n) => String(n).padStart(2, '0'))
    .join(':');
}
export function Fleet(props: PanelProps) {
  const { data } = props;
  const [assign, setAssign] = useState({ industrial: '', energy: '' });
  const hasUSB = Object.values(data.devices).some(d => d.transport === 'usb');
  return (
    <>
      <div className="row">
        <h2>Device Management</h2>
        <span>Service uptime · {duration(data.uptime * 1000)}</span>
      </div>
      <div className="box facts">
        <div>
          Host CPU<b>{data.cpu}%</b>
        </div>
        <div>
          Process RSS<b>{data.memory} MiB</b>
        </div>
        <div>
          Forwarded<b>{data.forwarded ?? 'Disabled'}</b>
        </div>
        <div>
          Network errors<b>{data.networkErrors ?? '—'}</b>
        </div>
      </div>
      <div className="duo">
        {zones.map((zone) => {
          const { device: d, last, stale } = zoneState(props, zone);
          return (
            <section className={'box ' + zone} key={zone}>
              <div className="row">
                <h2>{zone === 'industrial' ? 'Industrial' : 'Energy'}</h2>
                <span className={'pill ' + (stale ? 'warn' : '')}>
                  {d && linkLabel(d, data.mode) + ' · '}
                  {stale ? 'Offline' : data.mode === 'replay' ? 'Recorded' : d ? 'Online' : last?.source}
                </span>
              </div>
              {d ? (
                <>
                  <div className="row">
                    <span>{d.transport === 'wifi' ? 'Mutual TLS' : 'Device'} · {d.port || d.identity}</span>
                    {d.transport === 'wifi' && <span>Auth failures · {d.authErrors}</span>}
                  </div>
                  <div className="facts three">
                    <div>
                      ACK RTT<b>{stale || d.ackMs == null ? '—' : d.ackMs.toFixed(2) + ' ms'}</b>
                    </div>
                    <div>
                      RTT p95<b>{stale || d.ackP95 == null ? '—' : d.ackP95.toFixed(2) + ' ms'}</b>
                    </div>
                    <div>
                      Link<b>{stale ? 'Waiting' : 'Streaming'}</b>
                    </div>
                    <div>
                      Sequence<b>{d.seq ?? '—'}</b>
                    </div>
                    <div>
                      Sample age<b>{d.ageMs === null ? '—' : d.ageMs + ' ms'}</b>
                    </div>
                    <div>
                      Board uptime<b>{d.deviceMs === null ? '—' : duration(d.deviceMs)}</b>
                    </div>
                    <div>
                      Samples<b>{d.samples}</b>
                    </div>
                    <div>
                      Queue<b>{d.queue} / 1</b>
                    </div>
                    <div>
                      Reconnects<b>{d.reconnects}</b>
                    </div>
                    <div>
                      Failed cycles<b>{d.errors}</b>
                    </div>
                    <div>
                      Error rate<b>{(d.errorRate * 100).toFixed(1)}%</b>
                    </div>
                    <div>
                      Missed frames<b>{d.gaps}</b>
                    </div>
                  </div>
                  {d.lastError && <p className="warn">Last failure · {d.lastError}</p>}
                    <h3>Last sensor health</h3>
                  {(zone === 'industrial' ? ['MPU6050', 'DS18B20'] : ['INA219']).map((sensor, i) => (
                    <div className="row" key={sensor}>
                      {sensor}
                      <b>{stale ? 'Unknown' : d.health & (1 << i) ? 'Healthy' : 'Check wiring'}</b>
                    </div>
                  ))}
                  <div className="row">
                    Manual enables
                    <b>
                      {stale
                        ? 'Unknown'
                        : [1, 2]
                            .slice(0, zone === 'industrial' ? 1 : 2)
                            .map((n) => 'CH' + n + ' ' + (d.enabled & n ? 'closed' : 'open'))
                            .join(' · ')}
                    </b>
                  </div>
                  <ResponseLine device={d} />
                </>
              ) : (
                <p>
                  {last ? 'Last summary · ' + new Date(last.ts).toLocaleString() : 'No summary received'}
                  . Diagnostics are local to the edge.
                </p>
              )}
            </section>
          );
        })}
      </div>
      {data.local && (
        <p>ACK RTT measures the command and board reply, including processing. The 95th percentile
          covers up to 120 exchanges on the current link. Virtual Wi-Fi uses loopback.</p>
      )}
      {data.local && hasUSB && data.mode === 'physical' && (
        <section className="box">
          <h2>USB assignment</h2>
          <p>
            Discover ports and prepare the next launch. Stop and isolate loads before restarting the
            service. This does not switch live devices.
          </p>
          <div className="buttons">
            {zones.map((zone) => (
              <label key={zone}>
                {zone}{' '}
                <select
                  value={assign[zone]}
                  onChange={(e) => setAssign({ ...assign, [zone]: e.target.value })}
                >
                  <option value="">Unassigned</option>
                  {data.ports.map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          {!data.ports.length ? (
            <p>No serial ports detected.</p>
          ) : assign.energy && assign.energy === assign.industrial ? (
            <p className="warn">Choose distinct ports.</p>
          ) : (
            <code>
              python -m prototype.server physical{' '}
              {zones
                .map((z) =>
                  assign[z] && data.ports.includes(assign[z]) ? ' --' + z + ' ' + assign[z] : '',
                )
                .join('')}
            </code>
          )}
        </section>
      )}
    </>
  );
}
