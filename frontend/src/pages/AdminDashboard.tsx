import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api } from '../services/api';
import Navbar from '../components/Navbar';

const AdminDashboard: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [stats, setStats] = useState<any>({});
  const [loading, setLoading] = useState(true);
  const [resetting, setResetting] = useState(false);
  const [resetMsg, setResetMsg] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getAdminStats().then(d => setStats(d)).catch(e => setError(e.message)).finally(() => setLoading(false));
  }, [user]);

  const handleReset = async () => {
    if (!confirm('Reset all demo data? This will re-seed the 5 demo personas and cannot be undone.')) return;
    setResetting(true); setResetMsg(''); setError('');
    try {
      const r = await api.resetDemoData();
      setResetMsg(r.message || 'Demo data reset successfully.');
      const s = await api.getAdminStats();
      setStats(s);
    } catch (e: any) { setError(e.message); }
    finally { setResetting(false); }
  };

  const kpis = [
    { label: 'Total Workers', value: stats.total_workers ?? '—', icon: '👷', color: 'sky' },
    { label: 'Lenders', value: stats.total_lenders ?? '—', icon: '🏦', color: 'purple' },
    { label: 'Assessments', value: stats.total_assessments ?? '—', icon: '📊', color: 'emerald' },
    { label: 'Applications', value: stats.total_applications ?? '—', icon: '📋', color: 'amber' },
    { label: 'Active Loans', value: stats.active_loans ?? '—', icon: '💰', color: 'green' },
    { label: 'Overdue Cases', value: stats.overdue_cases ?? '—', icon: '⚠️', color: 'red' },
    { label: 'DRUNIX Blocks', value: stats.drunix_block_height ?? '—', icon: '🔗', color: 'violet' },
    { label: 'Audit Events', value: stats.audit_events ?? '—', icon: '🔍', color: 'slate' },
  ];

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-6xl mx-auto px-4 py-8">
        <div className="mb-8 flex items-start justify-between flex-wrap gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">Admin Dashboard</h1>
            <p className="text-slate-400 text-sm mt-1">Platform health, statistics, and management tools.</p>
          </div>
          <button onClick={handleReset} disabled={resetting}
            className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded-xl text-sm font-medium transition disabled:opacity-50">
            {resetting ? '⏳ Resetting…' : '🔄 Reset Demo Data'}
          </button>
        </div>

        {resetMsg && <div className="bg-emerald-900/30 border border-emerald-500/40 rounded-xl p-3 mb-5 text-emerald-300 text-sm">{resetMsg}</div>}
        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-5 text-red-300 text-sm">{error}</div>}

        {/* KPI Grid */}
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
          {kpis.map(k => (
            <div key={k.label} className="bg-slate-800 rounded-2xl p-5 border border-slate-700 hover:border-slate-500 transition">
              <div className="text-2xl mb-2">{k.icon}</div>
              <p className="text-3xl font-bold text-white">{k.value}</p>
              <p className="text-slate-400 text-sm mt-1">{k.label}</p>
            </div>
          ))}
        </div>

        {/* Quick Links */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-8">
          <Link to="/admin/users" className="bg-slate-800 hover:bg-slate-700 rounded-2xl p-6 border border-slate-700 transition group">
            <div className="text-3xl mb-3">👥</div>
            <h3 className="font-semibold text-white group-hover:text-sky-400 transition">User Management</h3>
            <p className="text-slate-400 text-sm mt-1">View and manage worker and lender accounts.</p>
          </Link>
          <Link to="/admin/drunix" className="bg-slate-800 hover:bg-slate-700 rounded-2xl p-6 border border-slate-700 transition group">
            <div className="text-3xl mb-3">🔗</div>
            <h3 className="font-semibold text-white group-hover:text-sky-400 transition">DRUNIX Explorer</h3>
            <p className="text-slate-400 text-sm mt-1">View blockchain ledger blocks and verification status.</p>
          </Link>
          <Link to="/admin/audit" className="bg-slate-800 hover:bg-slate-700 rounded-2xl p-6 border border-slate-700 transition group">
            <div className="text-3xl mb-3">🔍</div>
            <h3 className="font-semibold text-white group-hover:text-sky-400 transition">Audit Log</h3>
            <p className="text-slate-400 text-sm mt-1">Review all system events and user actions.</p>
          </Link>
        </div>

        {/* DRUNIX status */}
        <div className="bg-slate-800 rounded-2xl border border-slate-700 p-6">
          <h2 className="font-semibold text-white mb-4 flex items-center gap-2">
            <span>🔗</span> DRUNIX Integration Status
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-slate-700/40 rounded-xl p-4">
              <p className="text-xs text-slate-400 mb-1">Network Mode</p>
              <p className="text-white font-semibold">{stats.drunix_mode || 'Simulated (Local)'}</p>
            </div>
            <div className="bg-slate-700/40 rounded-xl p-4">
              <p className="text-xs text-slate-400 mb-1">Latest Block Height</p>
              <p className="text-white font-semibold">{stats.drunix_block_height ?? '—'}</p>
            </div>
            <div className="bg-slate-700/40 rounded-xl p-4">
              <p className="text-xs text-slate-400 mb-1">Channel</p>
              <p className="text-white font-semibold font-mono text-sm">{stats.drunix_channel || 'gigwala-channel'}</p>
            </div>
          </div>
          <div className="mt-4 p-3 bg-violet-900/20 border border-violet-500/20 rounded-xl">
            <p className="text-violet-300 text-xs">
              🔗 DRUNIX (Hyperledger Fabric) anchors each assessment as an immutable block with SHA-256 feature digest,
              preventing post-hoc score manipulation. In production, blocks are committed to the DRUNIX network endorsed by all participating MSPs.
            </p>
          </div>
        </div>
      </div>
    </div>
  );
};

export default AdminDashboard;
