import { useState, useEffect, useRef } from 'react';
import {
  Activity,
  ArrowUpRight,
  Boxes,
  ClipboardCheck,
  Cpu,
  FileChartColumn,
  FlaskConical,
  KeyRound,
  LogOut,
  Radio,
  ShieldCheck,
  Workflow,
} from 'lucide-react';
import { type Snapshot, zones } from '../../services/prototype';
import { Twin } from './prototype/Twin';
import { Equipment } from './prototype/Equipment';
import { Decisions, Fleet, Lab } from './prototype/Operations';
import { Models, Privacy, Reports } from './prototype/Evidence';
import './prototype/workspace.css';

const tabs = [
  ['Digital twin', Boxes],
  ['Decisions', ClipboardCheck],
  ['Scenario lab', FlaskConical],
  ['Models & FL', Workflow],
  ['Devices', Cpu],
  ['Privacy', ShieldCheck],
  ['Reports', FileChartColumn],
] as const;

async function request(token: string, path: string, body?: object) {
  const response = await fetch('/prototype/' + path, {
    headers: { Authorization: 'Bearer ' + token, 'Content-Type': 'application/json' },
    method: body ? 'POST' : 'GET',
    body: body ? JSON.stringify(body) : undefined,
    signal: AbortSignal.timeout(path === 'experiment' ? 30000 : 3000),
    cache: 'no-store',
    redirect: 'error',
  });
  if (!response.ok) throw Error(String(response.status));
  return response.json();
}

export function LivePrototype() {
  const [session, setSession] = useState('');
  const [data, setData] = useState<Snapshot>();
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [tab, setTab] = useState('Digital twin');
  const [focus, setFocus] = useState('rpm');
  const current = useRef('');

  function disconnect() {
    current.current = '';
    setSession('');
    setData(undefined);
    setError('');
    setNotice('');
    setTab('Digital twin');
  }
  useEffect(() => {
    if (!session) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next: Snapshot = await request(session, 'status');
        if (active) {
          setData(next);
          setError('');
        }
      } catch (e) {
        if (active) {
          if (e instanceof Error && ['401', '403'].includes(e.message)) {
            current.current = '';
            setSession('');
            setData(undefined);
            setError('Access denied. Check the service key and try again.');
            return;
          }
          setError('Connection lost. Last readings are stale and controls are locked. Retrying…');
        }
      }
      if (active) timer = setTimeout(poll, 800);
    };
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [session]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(''), notice.startsWith('Queued') ? 1200 : 5000);
    return () => clearTimeout(timer);
  }, [notice]);
  async function send(path: string, body: object) {
    if (error || !session) return false;
    try {
      const result = await request(session, path, body);
      if (session !== current.current) return false;
      setNotice(
        path === 'experiment'
          ? 'Experiment saved locally.'
          : path === 'scenario'
            ? 'Virtual input updated.'
            : result.pending
              ? 'Queued. Check the board response and next sample.'
              : 'Review saved.',
      );
      return true;
    } catch (e) {
      if (session === current.current)
        setNotice(
          e instanceof Error && e.message === '409'
            ? 'Request expired or busy. Review current state before retrying.'
            : 'No confirmation. Verify access and device state locally.',
        );
      return false;
    }
  }

  const open = data ? zones.filter((z) => data.devices[z]?.decision?.status === 'open').length : 0;
  const shared = { offline: !!error, send };
  return (
    <div className="ps06">
      <div className="edge-body">
        <div className="row heading">
          <div>
            <small>
              <Radio size={14} /> Live prototype &nbsp; / &nbsp; PS-06
            </small>
            <h1>Edge operations</h1>
          </div>
          {session && (
            <div className="buttons">
              {data && (
                <span className="pill">
                  {data.mode} · {data.local ? 'operator' : 'viewer'}
                </span>
              )}
              <button
                onClick={disconnect}
                aria-label="Disconnect view"
                title="Disconnect view only. This does not switch off loads."
              >
                <LogOut size={15} /> Disconnect view
              </button>
            </div>
          )}
        </div>
        {error && (
          <div role="alert" className="alert">
            {error}
          </div>
        )}
        {!session ? (
          <div className="entry box">
            <div>
              <small>
                <KeyRound size={15} /> Protected workspace
              </small>
              <h2>Connect your edge service</h2>
              <p>
                Inspect the motor drive and DC loads. Use the viewer key for summaries or the local
                operator key for telemetry and manual control.
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const key = String(new FormData(e.currentTarget).get('key')).trim();
                  if (!key) return;
                  current.current = key;
                  setSession(key);
                  setError('');
                  setNotice('');
                }}
              >
                <label>
                  Service key
                  <input
                    type="password"
                    name="key"
                    required
                    placeholder="Enter service key"
                    autoComplete="off"
                  />
                </label>
                <button className="primary">
                  Connect <ArrowUpRight size={16} />
                </button>
              </form>
              <details>
                <summary>Where is my key?</summary>
                <p>
                  Run the prototype service and open its printed URL. Check the credential file named in
                  the terminal, for example .prototype/virtual-operator.key. Simulation accounts cannot
                  control hardware.
                </p>
              </details>
            </div>
            <div className="preview">
              <Equipment zone="industrial" mask={null} focus={focus} select={setFocus} />
              <p>
                {focus === 'rpm'
                  ? 'TCRT5000 · Optical speed sensing'
                  : focus === 'rms_g'
                    ? 'MPU6050 · Vibration monitoring'
                    : 'DS18B20 · Temperature monitoring'}
              </p>
            </div>
          </div>
        ) : !data ? (
          <p role="status">Connecting to edge service…</p>
        ) : (
          <>
            <nav aria-label="Edge operations">
              {tabs.map(([name, Icon]) => (
                <button
                  key={name}
                  onClick={() => {
                    setNotice('');
                    setTab(name);
                  }}
                  aria-current={name === tab ? 'page' : undefined}
                >
                  <Icon size={16} />
                  {name}
                  {name === 'Decisions' && open > 0 && <b>{open}</b>}
                </button>
              ))}
            </nav>
            {notice && (
              <div className="toast" role="status">
                {notice}
              </div>
            )}
            {tab === 'Digital twin' && (
              <>
                <div className="row">
                  <h2>
                    <Activity size={18} /> Two-zone digital twin
                  </h2>
                  {open ? (
                    <button className="warn" onClick={() => setTab('Decisions')}>
                      {open} awaiting review →
                    </button>
                  ) : (
                    <span>
                      {data.mode === 'replay'
                        ? 'Recorded summaries'
                        : data.local
                          ? 'Outputs require local approval'
                          : 'Derived summaries only'}
                    </span>
                  )}
                </div>
                <Twin data={data} {...shared} />
                <p>
                  Output indicators reflect board telemetry. Confirm actual rotation, contact state and
                  load current locally. Disconnecting the view leaves the service running.
                </p>
              </>
            )}
            {tab === 'Decisions' && <Decisions data={data} {...shared} />}
            {tab === 'Scenario lab' && <Lab data={data} {...shared} />}
            {tab === 'Models & FL' && <Models data={data} {...shared} />}
            {tab === 'Devices' && <Fleet data={data} {...shared} />}
            {tab === 'Privacy' && (
              <Privacy props={{ data, ...shared }} verify={() => request(session, 'integrity')} />
            )}
            {tab === 'Reports' && <Reports data={data} {...shared} />}
          </>
        )}
      </div>
    </div>
  );
}
