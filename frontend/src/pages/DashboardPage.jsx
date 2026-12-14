import { Link } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import SiteShell from "../components/SiteShell.jsx";

export default function DashboardPage() {
  const { user } = useAuth();
  return (
    <SiteShell>
      <main className="content-page dashboard-page">
        <p className="eyebrow">STUDENT ACCOUNT</p>
        <h1>{user?.full_name}</h1>
        <p>Manage your bookings and account details.</p>
        <div className="dashboard-actions">
          <Link className="button" to="/my-bookings">View My Bookings</Link>
          <Link className="button button-outline" to="/settings">Account Settings</Link>
          <Link className="text-link" to="/booking">Browse courts</Link>
        </div>
      </main>
    </SiteShell>
  );
}
