import React, { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import API from './api/client';
import ErrorBoundary from './components/ErrorBoundary';
import IntakePromptModal from './components/IntakePromptModal';
import { useAuthStore } from './store/authStore';
import Login from './pages/Login';
import Register from './pages/Register';

const Chat = lazy(() => import('./pages/Chat'));
const IntakeForm = lazy(() => import('./pages/IntakeForm'));
const AdminDashboard = lazy(() => import('./pages/AdminDashboard'));
const DoctorDashboard = lazy(() => import('./pages/DoctorDashboard'));

function PageFallback() {
  return (
    <div style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: '100vh' }}>
      <div className="dots"><span /><span /><span /></div>
    </div>
  );
}

function Guard({ children, roles }) {
  const { user } = useAuthStore();
  if (!user) return <Navigate to="/login" replace />;
  if (roles && !roles.includes(user.role)) {
    return (
      <Navigate
        to={
          user.role === 'admin' ? '/admin' :
          user.role === 'therapist' ? '/therapist' : '/chat'
        }
        replace
      />
    );
  }
  return children;
}

function IntakePromptGate() {
  const { user } = useAuthStore();
  const location = useLocation();
  const navigate = useNavigate();
  const [dismissedForUserId, setDismissedForUserId] = useState(null);

  const shouldShow =
    user?.role === 'user' &&
    user.intake_completed === false &&
    location.pathname !== '/intake' &&
    dismissedForUserId !== user.user_id;

  if (!shouldShow) return null;

  return (
    <IntakePromptModal
      onComplete={() => navigate('/intake')}
      onLater={() => setDismissedForUserId(user.user_id)}
    />
  );
}

export default function App() {
  const { user, login, clearUser } = useAuthStore();

  // Verify HttpOnly session cookie on initial mount when a cached user profile exists
  useEffect(() => {
    if (!user) return;
    let active = true;
    API.get('/auth/me')
      .then(({ data }) => {
        if (active) login(data);
      })
      .catch((err) => {
        if (active && err.response?.status === 401) clearUser();
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.user_id]);

  const defaultRoute = !user ? '/login'
    : user.role === 'admin'     ? '/admin'
    : user.role === 'therapist' ? '/therapist'
    : '/chat';

  return (
    <ErrorBoundary>
      <BrowserRouter>
        <Toaster
          position="top-right"
          toastOptions={{
            style: {
              background:   'var(--c00)',
              color:        'var(--text-1)',
              border:       '1px solid var(--border-2)',
              borderRadius: '8px',
              fontSize:     '14px',
              boxShadow:    'var(--shadow-md)',
            },
          }}
        />
        <IntakePromptGate />
        <Suspense fallback={<PageFallback />}>
          <Routes>
            {/* Public */}
            <Route path="/login"    element={!user ? <Login />    : <Navigate to={defaultRoute} />} />
            <Route path="/register" element={!user ? <Register /> : <Navigate to={defaultRoute} />} />

            {/* User */}
            <Route path="/intake" element={<Guard><IntakeForm /></Guard>} />
            <Route path="/chat"   element={<Guard><Chat /></Guard>} />

            {/* Admin */}
            <Route path="/admin" element={
              <Guard roles={['admin']}><AdminDashboard /></Guard>
            } />

            {/* Doctor */}
            <Route path="/therapist" element={
              <Guard roles={['therapist', 'admin']}><DoctorDashboard /></Guard>
            } />

            {/* Catch-all */}
            <Route path="*" element={<Navigate to={defaultRoute} replace />} />
          </Routes>
        </Suspense>
      </BrowserRouter>
    </ErrorBoundary>
  );
}
