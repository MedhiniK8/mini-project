import { useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAdminAuth } from "../adminAuth.jsx";

export function AdminRegisterPage() {
  const { admin, register } = useAdminAuth();
  const navigate = useNavigate();
  const [values, setValues] = useState({
    full_name: "", email: "", mobile_number: "", password: "", confirm_password: "", registration_secret: "",
  });
  const [error, setError] = useState("");
  if (admin) return <Navigate to="/admin" replace />;
  function update(event) {
    setValues((current) => ({ ...current, [event.target.name]: event.target.value }));
  }
  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    if (!/^[6-9]\d{9}$/.test(values.mobile_number)) {
      setError("Mobile number must be a valid 10-digit Indian mobile number.");
      return;
    }
    if (values.password.length < 8 || values.password !== values.confirm_password) {
      setError("Password must contain at least 8 characters and match confirmation.");
      return;
    }
    try {
      await register({ ...values, email: values.email.trim().toLowerCase() });
      navigate("/admin", { replace: true });
    } catch (requestError) {
      setError(requestError.message);
    }
  }
  return (
    <main className="auth-page">
      <section className="auth-visual"><Link className="auth-brand" to="/">CourtSide</Link><div><p className="eyebrow">ADMINISTRATOR</p><h1>Create an<br />admin account.</h1></div></section>
      <section className="auth-form-panel"><div className="auth-form-content">
        <p className="eyebrow">ADMIN REGISTRATION</p><h2>Register</h2>
        <form onSubmit={handleSubmit}>
          {[
            ["full_name", "Full Name", "text"],
            ["email", "Email", "email"],
            ["mobile_number", "Mobile Number", "tel"],
            ["password", "Password", "password"],
            ["confirm_password", "Confirm Password", "password"],
            ["registration_secret", "Admin Registration Secret", "password"],
          ].map(([name, label, type]) => (
            <label className="form-field" key={name}><span>{label}</span><input name={name} type={type} value={values[name]} onChange={update} required /></label>
          ))}
          {error && <p className="form-message form-error" role="alert">{error}</p>}
          <button className="button auth-submit" type="submit">Create admin account</button>
        </form>
        <p className="auth-switch">Already have an account? <Link to="/login">Log in</Link></p>
      </div></section>
    </main>
  );
}
