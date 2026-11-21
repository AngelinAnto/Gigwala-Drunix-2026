import React, { useEffect, useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { useNavigate, Link } from 'react-router-dom';
import { api } from '../services/api';
import Navbar from '../components/Navbar';

const roleColor: Record<string, string> = {
  worker: 'bg-sky-500/20 text-sky-400 border border-sky-500/30',
  lender: 'bg-purple-500/20 text-purple-400 border border-purple-500/30',
  admin: 'bg-amber-500/20 text-amber-400 border border-amber-500/30',
};

const AdminUsers: React.FC = () => {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [users, setUsers] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<'all' | 'worker' | 'lender' | 'admin'>('all');
  const [search, setSearch] = useState('');

  useEffect(() => {
    if (!user) { navigate('/login'); return; }
    api.getAdminUsers()
      .then(d => setUsers(d.users || []))
      .catch(e => setError(e.message))
      .finally(() => setLoading(false));
  }, [user]);

  const filtered = users.filter(u => {
    const matchRole = filter === 'all' || u.role === filter;
    const matchSearch = !search || u.name?.toLowerCase().includes(search.toLowerCase()) || u.email?.toLowerCase().includes(search.toLowerCase());
    return matchRole && matchSearch;
  });

  if (loading) return (
    <div className="min-h-screen bg-slate-900"><Navbar />
      <div className="flex items-center justify-center h-96"><div className="w-10 h-10 border-4 border-sky-500 border-t-transparent rounded-full animate-spin" /></div>
    </div>
  );

  return (
    <div className="min-h-screen bg-slate-900 text-slate-100">
      <Navbar />
      <div className="max-w-6xl mx-auto px-4 py-8">
        <div className="mb-6">
          <Link to="/admin/dashboard" className="text-sky-400 text-sm hover:underline">← Admin Dashboard</Link>
          <h1 className="text-2xl font-bold text-white mt-2">User Management</h1>
          <p className="text-slate-400 text-sm mt-1">{users.length} registered users across all roles.</p>
        </div>

        {error && <div className="bg-red-900/30 border border-red-500/40 rounded-xl p-3 mb-4 text-red-300 text-sm">{error}</div>}

        {/* Filters */}
        <div className="flex flex-wrap gap-3 mb-5">
          <input value={search} onChange={e => setSearch(e.target.value)} placeholder="Search by name or email…"
            className="bg-slate-800 border border-slate-600 rounded-xl px-4 py-2 text-white text-sm focus:outline-none focus:border-sky-500 w-64" />
          <div className="flex gap-2">
            {(['all', 'worker', 'lender', 'admin'] as const).map(r => (
              <button key={r} onClick={() => setFilter(r)}
                className={`px-3 py-2 rounded-xl text-sm font-medium border transition ${filter === r ? 'bg-sky-600 border-sky-500 text-white' : 'bg-slate-800 border-slate-600 text-slate-300 hover:border-sky-500'}`}>
                {r.charAt(0).toUpperCase() + r.slice(1)}
                {r !== 'all' && <span className="ml-1.5 text-xs opacity-70">({users.filter(u => u.role === r).length})</span>}
              </button>
            ))}
          </div>
        </div>

        <div className="bg-slate-800 rounded-2xl border border-slate-700 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-slate-400 text-xs uppercase tracking-wide border-b border-slate-700">
                  <th className="px-6 py-3 text-left">Name</th>
                  <th className="px-6 py-3 text-left">Email</th>
                  <th className="px-6 py-3 text-left">Role</th>
                  <th className="px-6 py-3 text-left">Phone</th>
                  <th className="px-6 py-3 text-left">Registered</th>
                  <th className="px-6 py-3 text-left">ID</th>
                </tr>
              </thead>
              <tbody>
                {filtered.length === 0 && (
                  <tr><td colSpan={6} className="px-6 py-10 text-center text-slate-400">No users match your filters.</td></tr>
                )}
                {filtered.map((u, i) => (
                  <tr key={u.id} className={`border-b border-slate-700/50 hover:bg-slate-700/40 transition ${i % 2 ? 'bg-slate-800/60' : ''}`}>
                    <td className="px-6 py-4 text-white font-medium">{u.name || '—'}</td>
                    <td className="px-6 py-4 text-slate-300 text-xs font-mono">{u.email}</td>
                    <td className="px-6 py-4">
                      <span className={`px-2 py-1 rounded-full text-xs font-medium ${roleColor[u.role] || 'bg-slate-700 text-slate-300 border border-slate-600'}`}>
                        {u.role}
                      </span>
                    </td>
                    <td className="px-6 py-4 text-slate-400 text-xs">{u.phone || '—'}</td>
                    <td className="px-6 py-4 text-slate-400 text-xs">{u.created_at ? new Date(u.created_at).toLocaleDateString('en-IN') : '—'}</td>
                    <td className="px-6 py-4 text-slate-500 text-xs font-mono">{u.id?.slice(0, 8)}…</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <p className="mt-4 text-slate-500 text-xs">
          🔒 Admin access is read-only. Sensitive worker financial data is not visible here in compliance with DPDP Act, 2023.
        </p>
      </div>
    </div>
  );
};

export default AdminUsers;
