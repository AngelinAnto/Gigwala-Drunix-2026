import React from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import { useAuth } from './context/AuthContext';
import ProtectedRoute from './components/ProtectedRoute';

// Public pages
import Login from './pages/Login';
import Register from './pages/Register';
import HomePage from './pages/HomePage';

// Worker pages
import WorkerDashboard from './pages/WorkerDashboard';
import DocumentUpload from './pages/DocumentUpload';
import AssessmentView from './pages/AssessmentView';
import WorkerRepayments from './pages/WorkerRepayments';
import WorkerProfile from './pages/WorkerProfile';

// Lender pages
import LenderDashboard from './pages/LenderDashboard';
import LenderApplications from './pages/LenderApplications';
import LenderRepayments from './pages/LenderRepayments';

// Admin pages
import AdminDashboard from './pages/AdminDashboard';
import DrunixExplorer from './pages/DrunixExplorer';
import AdminUsers from './pages/AdminUsers';
import AdminAudit from './pages/AdminAudit';

const RoleRedirect: React.FC = () => {
  const { user } = useAuth();
  if (!user) return <Navigate to="/login" replace />;
  if (user.role === 'admin') return <Navigate to="/admin/dashboard" replace />;
  if (user.role === 'lender') return <Navigate to="/lender/dashboard" replace />;
  return <Navigate to="/worker/dashboard" replace />;
};

const App: React.FC = () => {
  return (
    <Routes>
      {/* Public */}
      <Route path="/" element={<HomePage />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />
      <Route path="/dashboard" element={<RoleRedirect />} />

      {/* Worker routes */}
      <Route path="/worker/dashboard" element={<ProtectedRoute allowedRoles={['worker']}><WorkerDashboard /></ProtectedRoute>} />
      <Route path="/worker/documents" element={<ProtectedRoute allowedRoles={['worker']}><DocumentUpload /></ProtectedRoute>} />
      <Route path="/worker/assessment" element={<ProtectedRoute allowedRoles={['worker']}><AssessmentView /></ProtectedRoute>} />
      <Route path="/worker/repayments" element={<ProtectedRoute allowedRoles={['worker']}><WorkerRepayments /></ProtectedRoute>} />
      <Route path="/worker/profile" element={<ProtectedRoute allowedRoles={['worker']}><WorkerProfile /></ProtectedRoute>} />

      {/* Lender routes */}
      <Route path="/lender/dashboard" element={<ProtectedRoute allowedRoles={['lender']}><LenderDashboard /></ProtectedRoute>} />
      <Route path="/lender/applications" element={<ProtectedRoute allowedRoles={['lender']}><LenderApplications /></ProtectedRoute>} />
      <Route path="/lender/repayments" element={<ProtectedRoute allowedRoles={['lender']}><LenderRepayments /></ProtectedRoute>} />

      {/* Admin routes */}
      <Route path="/admin/dashboard" element={<ProtectedRoute allowedRoles={['admin']}><AdminDashboard /></ProtectedRoute>} />
      <Route path="/admin/drunix" element={<ProtectedRoute allowedRoles={['admin']}><DrunixExplorer /></ProtectedRoute>} />
      <Route path="/admin/users" element={<ProtectedRoute allowedRoles={['admin']}><AdminUsers /></ProtectedRoute>} />
      <Route path="/admin/audit" element={<ProtectedRoute allowedRoles={['admin']}><AdminAudit /></ProtectedRoute>} />

      {/* Fallback */}
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
};

export default App;
