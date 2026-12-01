import React from 'react';

export const BandBadge: React.FC<{ band?: string; perCapita?: string }> = ({ band, perCapita }) => {
  if (!band) return <span className="text-slate-400 font-mono text-xs">Unscored</span>;

  const bandConfigs: Record<string, { label: string; desc: string; bg: string; text: string; border: string }> = {
    C1_STRONG: { label: 'C1 · Strong', desc: 'Sustainable headroom', bg: 'bg-emerald-50', text: 'text-emerald-700', border: 'border-emerald-200' },
    C2_ADEQUATE: { label: 'C2 · Adequate', desc: 'Sufficient buffer', bg: 'bg-teal-50', text: 'text-teal-700', border: 'border-teal-200' },
    C3_TIGHT: { label: 'C3 · Tight', desc: 'High obligation', bg: 'bg-amber-50', text: 'text-amber-700', border: 'border-amber-200' },
    C4_STRETCHED: { label: 'C4 · Stretched', desc: 'Limited buffer', bg: 'bg-orange-50', text: 'text-orange-700', border: 'border-orange-200' },
    C5_NOT_SERVICEABLE: { label: 'C5 · Not Serviceable', desc: 'Negative headroom', bg: 'bg-rose-50', text: 'text-rose-700', border: 'border-rose-200' },
  };

  const config = bandConfigs[band] || { label: band, desc: '', bg: 'bg-slate-100', text: 'text-slate-700', border: 'border-slate-200' };

  return (
    <div className="inline-flex flex-col">
      <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-semibold border ${config.bg} ${config.text} ${config.border}`}>
        <span className="w-1.5 h-1.5 rounded-full bg-current"></span>
        {config.label}
      </span>
      {perCapita && perCapita !== band && (
        <span className="text-[10px] text-slate-500 mt-0.5 ml-1">
          (HCES Per-Capita: {perCapita.replace('_', ' ')})
        </span>
      )}
    </div>
  );
};

export const GradeBadge: React.FC<{ grade?: string }> = ({ grade }) => {
  if (!grade) return <span className="text-slate-400 font-mono text-xs">N/A</span>;

  const gradeConfigs: Record<string, { label: string; bg: string; text: string; border: string }> = {
    E1: { label: 'E1 · Strong Evidence', bg: 'bg-indigo-50', text: 'text-indigo-700', border: 'border-indigo-200' },
    E2: { label: 'E2 · Adequate Proof', bg: 'bg-blue-50', text: 'text-blue-700', border: 'border-blue-200' },
    E3: { label: 'E3 · Weak Proof', bg: 'bg-yellow-50', text: 'text-yellow-700', border: 'border-yellow-200' },
    E4: { label: 'E4 · Insufficient Evidence', bg: 'bg-rose-50', text: 'text-rose-700', border: 'border-rose-200' },
  };

  const config = gradeConfigs[grade] || { label: grade, bg: 'bg-slate-100', text: 'text-slate-700', border: 'border-slate-200' };

  return (
    <span className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-semibold border ${config.bg} ${config.text} ${config.border}`}>
      {config.label}
    </span>
  );
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const map: Record<string, { label: string; bg: string; text: string }> = {
    verified: { label: 'Verified', bg: 'bg-emerald-100', text: 'text-emerald-800' },
    reconciled: { label: 'Reconciled', bg: 'bg-emerald-100', text: 'text-emerald-800' },
    partially_verified: { label: 'Partially Verified', bg: 'bg-amber-100', text: 'text-amber-800' },
    unverified: { label: 'Unverified', bg: 'bg-slate-100', text: 'text-slate-800' },
    unmatched: { label: 'Unmatched', bg: 'bg-amber-100', text: 'text-amber-900' },
    duplicate: { label: 'Duplicate', bg: 'bg-orange-100', text: 'text-orange-900' },
    conflicting: { label: 'Conflicting', bg: 'bg-rose-100', text: 'text-rose-900' },
    reconciliation_failed: { label: 'Reconciliation Failed', bg: 'bg-rose-100', text: 'text-rose-800' },
    manual_review_required: { label: 'Manual Review Required', bg: 'bg-orange-100', text: 'text-orange-800' },
    submitted: { label: 'Submitted', bg: 'bg-blue-100', text: 'text-blue-800' },
    under_review: { label: 'Under Review', bg: 'bg-indigo-100', text: 'text-indigo-800' },
    approved: { label: 'Approved', bg: 'bg-emerald-100', text: 'text-emerald-800' },
    rejected: { label: 'Rejected', bg: 'bg-rose-100', text: 'text-rose-800' },
    active: { label: 'Active', bg: 'bg-teal-100', text: 'text-teal-800' },
    paid: { label: 'Paid (Lender Confirmed)', bg: 'bg-emerald-100', text: 'text-emerald-800' },
    overdue: { label: 'Overdue', bg: 'bg-rose-100', text: 'text-rose-800' },
    pending: { label: 'Pending', bg: 'bg-slate-100', text: 'text-slate-700' },
    committed: { label: 'Committed on Network', bg: 'bg-emerald-100', text: 'text-emerald-800' },
    simulated: { label: 'Simulated', bg: 'bg-sky-100', text: 'text-sky-800' },
    failed: { label: 'Failed', bg: 'bg-rose-100', text: 'text-rose-800' },
  };

  const c = map[(status || '').toLowerCase()] || { label: (status || 'unknown').replace(/_/g, ' '), bg: 'bg-slate-100', text: 'text-slate-700' };

  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${c.bg} ${c.text}`}>
      {c.label}
    </span>
  );
};

export const DrunixBadge: React.FC<{ isSimulation?: boolean; status?: string; txId?: string; height?: number }> = ({
  isSimulation = true,
  status,
  txId,
  height,
}) => {
  const effectiveStatus = status || (isSimulation ? 'simulated' : 'committed');
  const dotColor =
    effectiveStatus === 'committed'
      ? 'bg-emerald-400'
      : effectiveStatus === 'failed'
      ? 'bg-rose-400'
      : effectiveStatus === 'pending'
      ? 'bg-amber-400'
      : 'bg-sky-400';
  const label =
    effectiveStatus === 'committed'
      ? 'Network Committed'
      : effectiveStatus === 'failed'
      ? 'Anchor Failed'
      : effectiveStatus === 'pending'
      ? 'Pending Commit'
      : 'Local Simulation';

  return (
    <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs font-mono bg-slate-900 text-slate-100 shadow-sm border border-slate-700">
      <span className={`w-2 h-2 rounded-full ${dotColor}`}></span>
      <span className="font-semibold text-sky-400">DRUNIX</span>
      <span className="text-slate-400">|</span>
      <span>{label}</span>
      {height !== undefined && height !== null && <span className="text-slate-400 text-[10px]">#B{height}</span>}
      {txId && (
        <span className="text-[10px] text-slate-400 bg-slate-800 px-1.5 py-0.5 rounded font-mono truncate max-w-[90px]" title={txId}>
          {txId.slice(0, 10)}…
        </span>
      )}
    </div>
  );
};
