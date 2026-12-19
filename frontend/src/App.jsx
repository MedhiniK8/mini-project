import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import BookingPage from "./pages/BookingPage.jsx";
import CourtCalendarPage from "./pages/CourtCalendarPage.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import LandingPage from "./pages/LandingPage.jsx";
import LoginPage from "./pages/LoginPage.jsx";
import MyBookingsPage from "./pages/MyBookingsPage.jsx";
import RegisterPage from "./pages/RegisterPage.jsx";
import AboutPage from "./pages/AboutPage.jsx";
import AnnouncementsPage from "./pages/AnnouncementsPage.jsx";
import SettingsPage from "./pages/SettingsPage.jsx";
import { AuthProvider, useAuth } from "./auth.jsx";
import { AdminAuthProvider, useAdminAuth } from "./adminAuth.jsx";
import { ProtectedAdminRoute } from "./components/AdminLayout.jsx";
import { AdminRegisterPage } from "./pages/AdminAuthPages.jsx";
import {
  AdminAnnouncementsPage,
  AdminBlockoutsPage,
  AdminBookingsPage,
  AdminCourtsPage,
  AdminEquipmentPage,
  AdminHomePage,
  AdminSportsPage,
} from "./pages/AdminPages.jsx";

function ProtectedRoute({ children }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <main className="page-loading" role="status">Restoring your session…</main>;
  if (!user) {
    return <Navigate to="/login" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }
  return children;
}

function AuthenticatedAnnouncementsPage() {
  const { user, csrfToken: studentCsrf, loading: studentLoading } = useAuth();
  const { admin, csrfToken: adminCsrf, loading: adminLoading } = useAdminAuth();
  if (studentLoading || adminLoading) {
    return <main className="page-loading" role="status">Restoring your session…</main>;
  }
  return (
    <AnnouncementsPage
      csrfToken={admin && !user ? adminCsrf : studentCsrf}
      isAdmin={Boolean(admin && !user)}
      isAuthenticated={Boolean(user || admin)}
    />
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/verify-email" element={<Navigate to="/register" replace />} />
      <Route path="/dashboard" element={<ProtectedRoute><DashboardPage /></ProtectedRoute>} />
      <Route path="/courts/:courtId/calendar" element={<CourtCalendarPage />} />
      <Route path="/booking" element={<BookingPage />} />
      <Route path="/my-bookings" element={<ProtectedRoute><MyBookingsPage /></ProtectedRoute>} />
      <Route path="/settings" element={<ProtectedRoute><SettingsPage /></ProtectedRoute>} />
      <Route path="/about" element={<AboutPage />} />
      <Route path="/announcements" element={<AuthenticatedAnnouncementsPage />} />
      <Route path="/admin/register" element={<AdminRegisterPage />} />
      <Route path="/admin/login" element={<Navigate to="/login" replace />} />
      <Route path="/admin" element={<ProtectedAdminRoute><AdminHomePage /></ProtectedAdminRoute>} />
      <Route path="/admin/announcements" element={<ProtectedAdminRoute><AdminAnnouncementsPage /></ProtectedAdminRoute>} />
      <Route path="/admin/bookings" element={<ProtectedAdminRoute><AdminBookingsPage /></ProtectedAdminRoute>} />
      <Route path="/admin/blockouts" element={<ProtectedAdminRoute><AdminBlockoutsPage /></ProtectedAdminRoute>} />
      <Route path="/admin/sports" element={<ProtectedAdminRoute><AdminSportsPage /></ProtectedAdminRoute>} />
      <Route path="/admin/courts" element={<ProtectedAdminRoute><AdminCourtsPage /></ProtectedAdminRoute>} />
      <Route path="/admin/equipment" element={<ProtectedAdminRoute><AdminEquipmentPage /></ProtectedAdminRoute>} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AdminAuthProvider>
          <AppRoutes />
        </AdminAuthProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
