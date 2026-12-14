import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../auth.jsx";

const menu = [
  ["Home", "/"],
  ["Explore", "/#explore"],
  ["Court Booking", "/booking"],
  ["My Bookings", "/my-bookings"],
  ["Settings", "/settings"],
  ["About Us", "/about"],
];

export default function SiteShell({ children }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    if (!menuOpen) return undefined;
    function onKeyDown(event) {
      if (event.key === "Escape") setMenuOpen(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);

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

  return (
    <>
      <header className="site-header">
        <div className="header-start">
          <button
            className="menu-toggle"
            type="button"
            aria-label="Open navigation menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(true)}
          >
            <span />
            <span />
            <span />
          </button>
          <Link className="wordmark" to="/">CourtSide</Link>
        </div>
        <nav className="account-navigation" aria-label="Account navigation">
          {user ? (
            <>
              <Link className="profile-link" to="/settings">{user.full_name}</Link>
              <button className="text-button" type="button" onClick={handleLogout}>Log out</button>
            </>
          ) : (
            <>
              <Link className="text-link" to="/login">Log in</Link>
              <Link className="button button-small" to="/register">Register</Link>
            </>
          )}
        </nav>
      </header>
      {logoutError && <p className="global-error" role="alert">{logoutError}</p>}
      {menuOpen && (
        <div className="drawer-layer">
          <button
            className="drawer-backdrop"
            aria-label="Close navigation menu"
            type="button"
            onClick={() => setMenuOpen(false)}
          />
          <aside className="site-drawer" aria-label="Main navigation">
            <div className="drawer-heading">
              <Link className="wordmark" to="/" onClick={() => setMenuOpen(false)}>CourtSide</Link>
              <button
                className="drawer-close"
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMenuOpen(false)}
              >
                ×
              </button>
            </div>
            <nav>
              {menu.map(([label, path]) => (
                <Link
                  key={label}
                  to={path}
                  onClick={() => {
                    setMenuOpen(false);
                    if (path === "/#explore") {
                      window.setTimeout(
                        () => document.getElementById("explore")?.scrollIntoView({ behavior: "smooth" }),
                        0,
                      );
                    }
                  }}
                >
                  {label}
                </Link>
              ))}
            </nav>
            {user && (
              <button className="button drawer-logout" type="button" onClick={handleLogout}>
                Log out
              </button>
            )}
          </aside>
        </div>
      )}
      {children}
    </>
  );
}
