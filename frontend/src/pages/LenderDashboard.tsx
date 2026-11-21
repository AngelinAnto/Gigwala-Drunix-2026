import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import Navbar from '../components/Navbar';

interface Stats {
  total_applications?: number;
  active_loans?: number;
  overdue_cases?: number;
  total_workers?: number;
  total_assessments?: number;
}

const LenderDashboard: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [stats, setStats] = useState<Stats>({});
  const [apps, setApps] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    Promise.all([
      api.getAdminStats().catch(() => ({})),
      api.getApplications().catch(() => ({ applications: [] })),
    ]).then(([s, a]) => {
      setStats(s);
      setApps((a.applications || []).slice(0, 5));
    }).finally(() => setLoading(false));
  }, [user]);

  const statusColor: Record<string, string> = {
    submitted: 'bg-sky-500/20 text-sky-400',
    under_review: 'bg-amber-500/20 text-amber-400',
    approved: 'bg-emerald-500/20 text-emerald-400',
    rejected: 'bg-red-500/20 text-red-400',
    active: 'bg-purple-500/20 text-purple-400',
  };

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-6xl mx-auto px-4 py-8">
        <div className="mb-8">
          <h1 className="text-2xl font-bold text-white">Lender Dashboard</h1>
          <p className="text-slate-400 text-sm mt-1">Welcome, {user?.name}. Review applications and manage loan repayments.</p>
        </div>

        {/* KPI Cards */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          {[
            { label: 'Applications', value: stats.total_applications ?? apps.length, icon: '📋', color: 'sky' },
            { label: 'Active Loans', value: stats.active_loans ?? '—', icon: '💰', color: 'emerald' },
            { label: 'Overdue Cases', value: stats.overdue_cases ?? '—', icon: '⚠️', color: 'red' },
            { label: 'Assessments', value: stats.total_assessments ?? '—', icon: '📊', color: 'purple' },
          ].map(k => (
            <div key={k.label} className="bg-slate-800 rounded-2xl p-5 border border-slate-700">
              <div className="text-2xl mb-2">{k.icon}</div>
              <p className="text-3xl font-bold text-white">{k.value}</p>
              <p className="text-slate-400 text-sm mt-1">{k.label}</p>
            </div>
          ))}
        </div>

        {/* Quick Actions */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-8">
          <Link to="/lender/applications" className="bg-slate-800 hover:bg-slate-700 rounded-2xl p-6 border border-slate-700 transition group">
            <div className="text-3xl mb-3">📋</div>
            <h3 className="font-semibold text-white group-hover:text-sky-400 transition">Review Applications</h3>
            <p className="text-slate-400 text-sm mt-1">Approve or reject loan requests. View GAI scores and evidence grades.</p>
          </Link>
          <Link to="/lender/repayments" className="bg-slate-800 hover:bg-slate-700 rounded-2xl p-6 border border-slate-700 transition group">
            <div className="text-3xl mb-3">💳</div>
            <h3 className="font-semibold text-white group-hover:text-sky-400 transition">Manage Repayments</h3>
            <p className="text-slate-400 text-sm mt-1">Confirm payments received, review overdue cases and schedule revisions.</p>
          </Link>
          <div className="bg-slate-800 rounded-2xl p-6 border border-slate-700">
            <div className="text-3xl mb-3">🔒</div>
            <h3 className="font-semibold text-white">Lender Decision Authority</h3>
            <p className="text-slate-400 text-sm mt-1">All lending decisions are made by you. GigWala provides evidence — you decide.</p>
          </div>
        </div>

        {/* Recent Applications */}
        <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
          <div className="px-6 py-4 border-b border-slate-700 flex items-center justify-between">
            <h2 className="font-semibold text-white">Recent Applications</h2>
            <Link to="/lender/applications" className="text-sky-400 text-sm hover:underline">View all →</Link>
          </div>
          {apps.length === 0 ? (
            <div className="p-10 text-center text-slate-400">No applications yet.</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-slate-400 text-xs uppercase tracking-wide border-b border-slate-700">
                    <th className="px-6 py-3 text-left">Worker</th>
                    <th className="px-6 py-3 text-left">Platform</th>
                    <th className="px-6 py-3 text-right">Amount</th>
                    <th className="px-6 py-3 text-left">GAI</th>
                    <th className="px-6 py-3 text-left">Band</th>
                    <th className="px-6 py-3 text-left">Status</th>
                    <th className="px-6 py-3 text-left">Applied</th>
                  </tr>
                </thead>
                <tbody>
                  {apps.map((app, i) => (
                    <tr key={app.id} className={`border-b border-slate-700/50 hover:bg-slate-700/40 cursor-pointer transition ${i % 2 ? 'bg-slate-800/50' : ''}`}
                      onClick={() => navigate('/lender/applications')}>
                      <td className="px-6 py-4 text-white font-medium">{app.full_name || 'Worker'}</td>
                      <td className="px-6 py-4 text-slate-300">{app.primary_platform || '—'}</td>
                      <td className="px-6 py-4 text-right text-white">₹{(app.requested_amount || 0).toLocaleString('en-IN')}</td>
                      <td className="px-6 py-4 text-sky-400 font-semibold">{app.gai != null ? app.gai.toFixed(1) : '—'}</td>
                      <td className="px-6 py-4 text-slate-300 text-xs">{app.capacity_band?.replace('_', ' ') || '—'}</td>
                      <td className="px-6 py-4">
                        <span className={`px-2 py-1 rounded-full text-xs font-medium ${statusColor[app.status] || 'bg-slate-700 text-slate-300'}`}>
                          {app.status?.replace('_', ' ')}
                        </span>
                      </td>
                      <td className="px-6 py-4 text-slate-400 text-xs">{new Date(app.created_at).toLocaleDateString('en-IN')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="mt-6 p-4 bg-slate-800/60 border border-slate-700 rounded-xl">
          <p className="text-slate-500 text-xs">
            ⚖️ <strong className="text-slate-400">Reminder:</strong> GigWala provides structured assessment evidence only. All lending decisions, loan disbursements,
            and repayment collections are carried out by you as the lender. GigWala is not a bank, NBFC, or payment processor.
          </p>
        </div>
      </div>
    </div>
  );
};

export default LenderDashboard;
