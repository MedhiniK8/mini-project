import { useState } from "react";
import { apiRequest } from "../api.js";
import { useAuth } from "../auth.jsx";
import SiteShell from "../components/SiteShell.jsx";

export default function SettingsPage() {
  const { user, csrfToken, restore } = useAuth();
  const [profile, setProfile] = useState({
    full_name: user?.full_name || "",
    mobile_number: user?.mobile_number || "",
  });
  const [passwords, setPasswords] = useState({
    current_password: "",
    new_password: "",
    confirm_password: "",
  });
  const [profileMessage, setProfileMessage] = useState("");
  const [passwordMessage, setPasswordMessage] = useState("");
  const [profileError, setProfileError] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [savingProfile, setSavingProfile] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);

  async function saveProfile(event) {
    event.preventDefault();
    setSavingProfile(true);
    setProfileMessage("");
    setProfileError("");
    try {
      await apiRequest("/api/auth/profile", {
        method: "PUT",
        body: profile,
        csrfToken,
      });
      await restore();
      setProfileMessage("Profile updated.");
    } catch (error) {
      setProfileError(error.message);
    } finally {
      setSavingProfile(false);
    }
  }

  async function savePassword(event) {
    event.preventDefault();
    setSavingPassword(true);
    setPasswordMessage("");
    setPasswordError("");
    try {
      await apiRequest("/api/auth/password", {
        method: "POST",
        body: passwords,
        csrfToken,
      });
      setPasswords({ current_password: "", new_password: "", confirm_password: "" });
      setPasswordMessage("Password changed. Other active sessions have been signed out.");
    } catch (error) {
      setPasswordError(error.message);
    } finally {
      setSavingPassword(false);
    }
  }

  return (
    <SiteShell>
      <main className="content-page settings-page">
        <p className="eyebrow">ACCOUNT</p>
        <h1>Settings</h1>
        <section className="settings-section">
          <h2>Profile</h2>
          <form onSubmit={saveProfile}>
            <label className="form-field">
              <span>Full Name</span>
              <input
                value={profile.full_name}
                onChange={(event) => setProfile({ ...profile, full_name: event.target.value })}
                required
                minLength={2}
                maxLength={100}
              />
            </label>
            <label className="form-field">
              <span>Mobile Number</span>
              <input
                type="tel"
                value={profile.mobile_number}
                onChange={(event) => setProfile({ ...profile, mobile_number: event.target.value })}
                required
                pattern="[6-9][0-9]{9}"
              />
            </label>
            <label className="form-field">
              <span>Email <span className="field-note">Derived from your USN</span></span>
              <input value={user?.email || ""} readOnly />
            </label>
            <label className="form-field">
              <span>USN</span>
              <input value={user?.usn || ""} readOnly />
            </label>
            <label className="form-field">
              <span>Branch</span>
              <input value={user?.branch || ""} readOnly />
            </label>
            {profileError && <p className="form-message form-error" role="alert">{profileError}</p>}
            {profileMessage && <p className="form-message form-success" role="status">{profileMessage}</p>}
            <button className="button" disabled={savingProfile}>
              {savingProfile ? "Saving…" : "Save Profile"}
            </button>
          </form>
        </section>
        <section className="settings-section">
          <h2>Change Password</h2>
          <form onSubmit={savePassword}>
            {[
              ["current_password", "Current Password", "current-password"],
              ["new_password", "New Password", "new-password"],
              ["confirm_password", "Confirm New Password", "new-password"],
            ].map(([name, label, autoComplete]) => (
              <label className="form-field" key={name}>
                <span>{label}</span>
                <input
                  type="password"
                  autoComplete={autoComplete}
                  minLength={name === "current_password" ? undefined : 8}
                  value={passwords[name]}
                  onChange={(event) => setPasswords({ ...passwords, [name]: event.target.value })}
                  required
                />
              </label>
            ))}
            {passwordError && <p className="form-message form-error" role="alert">{passwordError}</p>}
            {passwordMessage && <p className="form-message form-success" role="status">{passwordMessage}</p>}
            <button className="button" disabled={savingPassword}>
              {savingPassword ? "Changing…" : "Change Password"}
            </button>
          </form>
        </section>
      </main>
    </SiteShell>
  );
}
