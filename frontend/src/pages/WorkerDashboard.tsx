import React, { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, Assessment, UploadedDocument, RepaymentData } from '../services/api';
import { useAuth } from '../context/AuthContext';
import { BandBadge, GradeBadge, StatusBadge, DrunixBadge } from '../components/Badges';
import { PillarBar } from '../components/PillarBar';

export const WorkerDashboard: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();

  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [documents, setDocuments] = useState<UploadedDocument[]>([]);
  const [repayments, setRepayments] = useState<RepaymentData | null>(null);
  const [loading, setLoading] = useState(true);

  // Quick Loan Apply Modal state
  const [showApplyModal, setShowApplyModal] = useState(false);
  const [applyAmount, setApplyAmount] = useState('15000');
  const [applyTenure, setApplyTenure] = useState('84');
  const [applyPurpose, setApplyPurpose] = useState('Scooter battery replacement & service');
  const [applying, setApplying] = useState(false);
  const [applySuccess, setApplySuccess] = useState<string | null>(null);

  useEffect(() => {
    loadData();
  }, []);

  const loadData = async () => {
    setLoading(true);
    try {
      const [assRes, docRes, repRes] = await Promise.allSettled([
        api.getLatestAssessment(),
        api.getDocuments(),
        api.getRepayments(),
      ]);

      if (assRes.status === 'fulfilled') setAssessment(assRes.value);
      if (docRes.status === 'fulfilled') setDocuments(docRes.value);
      if (repRes.status === 'fulfilled') setRepayments(repRes.value);
    } catch (e) {
      console.error(e);
    } finally {
      setLoading(false);
    }
  };

  const handleApplyLoan = async (e: React.FormEvent) => {
    e.preventDefault();
    setApplying(true);
    try {
      await api.applyForLoan(
        parseFloat(applyAmount),
        parseInt(applyTenure),
        applyPurpose,
        assessment?.id
      );
      setApplySuccess('Loan application submitted to lender! You will be notified upon credit officer decision.');
      setTimeout(() => {
        setShowApplyModal(false);
        setApplySuccess(null);
        loadData();
      }, 2500);
    } catch (err: any) {
      alert(err.message);
    } finally {
      setApplying(false);
    }
  };

  if (loading) {
    return (
      <div className="max-w-7xl mx-auto px-4 py-16 text-center text-slate-500">
        <div className="inline-block animate-spin rounded-full h-8 w-8 border-4 border-sky-600 border-t-transparent mb-3"></div>
        <p className="text-sm">Loading your financial dashboard...</p>
      </div>
    );
  }

  const verifiedDocsCount = documents.filter((d) => d.status === 'verified').length;
  const hasReconciliationFailure = documents.some((d) => d.status === 'reconciliation_failed');

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      {/* Welcome Banner */}
      <div className="bg-gradient-to-r from-slate-900 via-indigo-950 to-slate-900 rounded-3xl p-6 sm:p-8 text-white shadow-xl relative overflow-hidden">
        <div className="absolute right-0 top-0 translate-x-10 -translate-y-10 w-96 h-96 bg-sky-500/10 rounded-full blur-3xl pointer-events-none"></div>

        <div className="relative z-10 flex flex-col md:flex-row justify-between items-start md:items-center gap-6">
          <div>
            <div className="flex items-center gap-2 mb-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-sky-400 bg-sky-950/80 px-2.5 py-0.5 rounded-full border border-sky-800">
                Verified Gig Earner Profile
              </span>
              {assessment?.drunix_status && (
                <DrunixBadge
                  isSimulation={assessment.drunix_status === 'simulated'}
                  status={assessment.drunix_status}
                  txId={assessment.drunix_tx_id}
                  height={assessment.drunix_block_height}
                />
              )}
            </div>
            <h1 className="text-2xl sm:text-3xl font-extrabold tracking-tight">
              Hello, {user?.name || 'Worker'}
            </h1>
            <p className="text-sm text-slate-300 mt-1 max-w-2xl">
              GigWala establishes your financial credibility from verified platform cashflows and maintains tamper-evident audit records on DRUNIX.
            </p>
          </div>

          <div className="flex flex-wrap gap-3">
            <Link
              to="/worker/documents"
              className="px-4 py-2 bg-slate-800 hover:bg-slate-700 text-white rounded-xl text-xs font-semibold border border-slate-700 shadow-sm transition-all"
            >
              📄 Upload Documents
            </Link>
            <button
              onClick={() => setShowApplyModal(true)}
              className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white rounded-xl text-xs font-semibold shadow-sm transition-all cursor-pointer"
            >
              💳 Apply for Micro-Loan
            </button>
          </div>
        </div>
      </div>

      {/* Primary KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-5">
        {/* Metric 1: GigWala Assessment Index */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs card-hover">
          <div className="flex justify-between items-start mb-2">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Assessment Index</span>
            <span className="text-xs bg-slate-100 text-slate-600 px-2 py-0.5 rounded-full font-mono">0–100</span>
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-3xl font-extrabold text-slate-900 font-mono">
              {assessment?.gai !== null && assessment?.gai !== undefined ? assessment.gai.toFixed(1) : 'Review'}
            </span>
            <span className="text-xs text-slate-400">GAI</span>
          </div>
          <p className="text-xs text-slate-500 mt-2">
            Weighted composite of 4 earnings & commitment pillars
          </p>
        </div>

        {/* Metric 2: Capacity Band */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs card-hover">
          <div className="flex justify-between items-start mb-2">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Affordability Band</span>
            <span className="text-xs text-slate-400">Headroom</span>
          </div>
          <div className="mt-1">
            <BandBadge band={assessment?.capacity_band} perCapita={assessment?.capacity_band_per_capita} />
          </div>
          <p className="text-xs text-slate-500 mt-2">
            {assessment?.conservative_monthly_income
              ? `Conservative base: ₹${assessment.conservative_monthly_income.toLocaleString('en-IN')}/mo`
              : 'Computed from verified earnings'}
          </p>
        </div>

        {/* Metric 3: Evidence Grade */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs card-hover">
          <div className="flex justify-between items-start mb-2">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Evidence Grade</span>
            <span className="text-xs text-slate-400">Quality</span>
          </div>
          <div className="mt-1">
            <GradeBadge grade={assessment?.evidence_grade} />
          </div>
          <p className="text-xs text-slate-500 mt-2">
            Independent platform slips vs bank probable income
          </p>
        </div>

        {/* Metric 4: Repayment Tracker */}
        <div className="bg-white p-5 rounded-2xl border border-slate-200 shadow-xs card-hover">
          <div className="flex justify-between items-start mb-2">
            <span className="text-xs font-bold text-slate-500 uppercase tracking-wider">Active Loan</span>
            {repayments?.has_active_loan && (
              <span className="text-xs bg-emerald-50 text-emerald-700 px-2 py-0.5 rounded-full font-medium">Active</span>
            )}
          </div>
          {repayments?.has_active_loan ? (
            <div>
              <div className="flex items-baseline gap-2">
                <span className="text-2xl font-extrabold text-slate-900 font-mono">
                  ₹{repayments.loan?.outstanding_balance?.toLocaleString('en-IN')}
                </span>
                <span className="text-xs text-slate-400">due</span>
              </div>
              <p className="text-xs text-slate-500 mt-1">
                Next due: <strong className="text-slate-800">{repayments.loan?.next_due_date || 'N/A'}</strong>
              </p>
            </div>
          ) : (
            <div>
              <span className="text-base font-semibold text-slate-400">No active loans</span>
              <p className="text-xs text-slate-500 mt-2">Eligible to apply for up to ₹50,000</p>
            </div>
          )}
        </div>
      </div>

      {/* Warnings & Alerts */}
      {hasReconciliationFailure && (
        <div className="bg-rose-50 border border-rose-200 p-4 rounded-2xl flex items-start gap-3">
          <span className="text-lg">⚠️</span>
          <div>
            <h3 className="text-sm font-bold text-rose-900">Statement Balance Mismatch Detected</h3>
            <p className="text-xs text-rose-700 mt-0.5">
              One of your uploaded bank statements failed mathematical reconciliation (opening + credits - debits ≠ closing balance). Unreconciled files cannot be used for credit scoring. Please check My Documents.
            </p>
          </div>
        </div>
      )}

      {/* Assessment 4 Pillars Breakdown */}
      <div className="bg-white p-6 sm:p-8 rounded-2xl border border-slate-200 shadow-xs space-y-6">
        <div className="flex flex-col sm:flex-row justify-between sm:items-center gap-4 border-b border-slate-100 pb-4">
          <div>
            <h2 className="text-lg font-bold text-slate-900">Credit Assessment Pillars</h2>
            <p className="text-xs text-slate-500">
              Evaluated across 63 Layer B features using the deterministic GigWala Assessment Engine
            </p>
          </div>
          {assessment && (
            <div className="flex items-center gap-2">
              <Link
                to={`/worker/assessment`}
                className="text-xs font-semibold text-sky-600 hover:text-sky-700 bg-sky-50 px-3 py-1.5 rounded-lg border border-sky-100"
              >
                Inspect Full Assessment & Digest →
              </Link>
            </div>
          )}
        </div>

        {assessment ? (
          <PillarBar
            earnings={assessment.earnings_pillar}
            regularity={assessment.regularity_pillar}
            stability={assessment.stability_pillar}
            commitment={assessment.commitment_pillar}
          />
        ) : (
          <div className="text-center py-8 bg-slate-50 rounded-xl border border-dashed border-slate-200">
            <p className="text-sm font-medium text-slate-600">No assessment generated yet</p>
            <p className="text-xs text-slate-400 mt-1">Upload statements to generate your GigWala score</p>
          </div>
        )}
      </div>

      {/* Documents Status & Reconciliation Progress */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        <div className="lg:col-span-8 bg-white p-6 rounded-2xl border border-slate-200 shadow-xs">
          <div className="flex justify-between items-center mb-4">
            <div>
              <h3 className="text-base font-bold text-slate-900">Uploaded Financial Records</h3>
              <p className="text-xs text-slate-500">
                {verifiedDocsCount} of {documents.length} files verified & reconciled
              </p>
            </div>
            <Link
              to="/worker/documents"
              className="text-xs font-semibold text-sky-600 hover:underline"
            >
              Manage Documents →
            </Link>
          </div>

          <div className="divide-y divide-slate-100">
            {documents.length === 0 ? (
              <div className="text-center py-6 text-xs text-slate-400">No documents uploaded yet</div>
            ) : (
              documents.map((doc) => (
                <div key={doc.id} className="py-3 flex items-center justify-between text-xs">
                  <div className="flex items-center gap-3">
                    <span className="text-base">
                      {doc.document_type === 'platform_payout' ? '📱' : '🏦'}
                    </span>
                    <div>
                      <div className="font-semibold text-slate-900">{doc.filename}</div>
                      <div className="text-slate-400">
                        {doc.document_type.replace('_', ' ').toUpperCase()} · {doc.platform_name || 'Bank'} · {(doc.file_size / 1024).toFixed(0)} KB
                      </div>
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    {doc.reconciliation_gap > 0 && (
                      <span className="text-[11px] text-rose-600 font-mono">
                        Gap: ₹{doc.reconciliation_gap.toFixed(2)}
                      </span>
                    )}
                    <StatusBadge status={doc.status} />
                  </div>
                </div>
              ))
            )}
          </div>
        </div>

        {/* Repayment Summary Widget */}
        <div className="lg:col-span-4 bg-white p-6 rounded-2xl border border-slate-200 shadow-xs flex flex-col justify-between">
          <div>
            <h3 className="text-base font-bold text-slate-900 mb-1">Repayment Management</h3>
            <p className="text-xs text-slate-500 mb-4">
              Lender-confirmed schedule & external payment status
            </p>

            {repayments?.has_active_loan ? (
              <div className="space-y-3">
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-100">
                  <div className="text-[11px] text-slate-400 uppercase font-bold">Principal Disbursed</div>
                  <div className="text-lg font-bold text-slate-900 font-mono">
                    ₹{repayments.loan?.principal_amount?.toLocaleString('en-IN')}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-0.5">
                    Ref: {repayments.loan?.external_disbursement_ref}
                  </div>
                </div>

                <div className="flex justify-between items-center text-xs py-1 border-b border-slate-100">
                  <span className="text-slate-500">Weekly Instalment:</span>
                  <span className="font-bold text-slate-900 font-mono">
                    ₹{repayments.loan?.instalment_amount?.toLocaleString('en-IN')}
                  </span>
                </div>

                <div className="flex justify-between items-center text-xs py-1 border-b border-slate-100">
                  <span className="text-slate-500">Repayment Frequency:</span>
                  <span className="font-semibold text-slate-900 capitalize">
                    {repayments.loan?.repayment_frequency}
                  </span>
                </div>

                <div className="flex justify-between items-center text-xs py-1">
                  <span className="text-slate-500">Next Due Date:</span>
                  <span className="font-bold text-sky-600 font-mono">
                    {repayments.loan?.next_due_date || 'N/A'}
                  </span>
                </div>
              </div>
            ) : (
              <div className="py-6 text-center text-xs text-slate-400">
                No active loans or repayment obligations.
              </div>
            )}
          </div>

          <div className="mt-4 pt-3 border-t border-slate-100">
            <Link
              to="/worker/repayments"
              className="block w-full text-center bg-slate-900 hover:bg-slate-800 text-white font-semibold text-xs py-2 rounded-xl transition-all"
            >
              Open Repayment Dashboard →
            </Link>
          </div>
        </div>
      </div>

      {/* Apply Loan Modal */}
      {showApplyModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full p-6 shadow-2xl border border-slate-200">
            <div className="flex justify-between items-center mb-4">
              <h3 className="text-base font-bold text-slate-900">Apply for Micro-Loan</h3>
              <button
                onClick={() => setShowApplyModal(false)}
                className="text-slate-400 hover:text-slate-600 text-lg cursor-pointer"
              >
                ✕
              </button>
            </div>

            {applySuccess ? (
              <div className="p-4 bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs rounded-xl text-center">
                {applySuccess}
              </div>
            ) : (
              <form onSubmit={handleApplyLoan} className="space-y-4">
                <p className="text-xs text-slate-500 leading-relaxed">
                  Your application will be submitted to participating lenders (Citi / NBFC partner) along with your verified GigWala Assessment Index and DRUNIX evidence digest.
                </p>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Loan Amount (₹)</label>
                  <input
                    type="number"
                    step="1000"
                    min="2000"
                    max="100000"
                    required
                    value={applyAmount}
                    onChange={(e) => setApplyAmount(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:ring-2 focus:ring-sky-500"
                  />
                  <span className="text-[10px] text-slate-400">Range: ₹2,000 to ₹1,00,000</span>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Tenure (Days)</label>
                  <select
                    value={applyTenure}
                    onChange={(e) => setApplyTenure(e.target.value)}
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:ring-2 focus:ring-sky-500 bg-white"
                  >
                    <option value="28">28 Days (4 Weeks)</option>
                    <option value="56">56 Days (8 Weeks)</option>
                    <option value="84">84 Days (12 Weeks)</option>
                    <option value="112">112 Days (16 Weeks)</option>
                  </select>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">Purpose of Loan</label>
                  <input
                    type="text"
                    required
                    value={applyPurpose}
                    onChange={(e) => setApplyPurpose(e.target.value)}
                    placeholder="e.g. Vehicle maintenance, festival cashflow"
                    className="w-full px-3 py-2 text-sm border border-slate-300 rounded-xl focus:ring-2 focus:ring-sky-500"
                  />
                </div>

                <div className="pt-2 flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowApplyModal(false)}
                    className="px-4 py-2 border border-slate-200 text-slate-700 text-xs font-semibold rounded-xl hover:bg-slate-50 cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={applying}
                    className="px-4 py-2 bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold rounded-xl shadow-xs cursor-pointer"
                  >
                    {applying ? 'Submitting...' : 'Submit to Lender'}
                  </button>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
};

export default WorkerDashboard;
