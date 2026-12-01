import React, { useState, useEffect } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { api } from '../services/api';

export const Navbar: React.FC = () => {
  const { user, logout, switchDemoUser } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const [notifications, setNotifications] = useState<any[]>([]);
  const [showNotifs, setShowNotifs] = useState(false);
  const [showPersonaMenu, setShowPersonaMenu] = useState(false);
  const [sysHealth, setSysHealth] = useState<any | null>(null);

  useEffect(() => {
    api.getHealth().then(setSysHealth).catch(() => {});
  }, []);

  useEffect(() => {
    if (user) {
      api.getNotifications()
        .then(setNotifications)
        .catch(() => {});
    }
  }, [user, location.pathname]);

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  const handleMarkRead = async (id: string, link?: string) => {
    await api.markNotificationRead(id);
    setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: 1 } : n)));
    if (link) {
      setShowNotifs(false);
      navigate(link);
    }
  };

  const roleNavItems = {
    worker: [
      { label: 'Overview', path: '/worker/dashboard' },
      { label: 'My Documents', path: '/worker/documents' },
      { label: 'Credit Assessment', path: '/worker/assessment' },
      { label: 'Repayment Schedule', path: '/worker/repayments' },
      { label: 'Gig Profile & Consent', path: '/worker/profile' },
    ],
    lender: [
      { label: 'Portfolio Dashboard', path: '/lender/dashboard' },
      { label: 'Application Queue', path: '/lender/applications' },
      { label: 'Repayments & Missed Cases', path: '/lender/repayments' },
    ],
    admin: [
      { label: 'Platform Analytics', path: '/admin/dashboard' },
      { label: 'DRUNIX Blockchain Explorer', path: '/admin/drunix' },
      { label: 'User Management', path: '/admin/users' },
      { label: 'Audit Trail', path: '/admin/audit' },
    ],
  };

  const navs = user ? roleNavItems[user.role] || [] : [];

  return (
    <header className="bg-white border-b border-slate-200 sticky top-0 z-40 shadow-xs">
      {/* Top Banner Notice: Authentic Environment Telemetry */}
      <div className="bg-slate-900 text-slate-300 px-4 py-1.5 text-xs flex justify-between items-center border-b border-slate-800">
        <div className="flex items-center gap-2">
          <span className={`w-2 h-2 rounded-full ${
            sysHealth?.status === 'healthy'
              ? 'bg-emerald-400'
              : sysHealth?.status === 'degraded'
              ? 'bg-amber-400'
              : 'bg-slate-400'
          }`}></span>
          <span>
            <strong className="text-white">
              {sysHealth?.drunix?.mode === 'REAL_NETWORK'
                ? (sysHealth?.drunix?.connected ? 'DRUNIX NETWORK CONNECTED:' : 'DRUNIX NETWORK UNREACHABLE:')
                : 'LOCAL SIMULATION MODE:'}
            </strong>{' '}
            DB: <strong>{sysHealth?.database?.backend === 'yugabyte' ? 'YugabyteDB' : 'SQLite (Dev)'}</strong> ·{' '}
            KeyDB: <strong>{sysHealth?.keydb?.mode === 'keydb' ? (sysHealth?.keydb?.healthy ? 'KeyDB Connected' : 'KeyDB Offline') : 'In-Memory TTL'}</strong>
          </span>
        </div>
        <div className="flex items-center gap-3">
          <span className="hidden sm:inline text-slate-400">Quick Persona Switch:</span>
          <div className="relative">
            <button
              onClick={() => setShowPersonaMenu(!showPersonaMenu)}
              className="bg-slate-800 hover:bg-slate-700 text-white font-medium px-2.5 py-0.5 rounded text-[11px] flex items-center gap-1 border border-slate-700 cursor-pointer"
            >
              👤 Switch Demo Persona ▾
            </button>
            {showPersonaMenu && (
              <div className="absolute right-0 mt-1 w-64 bg-white rounded-lg shadow-xl border border-slate-200 py-1 text-slate-800 z-50 text-xs">
                <div className="px-3 py-1.5 text-[10px] font-bold text-slate-400 uppercase tracking-wider">Workers</div>
                <button
                  onClick={() => { switchDemoUser('selvi'); setShowPersonaMenu(false); navigate('/worker/dashboard'); }}
                  className="w-full text-left px-3 py-1.5 hover:bg-slate-50 flex justify-between"
                >
                  <span>Selvi R (Swiggy + Zomato)</span>
                  <span className="text-emerald-600 font-semibold">Strong E1</span>
                </button>
                <button
                  onClick={() => { switchDemoUser('karthik'); setShowPersonaMenu(false); navigate('/worker/dashboard'); }}
                  className="w-full text-left px-3 py-1.5 hover:bg-slate-50 flex justify-between"
                >
                  <span>Karthik M (Bank only)</span>
                  <span className="text-amber-600 font-semibold">Review E4</span>
                </button>
                <button
                  onClick={() => { switchDemoUser('rajesh'); setShowPersonaMenu(false); navigate('/worker/repayments'); }}
                  className="w-full text-left px-3 py-1.5 hover:bg-slate-50 flex justify-between"
                >
                  <span>Rajesh Kumar (Overdue)</span>
                  <span className="text-rose-600 font-semibold">Overdue</span>
                </button>
                <div className="border-t border-slate-100 my-1"></div>
                <div className="px-3 py-1.5 text-[10px] font-bold text-slate-400 uppercase tracking-wider">Lender & Admin</div>
                <button
                  onClick={() => { switchDemoUser('lender'); setShowPersonaMenu(false); navigate('/lender/dashboard'); }}
                  className="w-full text-left px-3 py-1.5 hover:bg-slate-50 flex justify-between"
                >
                  <span>Citi Underwriter</span>
                  <span className="text-blue-600 font-semibold">Lender</span>
                </button>
                <button
                  onClick={() => { switchDemoUser('admin'); setShowPersonaMenu(false); navigate('/admin/dashboard'); }}
                  className="w-full text-left px-3 py-1.5 hover:bg-slate-50 flex justify-between"
                >
                  <span>System Admin</span>
                  <span className="text-purple-600 font-semibold">Admin</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Main Navbar */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex justify-between h-16">
          {/* Logo & Brand */}
          <div className="flex items-center gap-8">
            <Link to="/" className="flex items-center gap-2.5">
              <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-sky-600 to-indigo-600 flex items-center justify-center text-white shadow-sm font-extrabold text-lg">
                GW
              </div>
              <div>
                <span className="font-extrabold text-xl tracking-tight text-slate-900">GigWala</span>
                <span className="ml-1 text-[10px] font-bold bg-sky-100 text-sky-800 px-1.5 py-0.5 rounded uppercase">
                  DRUNIX FinTech
                </span>
              </div>
            </Link>

            {/* Desktop Navigation Links */}
            {user && (
              <nav className="hidden md:flex space-x-1">
                {navs.map((item) => {
                  const isActive = location.pathname === item.path;
                  return (
                    <Link
                      key={item.path}
                      to={item.path}
                      className={`px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
                        isActive
                          ? 'bg-slate-100 text-sky-700 font-semibold'
                          : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                      }`}
                    >
                      {item.label}
                    </Link>
                  );
                })}
              </nav>
            )}
          </div>

          {/* Right Action Icons & User Info */}
          <div className="flex items-center gap-3">
            {user ? (
              <>
                {/* Notifications Bell */}
                <div className="relative">
                  <button
                    onClick={() => setShowNotifs(!showNotifs)}
                    className="p-2 text-slate-500 hover:text-slate-700 hover:bg-slate-100 rounded-lg relative cursor-pointer"
                    title="Notifications"
                  >
                    🔔
                    {unreadCount > 0 && (
                      <span className="absolute top-1 right-1 w-4 h-4 rounded-full bg-rose-500 text-white text-[10px] flex items-center justify-center font-bold">
                        {unreadCount}
                      </span>
                    )}
                  </button>

                  {/* Notifications Dropdown */}
                  {showNotifs && (
                    <div className="absolute right-0 mt-2 w-80 sm:w-96 bg-white rounded-xl shadow-2xl border border-slate-200 py-2 z-50">
                      <div className="px-4 py-2 border-b border-slate-100 flex justify-between items-center">
                        <span className="font-bold text-sm text-slate-800">Notifications ({unreadCount} new)</span>
                        <span className="text-[11px] text-slate-400">In-App Delivery</span>
                      </div>
                      <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
                        {notifications.length === 0 ? (
                          <div className="p-4 text-center text-xs text-slate-400">No notifications</div>
                        ) : (
                          notifications.map((n) => (
                            <div
                              key={n.id}
                              onClick={() => handleMarkRead(n.id, n.link)}
                              className={`p-3 text-xs hover:bg-slate-50 cursor-pointer ${
                                !n.is_read ? 'bg-sky-50/50' : ''
                              }`}
                            >
                              <div className="flex justify-between items-start mb-1">
                                <span className={`font-semibold ${!n.is_read ? 'text-sky-900' : 'text-slate-700'}`}>
                                  {n.title}
                                </span>
                                <span className="text-[10px] text-slate-400">
                                  {new Date(n.created_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                </span>
                              </div>
                              <p className="text-slate-600 line-clamp-2">{n.message}</p>
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  )}
                </div>

                {/* User Role Badge & Name */}
                <div className="flex items-center gap-2 border-l border-slate-200 pl-3">
                  <div className="text-right hidden sm:block">
                    <div className="text-sm font-bold text-slate-900 leading-tight">{user.name}</div>
                    <div className="text-[11px] text-slate-500 capitalize">{user.role} Account</div>
                  </div>
                  <button
                    onClick={logout}
                    className="text-xs bg-slate-100 hover:bg-slate-200 text-slate-700 font-semibold px-2.5 py-1.5 rounded-lg border border-slate-300 cursor-pointer"
                  >
                    Logout
                  </button>
                </div>
              </>
            ) : (
              <div className="flex items-center gap-2">
                <Link
                  to="/login"
                  className="text-sm font-semibold text-slate-700 hover:text-sky-600 px-3 py-1.5 rounded-lg"
                >
                  Sign In
                </Link>
                <Link
                  to="/register"
                  className="text-sm font-semibold bg-sky-600 hover:bg-sky-700 text-white px-3.5 py-1.5 rounded-lg shadow-sm"
                >
                  Create Account
                </Link>
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  );
};


export default Navbar;
