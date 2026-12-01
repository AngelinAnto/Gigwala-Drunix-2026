import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api } from '../services/api';
import Navbar from '../components/Navbar';

interface ConfirmModal {
  loanId: string;
  instalmentId: string;
  amount: number;
  instalmentNum: number;
  workerName: string;
}

const LenderRepayments: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [loans, setLoans] = useState<any[]>([]);
  const [selectedLoan, setSelectedLoan] = useState<any | null>(null);
  const [repayData, setRepayData] = useState<any | null>(null);
  const [loading, setLoading] = useState(true);
  const [modal, setModal] = useState<ConfirmModal | null>(null);
  const [txnRef, setTxnRef] = useState('');
  const [confirmNotes, setConfirmNotes] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [revisionDeciding, setRevisionDeciding] = useState(false);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    fetchLoans();
  }, [user]);

  const fetchLoans = async () => {
    try {
      const apps = await api.getApplications();
      const activeApps = (apps.applications || []).filter((a: any) =>
        ['active', 'disbursement_pending', 'approved'].includes(a.status)
      );
      setLoans(activeApps);
      if (activeApps.length > 0 && !selectedLoan) {
        await loadRepayData(activeApps[0]);
      }
    } catch (e: any) { setError(e.message); }
    finally { setLoading(false); }
  };

  const loadRepayData = async (app: any) => {
    setSelectedLoan(app);
    setRepayData(null);
    try {
      const d = await api.getRepayments(app.worker_id);
      setRepayData(d);
    } catch (e: any) { setError(e.message); }
  };

  const openConfirm = (loanId: string, instalmentId: string, amount: number, num: number, workerName: string) => {
    setModal({ loanId, instalmentId, amount, instalmentNum: num, workerName });
    setTxnRef(''); setConfirmNotes(''); setError(''); setSuccess('');
  };

  const handleConfirm = async () => {
    if (!modal) return;
    setConfirming(true); setError('');
    try {
      await api.confirmRepayment(modal.loanId, modal.instalmentId, modal.amount, txnRef, confirmNotes);
      setSuccess(`Instalment #${modal.instalmentNum} confirmed.`);
      setModal(null);
      if (selectedLoan) await loadRepayData(selectedLoan);
    } catch (e: any) { setError(e.message); }
    finally { setConfirming(false); }
  };

  const handleRevision = async (revisionId: string, decision: 'approved' | 'rejected') => {
    setRevisionDeciding(true); setError('');
    try {
      await api.decideScheduleRevision(revisionId, decision, '');
      setSuccess(`Revision ${decision}.`);
      if (selectedLoan) await loadRepayData(selectedLoan);
    } catch (e: any) { setError(e.message); }
    finally { setRevisionDeciding(false); }
  };

  const statusColor: Record<string, string> = {
    paid: 'bg-emerald-500/20 text-emerald-400 border border-emerald-500/30',
    pending: 'bg-sky-500/20 text-sky-400 border border-sky-500/30',
    overdue: 'bg-red-500/20 text-red-400 border border-red-500/30',
    partially_paid: 'bg-amber-500/20 text-amber-400 border border-amber-500/30',
  };

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="mb-6">
          <Link to="/lender/dashboard" className="text-sky-400 text-sm hover:underline">← Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">Repayment Management</h1>
          <p className="text-slate-400 text-sm">Confirm received payments, review overdue cases, and manage schedule revisions.</p>
        </div>

        {success && <div className="bg-emerald-900/30 border border-emerald-500/40 rounded-xl p-3 mb-4 text-emerald-300 text-sm">{success}</div>}
        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-4 text-red-300 text-sm">{error}</div>}

        {loans.length === 0 ? (
          <div className="bg-slate-800 rounded-2xl p-10 text-center border border-slate-700">
            <div className="text-5xl mb-4">📭</div>
            <p className="text-slate-400">No active loans to manage. Approve applications first.</p>
            <Link to="/lender/applications" className="mt-4 inline-block px-4 py-2 bg-sky-600 hover:bg-sky-500 rounded-lg text-sm font-medium transition">Review Applications</Link>
          </div>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
            {/* Loan list */}
            <div className="lg:col-span-1 bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
              <div className="px-4 py-3 border-b border-slate-700">
                <p className="text-sm font-semibold text-white">Active Loans</p>
              </div>
              <div className="divide-y divide-slate-700/50">
                {loans.map(app => (
                  <div key={app.id} onClick={() => loadRepayData(app)}
                    className={`p-4 cursor-pointer hover:bg-slate-700/50 transition ${selectedLoan?.id === app.id ? 'bg-slate-700/80 border-l-2 border-sky-500' : ''}`}>
                    <p className="font-medium text-white text-sm">{app.full_name || 'Worker'}</p>
                    <p className="text-slate-400 text-xs mt-0.5">₹{(app.requested_amount || 0).toLocaleString('en-IN')} · {app.primary_platform || '—'}</p>
                    <span className={`mt-1 inline-block px-2 py-0.5 rounded-full text-xs ${app.status === 'active' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-amber-500/20 text-amber-400'}`}>{app.status}</span>
                  </div>
                ))}
              </div>
            </div>

            {/* Repayment detail */}
            <div className="lg:col-span-3">
              {!repayData ? (
                <div className="bg-slate-800 rounded-2xl border border-slate-700 p-10 text-center">
                  <div className="w-8 h-8 border-4 border-sky-500 border-t-transparent rounded-full animate-spin mx-auto" />
                </div>
              ) : !repayData.has_active_loan ? (
                <div className="bg-slate-800 rounded-2xl border border-slate-700 p-10 text-center">
                  <p className="text-slate-400">No repayment schedule found for this loan.</p>
                </div>
              ) : (
                <>
                  {/* Pending schedule revision */}
                  {repayData.pending_revision && (
                    <div className="bg-amber-900/20 border border-amber-500/40 rounded-2xl p-5 mb-4">
                      <div className="flex items-center gap-2 mb-2">
                        <span className="text-amber-400">⚠️</span>
                        <h3 className="font-semibold text-amber-300">Pending Schedule Revision Request</h3>
                      </div>
                      <p className="text-slate-300 text-sm mb-1">Reason: <span className="text-amber-300">{repayData.pending_revision.reason || 'Income shortfall'}</span></p>
                      <p className="text-slate-400 text-sm mb-4">
                        Proposed instalment: <span className="text-white font-semibold">₹{(repayData.pending_revision.proposed_instalment_amount || 0).toLocaleString('en-IN')}</span>
                      </p>
                      <div className="flex gap-3">
                        <button disabled={revisionDeciding} onClick={() => handleRevision(repayData.pending_revision.id, 'approved')}
                          className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-sm font-medium transition disabled:opacity-50">
                          ✓ Approve Revision
                        </button>
                        <button disabled={revisionDeciding} onClick={() => handleRevision(repayData.pending_revision.id, 'rejected')}
                          className="px-4 py-2 bg-red-600 hover:bg-red-500 text-white rounded-lg text-sm font-medium transition disabled:opacity-50">
                          ✕ Reject Revision
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Instalment table */}
                  <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
                    <div className="px-6 py-4 border-b border-slate-700 flex items-center justify-between">
                      <h2 className="font-semibold text-white">Instalment Schedule — {selectedLoan?.full_name}</h2>
                      <div className="flex gap-3 text-xs text-slate-400">
                        <span>Paid: <span className="text-emerald-400 font-semibold">{repayData.instalments.filter((i: any) => i.status === 'paid').length}</span></span>
                        <span>Overdue: <span className="text-red-400 font-semibold">{repayData.instalments.filter((i: any) => i.status === 'overdue').length}</span></span>
                        <span>Pending: <span className="text-sky-400 font-semibold">{repayData.instalments.filter((i: any) => i.status === 'pending').length}</span></span>
                      </div>
                    </div>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead>
                          <tr className="text-slate-400 text-xs uppercase tracking-wide border-b border-slate-700">
                            <th className="px-5 py-3 text-left">#</th>
                            <th className="px-5 py-3 text-left">Due Date</th>
                            <th className="px-5 py-3 text-right">Amount</th>
                            <th className="px-5 py-3 text-left">Status</th>
                            <th className="px-5 py-3 text-left">Paid At</th>
                            <th className="px-5 py-3 text-left">Ref</th>
                            <th className="px-5 py-3 text-right">Action</th>
                          </tr>
                        </thead>
                        <tbody>
                          {repayData.instalments.map((inst: any, idx: number) => (
                            <tr key={inst.id} className={`border-b border-slate-700/50 hover:bg-slate-700/30 transition ${idx % 2 ? 'bg-slate-800/60' : ''}`}>
                              <td className="px-5 py-3 text-slate-300 font-medium">{inst.instalment_number}</td>
                              <td className="px-5 py-3 text-slate-200 text-xs">{new Date(inst.due_date).toLocaleDateString('en-IN')}</td>
                              <td className="px-5 py-3 text-right text-white font-semibold">₹{inst.amount.toLocaleString('en-IN')}</td>
                              <td className="px-5 py-3">
                                <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${statusColor[inst.status] || 'bg-slate-700 text-slate-300'}`}>
                                  {inst.status.replace('_', ' ')}
                                </span>
                              </td>
                              <td className="px-5 py-3 text-slate-400 text-xs">{inst.paid_at ? new Date(inst.paid_at).toLocaleDateString('en-IN') : '—'}</td>
                              <td className="px-5 py-3 text-slate-400 text-xs font-mono truncate max-w-24">{inst.external_txn_ref || '—'}</td>
                              <td className="px-5 py-3 text-right">
                                {inst.status === 'pending' || inst.status === 'overdue' ? (
                                  <button onClick={() => openConfirm(repayData.loan?.id, inst.id, inst.amount, inst.instalment_number, selectedLoan?.full_name || 'Worker')}
                                    className="px-3 py-1 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-medium transition">
                                    Confirm Paid
                                  </button>
                                ) : (
                                  <span className="text-slate-600 text-xs">—</span>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Confirm payment modal */}
      {modal && (
        <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-50 p-4">
          <div className="bg-slate-800 rounded-2xl border border-slate-700 w-full max-w-md p-6">
            <h3 className="font-bold text-white text-lg mb-1">Confirm External Payment Received</h3>
            <p className="text-slate-400 text-sm mb-2">
              Instalment #{modal.instalmentNum} · <span className="text-white font-semibold">₹{modal.amount.toLocaleString('en-IN')}</span> · {modal.workerName}
            </p>
            <p className="text-amber-300/90 text-xs bg-amber-900/20 border border-amber-500/20 rounded-lg p-2 mb-4">
              ℹ️ Recorded as lender-attested external confirmation (distinct from independent bank/UPI API feeds).
            </p>
            <div className="space-y-3">
              <div>
                <label className="text-xs text-slate-400 block mb-1">Transaction Reference *</label>
                <input value={txnRef} onChange={e => setTxnRef(e.target.value)} required
                  className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500"
                  placeholder="NEFT/IMPS/UPI ref number…" />
              </div>
              <div>
                <label className="text-xs text-slate-400 block mb-1">Notes (optional)</label>
                <input value={confirmNotes} onChange={e => setConfirmNotes(e.target.value)}
                  className="w-full bg-slate-700 border border-slate-600 rounded-lg px-3 py-2 text-white text-sm focus:outline-none focus:border-sky-500"
                  placeholder="Any notes…" />
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
            </div>
            <div className="flex gap-3 mt-5">
              <button onClick={() => setModal(null)} className="flex-1 py-2 bg-slate-700 hover:bg-slate-600 text-slate-300 rounded-xl text-sm transition">Cancel</button>
              <button onClick={handleConfirm} disabled={confirming || !txnRef}
                className="flex-1 py-2 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-sm font-semibold transition disabled:opacity-50">
                {confirming ? 'Confirming…' : '✓ Confirm'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default LenderRepayments;
