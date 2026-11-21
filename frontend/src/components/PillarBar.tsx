import React from 'react';

interface PillarBarProps {
  earnings: number | null;
  regularity: number | null;
  stability: number | null;
  commitment: number | null;
}

export const PillarBar: React.FC<PillarBarProps> = ({ earnings, regularity, stability, commitment }) => {
  const pillars = [
    { name: 'Earnings Capacity', weight: '30%', score: earnings, desc: 'Loan ask vs verified income' },
    { name: 'Income Regularity', weight: '25%', score: regularity, desc: 'Active days & weekly CV' },
    { name: 'Stability & Concentration', weight: '15%', score: stability, desc: 'Platform tenure & history' },
    { name: 'Commitment Capacity', weight: '30%', score: commitment, desc: 'Headroom after living costs' },
  ];

  const getColor = (s: number | null) => {
    if (s === null) return 'bg-slate-300';
    if (s >= 75) return 'bg-emerald-500';
    if (s >= 55) return 'bg-teal-500';
    if (s >= 40) return 'bg-amber-500';
    return 'bg-rose-500';
  };

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
      {pillars.map((p, idx) => (
        <div key={idx} className="bg-white p-4 rounded-xl border border-slate-200 shadow-sm">
          <div className="flex justify-between items-start mb-2">
            <div>
              <h4 className="text-sm font-semibold text-slate-800">{p.name}</h4>
              <p className="text-xs text-slate-500">{p.desc} (Weight: {p.weight})</p>
            </div>
            <div className="text-right">
              <span className="text-base font-bold text-slate-900 font-mono">
                {p.score !== null ? `${p.score.toFixed(1)}` : 'Unscored'}
              </span>
              <span className="text-xs text-slate-400">/100</span>
            </div>
          </div>
          <div className="w-full bg-slate-100 rounded-full h-2.5 overflow-hidden">
            <div
              className={`h-2.5 rounded-full transition-all duration-500 ${getColor(p.score)}`}
              style={{ width: `${p.score !== null ? Math.min(100, Math.max(0, p.score)) : 0}%` }}
            ></div>
          </div>
        </div>
      ))}
    </div>
  );
};
