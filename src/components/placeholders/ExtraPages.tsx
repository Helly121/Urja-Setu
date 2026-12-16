import React, { useMemo } from 'react';
import streamData from '../../data/streamReplay.json';

interface Rec {
  id: string | number;
  region: string;
  label: number;
  score: number;
}

const raw: any = streamData;
const RECORDS: Rec[] = (Array.isArray(raw)
  ? raw
  : raw.records ?? raw.samples ?? raw.stream ?? raw.data ?? []) as Rec[];

const wrap = 'h-full overflow-y-auto p-8 text-slate-100';
const card = 'rounded-xl border border-slate-700/60 bg-[#0B1220] p-5';
const mono = 'font-mono';

const Header: React.FC<{ title: string; sub: string }> = ({ title, sub }) => (
  <div className="mb-6">
    <h1 className="text-3xl font-bold">{title}</h1>
    <p className="text-slate-400 mt-1">{sub}</p>
  </div>
);

import { AnomalyResolutionCenter } from '../resolution/AnomalyResolutionCenter';

/* ---------------- Investigations ---------------- */
export const InvestigationsPage: React.FC = () => {
  return <AnomalyResolutionCenter />;
};


/* ---------------- Data Sources ---------------- */
const PROFILES: Record<string, string> = {
  NR: 'Residential-heavy, evening peaks',
  WR: 'Industrial-heavy, steady high baseload',
  SR: 'Agricultural and tech hybrid, pump and solar pattern',
  ER: 'Commercial and mining mix, higher losses',
  NER: 'Rural and mountainous, seasonal profile',
};

export const DataSourcesPage: React.FC = () => {
  const rows = useMemo(() => {
    const m: Record<string, { n: number; a: number }> = {};
    RECORDS.forEach((r) => {
      m[r.region] = m[r.region] ?? { n: 0, a: 0 };
      m[r.region].n += 1;
      m[r.region].a += r.label === 1 ? 1 : 0;
    });
    return Object.entries(m);
  }, []);

  return (
    <div className={wrap}>
      <Header
        title="Data Sources"
        sub="Regional DISCOM smart-meter, Industrial IIoT & Civic telemetry connectors."
      />
      <div className="mb-6 grid grid-cols-2 gap-4 md:grid-cols-4">
        {[
          ['Pipeline', 'DP-FedAvg Edge'],
          ['Test samples', String(RECORDS.length)],
          ['Non-IID split', 'Dirichlet α = 0.5'],
          ['Seed', '42'],
        ].map(([k, v]) => (
          <div key={k} className={card}>
            <div className="text-xs uppercase text-slate-400">{k}</div>
            <div className={`mt-1 text-xl ${mono}`}>{v}</div>
          </div>
        ))}
      </div>
      <div className={card}>
        <h2 className="mb-3 text-lg font-semibold">Regional clients (held-out test stream)</h2>
        <table className="w-full text-left text-sm">
          <thead className="text-xs uppercase text-slate-400">
            <tr>
              <th className="p-2">Region</th>
              <th className="p-2">Profile</th>
              <th className="p-2">Test samples</th>
              <th className="p-2">Anomalies</th>
              <th className="p-2">Rate</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([region, v]) => (
              <tr key={region} className="border-t border-slate-800">
                <td className="p-2 font-semibold">{region}</td>
                <td className="p-2 text-slate-300">{PROFILES[region] ?? 'Regional profile'}</td>
                <td className={`p-2 ${mono}`}>{v.n}</td>
                <td className={`p-2 ${mono}`}>{v.a}</td>
                <td className={`p-2 ${mono} text-[#B8FF65]`}>{((v.a / v.n) * 100).toFixed(1)}%</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className={`${card} mt-6 text-sm text-slate-300`}>
        <h2 className="mb-2 text-lg font-semibold text-slate-100">Features per sample</h2>
        24 hourly load values plus daily mean, daily variance, peak-to-average ratio and night/day ratio.
        Label: 0 = normal, 1 = anomaly. The global test set is created before partitioning across clients, so there is no test leakage.
      </div>
    </div>
  );
};

/* ---------------- Settings ---------------- */
const HYPERPARAMS: [string, string][] = [
  ['Aggregation', 'DP-FedAvg (sample-weighted) with FedProx variant'],
  ['Rounds', '20'],
  ['Local epochs per round', '3'],
  ['Clip norm C', '1.0'],
  ['Noise multiplier σ', '0.5'],
  ['FedProx μ', '0.01'],
  ['Dirichlet α', '0.5'],
  ['Seed', '42'],
];

export const SettingsPage: React.FC = () => {
  return (
    <div className={wrap}>
      <Header title="Settings" sub="Federated learning training configuration (read-only)." />
      <div className={card}>
        <h2 className="mb-3 text-lg font-semibold">Federated learning configuration (read-only)</h2>
        <table className="w-full text-sm">
          <tbody>
            {HYPERPARAMS.map(([k, v]) => (
              <tr key={k} className="border-t border-slate-800">
                <td className="p-2 text-slate-400">{k}</td>
                <td className={`p-2 text-right ${mono}`}>{v}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};