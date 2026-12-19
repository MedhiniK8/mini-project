import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";
import { useAdminAuth } from "../adminAuth.jsx";
import AnnouncementNotification from "./AnnouncementNotification.jsx";

const menu = [
  ["Home", "/"],
  ["Explore", "/#explore"],
  ["Court Booking", "/booking"],
  ["Announcements", "/announcements"],
  ["My Bookings", "/my-bookings"],
  ["Settings", "/settings"],
  ["About Us", "/about"],
];

export default function SiteShell({ children, showAnnouncementNotifications = false }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const { user, logout, loading: studentLoading } = useAuth();
  const { admin, loading: adminLoading } = useAdminAuth();
  const location = useLocation();
  const navigate = useNavigate();

  async function handleLogout() {
    setLogoutError("");
    try {
      await logout();
      setMenuOpen(false);
      navigate("/");
    } catch (error) {
      setLogoutError(error.message);
    }
  }

  function renderNav(mobile = false) {
    return menu.map(([label, path]) => {
      const active = path === "/#explore"
        ? location.pathname === "/" && location.hash === "#explore"
        : location.pathname === path;
      return (
        <Link
          key={label}
          to={path}
          aria-current={active ? "page" : undefined}
          className={`nav-link ${active ? "nav-link-active" : ""}`}
          onClick={() => setMenuOpen(false)}
          hidden={mobile && label === "Explore" && location.pathname !== "/"}
        >
          {label}
        </Link>
      );
    });
  }

  return (
    <div className="app-frame">
      <header className="site-navigation">
        <div className="navigation-inner">
          <Link className="brand-lockup" to="/" onClick={() => setMenuOpen(false)}>
            <span className="brand-symbol" aria-hidden="true">C</span>
            <span>Court<span>Side</span></span>
          </Link>
          <nav className="desktop-navigation" aria-label="Main navigation">{renderNav()}</nav>
          <div className="navigation-account">
            {user ? (
              <>
                <Link className="navigation-user" to="/settings" title="Account settings">
                  <span className="profile-monogram" aria-hidden="true">{user.full_name?.trim()?.charAt(0)?.toUpperCase() || "P"}</span>
                  <span>{user.full_name}</span>
                </Link>
                <button className="navigation-logout" type="button" onClick={handleLogout}>Log out</button>
              </>
            ) : (
              <><Link className="navigation-login" to="/login">Log in</Link><Link className="button button-small" to="/register">Create account</Link></>
            )}
          </div>
          <button className="mobile-menu-toggle" type="button" aria-label="Open navigation menu" aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>
            <span /><span /><span />
          </button>
        </div>
        {menuOpen && <nav className="mobile-navigation" aria-label="Mobile navigation">{renderNav(true)}</nav>}
      </header>
      {showAnnouncementNotifications && (
        <AnnouncementNotification
          account={user || admin}
          role={user ? "student" : admin ? "admin" : undefined}
          loading={studentLoading || adminLoading}
        />
      )}
      {logoutError && <p className="global-error" role="alert">{logoutError}</p>}
      {children}
    </div>
  );
}
