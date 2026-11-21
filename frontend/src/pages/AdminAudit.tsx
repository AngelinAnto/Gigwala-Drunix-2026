import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api } from '../services/api';
import Navbar from '../components/Navbar';

const actionColor: Record<string, string> = {
  login: 'bg-sky-500/20 text-sky-400',
  register: 'bg-emerald-500/20 text-emerald-400',
  assessment_created: 'bg-purple-500/20 text-purple-400',
  loan_applied: 'bg-amber-500/20 text-amber-400',
  loan_approved: 'bg-emerald-500/20 text-emerald-400',
  loan_rejected: 'bg-red-500/20 text-red-400',
  payment_confirmed: 'bg-emerald-500/20 text-emerald-400',
  document_uploaded: 'bg-slate-500/20 text-slate-400',
  drunix_anchored: 'bg-violet-500/20 text-violet-400',
};

const AdminAudit: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [logs, setLogs] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(0);
  const PAGE_SIZE = 25;

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getAdminAuditLogs()
      .then(d => setLogs(d.logs || []))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, [user]);

  const filtered = logs.filter(l => {
    if (!search) return true;
    return (l.action || '').toLowerCase().includes(search.toLowerCase())
      || (l.entity_type || '').toLowerCase().includes(search.toLowerCase())
      || (l.user_id || '').toLowerCase().includes(search.toLowerCase());
  });

  const paged = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const totalPages = Math.ceil(filtered.length / PAGE_SIZE);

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
          <Link to="/admin/dashboard" className="text-sky-400 text-sm hover:underline">← Admin Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">Audit Log</h1>
          <p className="text-slate-400 text-sm mt-1">{logs.length} events recorded. Immutable activity trail for compliance and dispute resolution.</p>
        </div>

        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-4 text-red-300 text-sm">{error}</div>}

        <div className="flex gap-3 mb-5 flex-wrap items-center">
          <input value={search} onChange={e => { setSearch(e.target.value); setPage(0); }} placeholder="Search action, entity, or user ID…"
            className="bg-slate-800 border border-slate-600 rounded-xl px-4 py-2 text-white text-sm focus:outline-none focus:border-sky-500 w-72" />
          <span className="text-slate-500 text-sm">{filtered.length} matching events</span>
        </div>

        <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-slate-400 text-xs uppercase tracking-wide border-b border-slate-700">
                  <th className="px-5 py-3 text-left">Timestamp</th>
                  <th className="px-5 py-3 text-left">Action</th>
                  <th className="px-5 py-3 text-left">Entity</th>
                  <th className="px-5 py-3 text-left">Entity ID</th>
                  <th className="px-5 py-3 text-left">User ID</th>
                  <th className="px-5 py-3 text-left">Details</th>
                </tr>
              </thead>
              <tbody>
                {paged.length === 0 && (
                  <tr><td colSpan={6} className="px-5 py-10 text-center text-slate-400">No audit events found.</td></tr>
                )}
                {paged.map((log, i) => (
                  <tr key={log.id || i} className={`border-b border-slate-700/50 hover:bg-slate-700/30 transition ${i % 2 ? 'bg-slate-800/60' : ''}`}>
                    <td className="px-5 py-3 text-slate-400 text-xs whitespace-nowrap">
                      {log.created_at ? new Date(log.created_at).toLocaleString('en-IN', { hour12: false }) : '—'}
                    </td>
                    <td className="px-5 py-3">
                      <span className={`px-2 py-0.5 rounded-full text-xs font-medium ${actionColor[log.action] || 'bg-slate-700 text-slate-400'}`}>
                        {log.action || '—'}
                      </span>
                    </td>
                    <td className="px-5 py-3 text-slate-300 text-xs">{log.entity_type || '—'}</td>
                    <td className="px-5 py-3 text-slate-500 text-xs font-mono">
                      {log.entity_id ? log.entity_id.slice(0, 10) + '…' : '—'}
                    </td>
                    <td className="px-5 py-3 text-slate-500 text-xs font-mono">
                      {log.user_id ? log.user_id.slice(0, 10) + '…' : '—'}
                    </td>
                    <td className="px-5 py-3 text-slate-400 text-xs max-w-56 truncate" title={typeof log.details === 'string' ? log.details : JSON.stringify(log.details)}>
                      {typeof log.details === 'string' ? log.details : JSON.stringify(log.details) || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPages > 1 && (
            <div className="px-5 py-4 border-t border-slate-700 flex items-center justify-between">
              <span className="text-slate-400 text-sm">Page {page + 1} of {totalPages}</span>
              <div className="flex gap-2">
                <button disabled={page === 0} onClick={() => setPage(p => p - 1)}
                  className="px-3 py-1.5 bg-slate-700 hover:bg-slate-600 text-slate-300 rounded-lg text-sm transition disabled:opacity-40">← Prev</button>
                <button disabled={page >= totalPages - 1} onClick={() => setPage(p => p + 1)}
                  className="px-3 py-1.5 bg-slate-700 hover:bg-slate-600 text-slate-300 rounded-lg text-sm transition disabled:opacity-40">Next →</button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default AdminAudit;
