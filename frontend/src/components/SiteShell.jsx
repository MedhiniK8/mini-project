import { useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";

const menu = [
  ["Home", "/", "⌂"],
  ["Explore", "/#explore", "◈"],
  ["Court Booking", "/booking", "▦"],
  ["My Bookings", "/my-bookings", "◷"],
  ["Settings", "/settings", "⚙"],
  ["About Us", "/about", "ⓘ"],
];

export default function SiteShell({ children }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const { user, logout } = useAuth();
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

  function renderNav() {
    return menu.map(([label, path, icon]) => (
      <Link
        key={label}
        to={path}
        aria-current={path === "/#explore"
          ? location.pathname === "/" && location.hash === "#explore" ? "page" : undefined
          : location.pathname === path ? "page" : undefined}
        className={`side-link ${((path === "/#explore" && location.pathname === "/" && location.hash === "#explore") || (path !== "/#explore" && location.pathname === path)) ? "side-link-active" : ""}`}
        onClick={() => setMenuOpen(false)}
      >
        <span className="side-link-icon" aria-hidden="true">{icon}</span>
        <span>{label}</span>
      </Link>
    ));
  }

  return (
    <div className="app-frame">
      {menuOpen && <button className="side-backdrop" aria-label="Close navigation" onClick={() => setMenuOpen(false)} />}
      <aside className={`app-sidebar ${menuOpen ? "app-sidebar-open" : ""}`} aria-label="Main navigation">
        <Link className="brand-lockup" to="/" onClick={() => setMenuOpen(false)}>
          <span className="brand-symbol" aria-hidden="true">C</span>
          <span>Court<span>Side</span><small>SPORTS &amp; BOOKING</small></span>
        </Link>
        <p className="sidebar-label">MENU</p>
        <nav className="side-navigation">{renderNav()}</nav>
        <div className="sidebar-bottom">
          <div className="sidebar-game-note"><span className="live-dot" /> Ready when you are<span>Courts open 06:00–20:00</span></div>
          {user ? (
            <button className="sidebar-profile" type="button" onClick={handleLogout}>
              <span className="profile-monogram">{user.full_name?.trim()?.charAt(0)?.toUpperCase() || "P"}</span>
              <span className="profile-copy"><strong>{user.full_name}</strong><small>Player account · Log out</small></span>
              <span aria-hidden="true">↗</span>
            </button>
          ) : (
            <div className="sidebar-auth-links"><Link to="/login">Log in</Link><Link to="/register">Create account</Link></div>
          )}
        </div>
      </aside>
      <div className="app-main-column">
        <header className="app-topbar">
          <button className="mobile-menu-toggle" type="button" aria-label="Open navigation menu" onClick={() => setMenuOpen(true)}>☰</button>
          <p className="topbar-location">PLAYER PORTAL <span>/</span> <strong>CourtSide</strong></p>
          <div className="topbar-right">
            <span className="topbar-hours">Mon–Sun · 06:00–20:00</span>
            {user ? <span className="topbar-user">{user.full_name}</span> : <Link className="topbar-login" to="/login">Sign in <span aria-hidden="true">↗</span></Link>}
          </div>
        </header>
        {logoutError && <p className="global-error" role="alert">{logoutError}</p>}
        {children}
      </div>
    </div>
  );
}
