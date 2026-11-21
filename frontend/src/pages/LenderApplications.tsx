import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api, LoanApplication } from '../services/api';
import Navbar from '../components/Navbar';
import { BandBadge, GradeBadge, StatusBadge } from '../components/Badges';

interface DecisionForm {
  decision: 'approved' | 'rejected';
  principal_inr: number;
  apr_bps: number;
  tenure_days: number;
  frequency: 'weekly' | 'monthly';
  num_instalments: number;
  instalment_amount: number;
  disbursement_ref: string;
  lender_notes: string;
  decision_reason: string;
}

const LenderApplications: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [apps, setApps] = useState<LoanApplication[]>([]);
  const [selected, setSelected] = useState<LoanApplication | null>(null);
  const [loading, setLoading] = useState(true);
  const [deciding, setDeciding] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const [form, setForm] = useState<DecisionForm>({
    decision: 'approved',
    principal_inr: 50000,
    apr_bps: 2400,
    tenure_days: 180,
    frequency: 'monthly',
    num_instalments: 6,
    instalment_amount: 9000,
    disbursement_ref: '',
    lender_notes: '',
    decision_reason: '',
  });

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    fetchApps();
  }, [user]);

  const fetchApps = () => {
    api.getApplications().then(d => setApps(d.applications || [])).catch(e => setError(e.message)).finally(() => setLoading(false));
  };

  const openApp = (app: LoanApplication) => {
    setSelected(app);
    setForm(f => ({ ...f, principal_inr: app.requested_amount, tenure_days: app.requested_tenure_days }));
    setError(''); setSuccess('');
  };

  const handleDecide = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setDeciding(true); setError(''); setSuccess('');
    try {
      await api.lenderDecideApplication(selected.id, {
        decision: form.decision,
        principal_inr: form.principal_inr,
        apr_bps: form.apr_bps,
        tenure_days: form.tenure_days,
        frequency: form.frequency,
        num_instalments: form.num_instalments,
        instalment_amount: form.instalment_amount,
        disbursement_ref: form.disbursement_ref,
        lender_notes: form.lender_notes,
        decision_reason: form.decision_reason,
      });
      setSuccess(`Application ${form.decision === 'approved' ? 'approved' : 'rejected'} successfully.`);
      setSelected(null);
      fetchApps();
    } catch (e: any) { setError(e.message); }
    finally { setDeciding(false); }
  };

  const statusColor: Record<string, string> = {
    submitted: 'bg-sky-500/20 text-sky-400 border-sky-500/30',
    under_review: 'bg-amber-500/20 text-amber-400 border-amber-500/30',
    approved: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/30',
    rejected: 'bg-red-500/20 text-red-400 border-red-500/30',
    active: 'bg-purple-500/20 text-purple-400 border-purple-500/30',
    disbursement_pending: 'bg-orange-500/20 text-orange-400 border-orange-500/30',
  };

  if (loading) return <div className="min-h-screen bg-slate-900"><Navbar /><div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div></div>;

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="mb-6 flex items-center justify-between flex-wrap gap-3">
          <div>
            <Link to="/lender/dashboard" className="text-sky-400 text-sm hover:underline">← Dashboard</Link>
            <h1 className="text-2xl font-bold text-white mt-2">Loan Applications</h1>
            <p className="text-slate-400 text-sm">Review worker evidence and make lending decisions.</p>
          </div>
        </div>

        {success && <div className="bg-emerald-900/30 border border-emerald-500/40 rounded-xl p-3 mb-4 text-emerald-300 text-sm">{success}</div>}
        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-4 text-red-300 text-sm">{error}</div>}

        <div className="grid grid-cols-1 lg:grid-cols-5 gap-6">
          {/* Application List */}
          <div className="lg:col-span-2 bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-700">
              <p className="font-semibold text-white text-sm">{apps.length} Applications</p>
            </div>
            <div className="divide-y divide-slate-700/50 max-h-[70vh] overflow-y-auto">
              {apps.length === 0 && <p className="p-8 text-center text-slate-400 text-sm">No applications yet.</p>}
              {apps.map(app => (
                <div key={app.id} onClick={() => openApp(app)}
                  className={`p-4 cursor-pointer hover:bg-slate-700/60 transition ${selected?.id === app.id ? 'bg-slate-700/80 border-l-2 border-sky-500' : ''}`}>
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="font-medium text-white text-sm">{app.full_name || 'Worker'}</p>
                      <p className="text-slate-400 text-xs">{app.primary_platform || '—'} · ₹{(app.requested_amount || 0).toLocaleString('en-IN')}</p>
                    </div>
                    <span className={`px-2 py-0.5 rounded-full text-xs border ${statusColor[app.status] || 'bg-slate-700 text-slate-400 border-slate-600'}`}>
                      {app.status?.replace('_', ' ')}
                    </span>
                  </div>
                  <div className="mt-2 flex gap-2 flex-wrap">
                    {app.gai != null && <span className="text-xs text-sky-400 bg-sky-500/10 px-2 py-0.5 rounded-full">GAI {app.gai.toFixed(1)}</span>}
                    {app.capacity_band && <BandBadge band={app.capacity_band} />}
                    {app.evidence_grade && <GradeBadge grade={app.evidence_grade as any} />}
                  </div>
                </div>
              ))}
            </div>
          </div>

          {/* Decision Panel */}
          <div className="lg:col-span-3">
            {!selected ? (
              <div className="bg-slate-800 rounded-2xl border border-slate-700 p-10 text-center h-full flex flex-col items-center justify-center">
                <div className="text-5xl mb-4">📋</div>
                <p className="text-slate-400">Select an application from the list to review and decide.</p>
              </div>
            ) : (
              <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
                <div className="px-6 py-4 border-b border-slate-700">
                  <h2 className="font-semibold text-white">{selected.full_name} — Application Review</h2>
                  <p className="text-slate-400 text-xs mt-1">{selected.purpose || 'Loan application'} · Applied {new Date(selected.created_at).toLocaleDateString('en-IN')}</p>
                </div>

                {/* Evidence Summary */}
                <div className="p-6 border-b border-slate-700">
                  <h3 className="text-sm font-semibold text-slate-300 mb-4 uppercase tracking-wide">Assessment Evidence</h3>
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    <div className="bg-slate-700/50 rounded-xl p-3 text-center">
                      <p className="text-xs text-slate-400 mb-1">GAI Score</p>
                      <p className="text-2xl font-bold text-sky-400">{selected.gai != null ? selected.gai.toFixed(1) : '—'}</p>
                      <p className="text-xs text-slate-500">/ 100</p>
                    </div>
                    <div className="bg-slate-700/50 rounded-xl p-3 text-center">
                      <p className="text-xs text-slate-400 mb-1">Capacity Band</p>
                      {selected.capacity_band ? <BandBadge band={selected.capacity_band} /> : <span className="text-slate-400 text-xs">—</span>}
                    </div>
                    <div className="bg-slate-700/50 rounded-xl p-3 text-center">
                      <p className="text-xs text-slate-400 mb-1">Evidence Grade</p>
                      {selected.evidence_grade ? <GradeBadge grade={selected.evidence_grade as any} /> : <span className="text-slate-400 text-xs">—</span>}
                    </div>
                    <div className="bg-slate-700/50 rounded-xl p-3 text-center">
                      <p className="text-xs text-slate-400 mb-1">Requested</p>
                      <p className="text-sm font-bold text-white">₹{(selected.requested_amount || 0).toLocaleString('en-IN')}</p>
                    </div>
                  </div>
                  <p className="mt-4 text-xs text-slate-500">
                    ℹ️ GigWala provides structured evidence. <strong className="text-slate-400">The lending decision is entirely yours.</strong> Do not rely solely on the GAI score.
                  </p>
                </div>

                {/* Decision Form */}
                {['submitted', 'under_review', 'additional_info_required'].includes(selected.status) ? (
                  <form onSubmit={handleDecide} className="p-6 space-y-4">
                    <h3 className="text-sm font-semibold text-slate-300 uppercase tracking-wide">Your Decision</h3>

                    <div className="flex gap-3">
                      {(['approved', 'rejected'] as const).map(d => (
                        <button type="button" key={d} onClick={() => setForm(f => ({ ...f, decision: d }))}
                          className={`flex-1 py-2.5 rounded-xl text-sm font-semibold border transition ${form.decision === d
                            ? d === 'approved' ? 'bg-emerald-600 border-emerald-500 text-white' : 'bg-red-600 border-red-500 text-white'
                            : 'bg-slate-700 border-slate-600 text-slate-300 hover:border-slate-500'}`}>
                          {d === 'approved' ? '✓ Approve' : '✕ Reject'}
                        </button>
                      ))}
                    </div>

                    {form.decision === 'approved' && (
                      <>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">Principal (₹)</label>
                            <input type="number" value={form.principal_inr} onChange={e => setForm(f => ({ ...f, principal_inr: +e.target.value }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
                          </div>
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">APR (basis points)</label>
                            <input type="number" value={form.apr_bps} onChange={e => setForm(f => ({ ...f, apr_bps: +e.target.value }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
                            <p className="text-xs text-slate-500 mt-0.5">{(form.apr_bps / 100).toFixed(1)}% per annum</p>
                          </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">Tenure (days)</label>
                            <input type="number" value={form.tenure_days} onChange={e => setForm(f => ({ ...f, tenure_days: +e.target.value }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
                          </div>
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">Frequency</label>
                            <select value={form.frequency} onChange={e => setForm(f => ({ ...f, frequency: e.target.value as any }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500">
                              <option value="weekly">Weekly</option>
                              <option value="monthly">Monthly</option>
                            </select>
                          </div>
                        </div>
                        <div className="grid grid-cols-2 gap-3">
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">No. of Instalments</label>
                            <input type="number" value={form.num_instalments} onChange={e => setForm(f => ({ ...f, num_instalments: +e.target.value }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
                          </div>
                          <div>
                            <label className="text-xs text-slate-400 block mb-1">Per-Instalment Amount (₹)</label>
                            <input type="number" value={form.instalment_amount} onChange={e => setForm(f => ({ ...f, instalment_amount: +e.target.value }))}
                              className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" required />
                          </div>
                        </div>
                        <div>
                          <label className="text-xs text-slate-400 block mb-1">Disbursement Reference</label>
                          <input value={form.disbursement_ref} onChange={e => setForm(f => ({ ...f, disbursement_ref: e.target.value }))}
                            className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500" placeholder="NEFT/IMPS/RTGS reference…" />
                        </div>
                      </>
                    )}

                    <div>
                      <label className="text-xs text-slate-400 block mb-1">{form.decision === 'rejected' ? 'Rejection Reason *' : 'Decision Notes'}</label>
                      <textarea value={form.decision === 'rejected' ? form.decision_reason : form.lender_notes}
                        onChange={e => form.decision === 'rejected' ? setForm(f => ({ ...f, decision_reason: e.target.value })) : setForm(f => ({ ...f, lender_notes: e.target.value }))}
                        rows={3} required={form.decision === 'rejected'}
                        className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500 resize-none"
                        placeholder={form.decision === 'rejected' ? 'Explain the reason for rejection…' : 'Internal notes…'} />
                    </div>

                    <button type="submit" disabled={deciding}
                      className={`w-full py-3 rounded-xl font-semibold transition disabled:opacity-50 ${form.decision === 'approved' ? 'bg-emerald-600 hover:bg-emerald-500 text-white' : 'bg-red-600 hover:bg-red-500 text-white'}`}>
                      {deciding ? 'Processing…' : form.decision === 'approved' ? '✓ Confirm Approval' : '✕ Confirm Rejection'}
                    </button>
                    {error && <p className="text-red-400 text-sm">{error}</p>}
                  </form>
                ) : (
                  <div className="p-6">
                    <div className={`rounded-xl p-4 ${selected.status === 'approved' || selected.status === 'active' ? 'bg-emerald-900/20 border border-emerald-500/30' : 'bg-red-900/20 border border-red-500/30'}`}>
                      <p className="font-semibold text-white capitalize">Decision: {selected.status.replace('_', ' ')}</p>
                      {selected.lender_notes && <p className="text-slate-300 text-sm mt-1">{selected.lender_notes}</p>}
                      {selected.decision_reason && <p className="text-slate-400 text-sm mt-1">{selected.decision_reason}</p>}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

export default LenderApplications;
