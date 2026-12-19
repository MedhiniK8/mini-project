import { useCallback, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, useLocation, useNavigate } from "react-router-dom";
import { useAdminAuth } from "../adminAuth.jsx";

export function ProtectedAdminRoute({ children }) {
  const { admin, loading } = useAdminAuth();
  const location = useLocation();
  if (loading) return <main className="page-loading" role="status">Restoring administrator session…</main>;
  if (!admin) {
    return (
      <Navigate
        to="/login"
        replace
        state={{ from: `${location.pathname}${location.search}` }}
      />
    );
  }
  return children;
}

export default function AdminLayout({ children }) {
  const { admin, logout } = useAdminAuth();
  const navigate = useNavigate();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [logoutError, setLogoutError] = useState("");
  const menuButtonRef = useRef(null);
  const sidebarRef = useRef(null);
  const menu = [
    ["Home", "/admin"],
    ["Announcements", "/admin/announcements"],
    ["View Announcements", "/announcements"],
    ["Bookings", "/admin/bookings"],
    ["Block Out", "/admin/blockouts"],
    ["Sports", "/admin/sports"],
    ["Courts", "/admin/courts"],
    ["Equipment", "/admin/equipment"],
  ];

  const closeSidebar = useCallback(() => {
    setSidebarOpen(false);
    menuButtonRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!sidebarOpen) return undefined;
    sidebarRef.current?.querySelector("nav a")?.focus();
    function handleKeyDown(event) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSidebar();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [sidebarOpen, closeSidebar]);

  function closeSidebarOnOutsideClick(event) {
    if (
      sidebarOpen
      && !sidebarRef.current?.contains(event.target)
      && !menuButtonRef.current?.contains(event.target)
    ) {
      closeSidebar();
    }
  }

  async function handleLogout() {
    setLogoutError("");
    try {
      await logout();
      navigate("/login");
    } catch (error) {
      setLogoutError(
        error instanceof Error ? error.message : "Could not log out. Please try again.",
      );
    }
  }
  return (
    <div className="admin-shell" onClick={closeSidebarOnOutsideClick}>
      {sidebarOpen && (
        <button
          className="admin-sidebar-backdrop"
          type="button"
          aria-label="Close navigation overlay"
        />
      )}
      <aside
        ref={sidebarRef}
        id="admin-sidebar"
        className={`admin-sidebar${sidebarOpen ? " admin-sidebar-open" : ""}`}
        aria-hidden={!sidebarOpen}
        inert={!sidebarOpen}
      >
        <Link className="admin-brand" to="/admin" onClick={closeSidebar}>
          <span className="brand-symbol" aria-hidden="true">C</span>
          <span className="admin-brand-copy">Court<span>Side</span><small>ADMIN</small></span>
        </Link>
        <nav aria-label="Admin navigation">
          {menu.map(([label, path]) => (
            <NavLink
              key={path}
              to={path}
              end={path === "/admin"}
              className={({ isActive }) => isActive ? "admin-nav-link active" : "admin-nav-link"}
              onClick={closeSidebar}
            >
              {label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <section className="admin-main">
        {logoutError && <p className="global-error" role="alert">{logoutError}</p>}
        <header className="admin-header">
          <div className="admin-header-start">
            <button
              ref={menuButtonRef}
              className="admin-menu-toggle"
              type="button"
              aria-label={sidebarOpen ? "Close admin navigation" : "Open admin navigation"}
              aria-expanded={sidebarOpen}
              aria-controls="admin-sidebar"
              onClick={() => setSidebarOpen((open) => !open)}
            >
              <span aria-hidden="true"><i /><i /><i /></span>
            </button>
            <Link className="admin-header-brand" to="/admin" onClick={closeSidebar}>
              <span className="brand-symbol" aria-hidden="true">C</span>
              <span>Court<span>Side</span></span>
            </Link>
            <div className="admin-header-identity">
              <p className="eyebrow">ADMINISTRATION</p>
              <strong>{admin?.full_name}</strong>
            </div>
          </div>
          <button className="button button-outline" type="button" onClick={handleLogout}>Log out</button>
        </header>
        <main className="admin-content">{children}</main>
      </section>
    </div>
  );
}
