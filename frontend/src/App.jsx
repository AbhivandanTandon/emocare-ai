import React, { Suspense, lazy, useEffect, useState } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Toaster } from 'react-hot-toast';
import API from './api/client';
import ErrorBoundary from './components/ErrorBoundary';
import IntakePromptModal from './components/IntakePromptModal';
import { useAuthStore } from './store/authStore';
import Login from './pages/Login';
import Register from './pages/Register';
import ForgotPassword from './pages/ForgotPassword';
import ResetPassword from './pages/ResetPassword';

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
  const location = useLocation();
  if (!user) return <Navigate to="/login" replace />;
  if (
    user.role === 'user' &&
    user.intake_completed === false &&
    location.pathname !== '/intake'
  ) {
    return <Navigate to="/intake" replace />;
  }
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

  const intakeRequired =
    user?.role === 'user' &&
    user.intake_completed === false &&
    location.pathname !== '/intake';

  useEffect(() => {
    if (intakeRequired) {
      navigate('/intake', { replace: true });
    }
  }, [intakeRequired, navigate]);

  if (!intakeRequired) return null;

  return (
    <IntakePromptModal
      onComplete={() => navigate('/intake', { replace: true })}
    />
  );
}

export default function App() {
  const { user, login, clearUser } = useAuthStore();
  const [sessionChecked, setSessionChecked] = useState(!user);

  // Wake the free backend while the user is on the login/register page.
  useEffect(() => {
    if (!user) {
      API.get('/health', { timeout: 15000 }).catch(() => {});
    }
  }, [user]);

  // Verify HttpOnly session cookie before rendering protected pages. This
  // prevents a stale cached admin profile from firing dashboard requests
  // after a failed/expired login.
  useEffect(() => {
    if (!user) {
      setSessionChecked(true);
      return;
    }
    let active = true;
    setSessionChecked(false);
    API.get('/auth/me', { timeout: 15000 })
      .then(({ data }) => {
        if (active) login(data);
      })
      .catch(() => {
        if (active) clearUser();
      })
      .finally(() => {
        if (active) setSessionChecked(true);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.user_id]);

  if (!sessionChecked) return <PageFallback />;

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
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/reset-password" element={<ResetPassword />} />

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
