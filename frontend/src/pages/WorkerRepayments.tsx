import React, { useEffect, useState } from 'react';
import { useNavigate, Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api, RepaymentData } from '../services/api';
import Navbar from '../components/Navbar';

const statusColor: Record<string, string> = {
  paid: 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30',
  pending: 'bg-sky-500/20 text-sky-400 border border-sky-500/30',
  overdue: 'bg-red-500/20 text-red-400 border border-red-500/30',
  partially_paid: 'bg-amber-500/20 text-amber-400 border border-amber-500/30',
};

const WorkerRepayments: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState<RepaymentData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getRepayments().then(d => setData(d)).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [user]);

  if (loading) return (
    <div className="min-h-screen bg-slate-900">
      <Navbar />
      <div className="flex items-center justify-center h-96">
        <div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" />
      </div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-4xl mx-auto px-4 py-8">
        <div className="mb-6">
          <Link to="/worker/dashboard" className="text-sky-400 text-sm hover:underline">← Back to Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">My Repayments</h1>
          <p className="text-slate-400 text-sm mt-1">Track your loan repayment schedule confirmed by your lender.</p>
        </div>

        {error && <div className="bg-red-900/40 border border-red-500/40 rounded-xl p-4 mb-6 text-red-300">{error}</div>}

        {!data?.has_active_loan ? (
          <div className="bg-slate-800 rounded-2xl p-10 text-center border border-slate-700">
            <div className="text-5xl mb-4">📋</div>
            <h2 className="text-lg font-semibold text-white mb-2">No Active Loan</h2>
            <p className="text-slate-400 text-sm">You don't have an active loan yet. Apply through your dashboard once you have an assessment.</p>
            <Link to="/worker/dashboard" className="mt-4 inline-block px-5 py-2 bg-sky-600 hover:bg-sky-500 rounded-lg text-sm font-medium transition">Go to Dashboard</Link>
          </div>
        ) : (
          <>
            {/* Loan Summary */}
            <div className="bg-slate-800 rounded-2xl p-6 border border-slate-700 mb-6">
              <div className="flex items-start justify-between flex-wrap gap-4">
                <div>
                  <p className="text-slate-400 text-xs uppercase tracking-wide mb-1">Loan Principal</p>
                  <p className="text-3xl font-bold text-white">₹{((data.loan?.principal_paise || 0) / 100).toLocaleString('en-IN')}</p>
                </div>
                <div className="text-right">
                  <p className="text-slate-400 text-xs uppercase tracking-wide mb-1">Status</p>
                  <span className={`px-3 py-1 rounded-full text-xs font-semibold uppercase ${statusColor[data.loan?.status] || 'bg-slate-700 text-slate-300'}`}>{data.loan?.status}</span>
                </div>
              </div>
              <div className="mt-4 grid grid-cols-2 md:grid-cols-4 gap-4">
                <div>
                  <p className="text-slate-400 text-xs mb-1">APR</p>
                  <p className="text-white font-semibold">{data.loan?.apr_bps ? `${(data.loan.apr_bps / 100).toFixed(1)}%` : '—'}</p>
                </div>
                <div>
                  <p className="text-slate-400 text-xs mb-1">Frequency</p>
                  <p className="text-white font-semibold capitalize">{data.schedule?.frequency || '—'}</p>
                </div>
                <div>
                  <p className="text-slate-400 text-xs mb-1">Total Instalments</p>
                  <p className="text-white font-semibold">{data.instalments.length}</p>
                </div>
                <div>
                  <p className="text-slate-400 text-xs mb-1">Paid</p>
                  <p className="text-emerald-400 font-semibold">{data.instalments.filter(i => i.status === 'paid').length}</p>
                </div>
              </div>
              <div className="mt-4 p-3 bg-sky-900/20 border border-sky-500/20 rounded-xl">
                <p className="text-sky-300 text-xs">ℹ️ Paid statuses reflect <strong>lender-confirmed external payments</strong> (not direct bank/UPI API verification). All payments occur outside GigWala.</p>
              </div>
            </div>

            {/* Pending revision proposal */}
            {data.pending_revision && (
              <div className="bg-amber-900/20 border border-amber-500/40 rounded-2xl p-6 mb-6">
                <div className="flex items-center gap-2 mb-3">
                  <span className="text-amber-400 text-lg">⚠️</span>
                  <h3 className="text-amber-300 font-semibold">Schedule Revision Proposed</h3>
                  <span className="ml-auto px-2 py-0.5 rounded-full text-xs bg-amber-500/20 text-amber-400 border border-amber-500/30">
                    {data.pending_revision.status}
                  </span>
                </div>
                <p className="text-slate-300 text-sm mb-2">A revised repayment schedule has been proposed due to: <span className="text-amber-300">{data.pending_revision.reason || 'income shortfall'}</span>.</p>
                <p className="text-slate-400 text-xs">New instalment amount: <span className="text-white font-semibold">₹{(data.pending_revision.proposed_instalment_amount || 0).toLocaleString('en-IN')}</span> · Awaiting lender approval.</p>
              </div>
            )}

            {/* Instalment Table */}
            <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
              <div className="px-6 py-4 border-b border-slate-700">
                <h2 className="font-semibold text-white">Instalment Schedule</h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-slate-400 text-xs uppercase tracking-wide border-b border-slate-700">
                      <th className="px-6 py-3 text-left">#</th>
                      <th className="px-6 py-3 text-left">Due Date</th>
                      <th className="px-6 py-3 text-right">Amount</th>
                      <th className="px-6 py-3 text-left">Status</th>
                      <th className="px-6 py-3 text-left">Paid At</th>
                      <th className="px-6 py-3 text-left">Ref</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.instalments.map((inst, idx) => (
                      <tr key={inst.id} className={`border-b border-slate-700/50 ${idx % 2 === 0 ? '' : 'bg-slate-800/50'} hover:bg-slate-700/40 transition`}>
                        <td className="px-6 py-4 text-slate-300 font-medium">{inst.instalment_number}</td>
                        <td className="px-6 py-4 text-slate-200">{new Date(inst.due_date).toLocaleDateString('en-IN')}</td>
                        <td className="px-6 py-4 text-right text-white font-semibold">₹{inst.amount.toLocaleString('en-IN')}</td>
                        <td className="px-6 py-4">
                          <span className={`px-2 py-1 rounded-full text-xs font-medium ${statusColor[inst.status] || 'bg-slate-700 text-slate-300'}`}>
                            {inst.status.replace('_', ' ')}
                          </span>
                        </td>
                        <td className="px-6 py-4 text-slate-400 text-xs">{inst.paid_at ? new Date(inst.paid_at).toLocaleDateString('en-IN') : '—'}</td>
                        <td className="px-6 py-4 text-slate-400 text-xs font-mono">{inst.external_txn_ref || '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Overdue notice */}
            {data.instalments.some(i => i.status === 'overdue') && (
              <div className="mt-4 bg-red-900/20 border border-red-500/40 rounded-xl p-4">
                <p className="text-red-300 text-sm font-medium">⚠️ You have overdue instalments. Please contact your lender immediately to avoid further action.</p>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
};

export default WorkerRepayments;
