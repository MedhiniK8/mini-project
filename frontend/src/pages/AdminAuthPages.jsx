import { useEffect, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { useAdminAuth } from "../adminAuth.jsx";

export function AdminRegisterPage() {
  const { admin, register, verifyRegistration, resendRegistration } = useAdminAuth();
  const navigate = useNavigate();
  const [values, setValues] = useState({
    full_name: "", email: "", mobile_number: "", password: "", confirm_password: "", registration_secret: "",
  });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [challengeId, setChallengeId] = useState("");
  const [otp, setOtp] = useState("");
  const [resendSeconds, setResendSeconds] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [resending, setResending] = useState(false);
  const [challengeEmail, setChallengeEmail] = useState("");
  useEffect(() => {
    if (!challengeId || resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => setResendSeconds((seconds) => seconds - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [challengeId, resendSeconds]);
  if (admin) return <Navigate to="/admin" replace />;
  function update(event) {
    setValues((current) => ({ ...current, [event.target.name]: event.target.value }));
  }
  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;
    setError("");
    setNotice("");
    if (!/^[6-9]\d{9}$/.test(values.mobile_number)) {
      setError("Mobile number must be a valid 10-digit Indian mobile number.");
      return;
    }
    if (values.password.length < 8 || values.password !== values.confirm_password) {
      setError("Password must contain at least 8 characters and match confirmation.");
      return;
    }
    setSubmitting(true);
    try {
      const result = await register({ ...values, email: values.email.trim().toLowerCase() });
      setChallengeId(result.challenge_id);
      setChallengeEmail(values.email.trim().toLowerCase());
      setResendSeconds(result.resend_after_seconds ?? 60);
      setOtp("");
      setValues((current) => ({ ...current, password: "", confirm_password: "", registration_secret: "" }));
      setNotice("If this registration can be completed, a verification code will be sent to the email address. Enter it below to finish registration.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSubmitting(false);
    }
  }
  async function handleVerify(event) {
    event.preventDefault();
    if (otp.length !== 6 || submitting) return;
    setError("");
    setNotice("");
    setSubmitting(true);
    try {
      await verifyRegistration(challengeId, otp);
      navigate("/admin", { replace: true });
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSubmitting(false);
    }
  }
  async function handleResend() {
    if (!challengeId || resendSeconds > 0 || resending) return;
    setError("");
    setNotice("");
    setResending(true);
    try {
      const result = await resendRegistration(challengeId);
      setResendSeconds(result.resend_after_seconds ?? 60);
      setOtp("");
      setNotice("If this registration can be completed, a new verification code will be sent. The previous code may no longer be valid.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setResending(false);
    }
  }
  return (
    <main className="auth-page">
      <section className="auth-visual"><Link className="auth-brand" to="/">CourtSide</Link><div><p className="eyebrow">ADMINISTRATOR</p><h1>Create an<br />admin account.</h1></div></section>
      <section className="auth-form-panel"><div className="auth-form-content">
        <p className="eyebrow">ADMIN REGISTRATION</p><h2>{challengeId ? "Verify your email" : "Register"}</h2>
        <form onSubmit={challengeId ? handleVerify : handleSubmit}>
          {!challengeId ? <>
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
          </> : <>
            <p className="auth-intro">If this registration can be completed, a six-digit code will be sent to <strong>{challengeEmail}</strong>. It expires in 5 minutes.</p>
            <label className="form-field"><span>Email verification code</span><input name="otp" type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={otp} onChange={(event) => setOtp(event.target.value.replace(/\D/g, "").slice(0, 6))} required /></label>
          </>}
          {error && <p className="form-message form-error" role="alert">{error}</p>}
          {notice && <p className="form-message form-success" role="status">{notice}</p>}
          {!challengeId ? (
            <button className="button auth-submit" type="submit" disabled={submitting}>{submitting ? "Sending code…" : "Continue with email verification"}</button>
          ) : <>
            <button className="button auth-submit" type="submit" disabled={submitting || otp.length !== 6}>{submitting ? "Verifying…" : "Verify email and create admin account"}</button>
            <button className="button" type="button" onClick={handleResend} disabled={resending || resendSeconds > 0}>{resending ? "Sending…" : resendSeconds > 0 ? `Resend code in ${resendSeconds}s` : "Resend code"}</button>
          </>}
        </form>
        <p className="auth-switch">Already have an account? <Link to="/login">Log in</Link></p>
      </div></section>
    </main>
  );
}
