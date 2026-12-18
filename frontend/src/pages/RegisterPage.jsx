import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { registerStudent, resendStudentRegistration, verifyStudentRegistration } from "../api.js";
import { BRANCH_CODES, validateRegistration } from "../registrationValidation.js";

const initialValues = {
  full_name: "",
  usn: "",
  branch: "",
  mobile_number: "",
  password: "",
  confirm_password: "",
};

export default function RegisterPage() {
  const [values, setValues] = useState(initialValues);
  const [errors, setErrors] = useState({});
  const [formError, setFormError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [resending, setResending] = useState(false);
  const [challengeId, setChallengeId] = useState("");
  const [challengeEmail, setChallengeEmail] = useState("");
  const [otp, setOtp] = useState("");
  const [resendSeconds, setResendSeconds] = useState(0);
  const currentYear = new Date().getFullYear();
  const validation = useMemo(
    () => validateRegistration(values, currentYear),
    [values, currentYear],
  );

  useEffect(() => {
    if (!challengeId || resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => setResendSeconds((seconds) => seconds - 1), 1000);
    return () => window.clearTimeout(timer);
  }, [challengeId, resendSeconds]);

  function updateField(event) {
    const { name, value } = event.target;
    setValues((current) => ({ ...current, [name]: value }));
    setFormError("");
    if (submitted) {
      setErrors(validateRegistration({ ...values, [name]: value }, currentYear).errors);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;
    const result = validateRegistration(values, currentYear);
    setErrors(result.errors);
    setSubmitted(true);
    setFormError("");
    if (Object.keys(result.errors).length > 0) return;

    setSubmitting(true);
    try {
      const challenge = await registerStudent({
        ...values,
        usn: result.normalizedUsn,
        email: result.email,
      });
      setChallengeId(challenge.challenge_id);
      setChallengeEmail(result.email);
      setValues(initialValues);
      setOtp("");
      setResendSeconds(challenge.resend_after_seconds ?? 60);
      setSubmitted(false);
      setFormError("");
      setNotice("If this registration can be completed, a verification code will be sent to the email address. Enter it below to finish registration.");
    } catch (error) {
      if (Array.isArray(error.detail)) {
        const backendErrors = {};
        const generalErrors = [];
        for (const issue of error.detail) {
          let field = issue.loc?.at(-1);
          if (field === "body") {
            if (/branch/i.test(issue.msg)) field = "branch";
            else if (/usn|year|serial|admission/i.test(issue.msg)) field = "usn";
            else if (/confirmation|match/i.test(issue.msg)) field = "confirm_password";
          }
          if (
            ["full_name", "usn", "branch", "mobile_number", "password", "confirm_password"].includes(field)
          ) {
            backendErrors[field] = issue.msg;
          } else {
            generalErrors.push(issue.msg);
          }
        }
        setErrors(backendErrors);
        setFormError(generalErrors.join(" "));
      } else {
        setFormError(error.message);
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerify(event) {
    event.preventDefault();
    if (otp.length !== 6 || verifying) return;
    setVerifying(true);
    setFormError("");
    setNotice("");
    try {
      await verifyStudentRegistration(challengeId, otp);
      setValues(initialValues);
      setChallengeId("");
      setChallengeEmail("");
      setOtp("");
      setResendSeconds(0);
      setErrors({});
      setSubmitted(false);
      setFormError("Registration completed. You can now log in.");
    } catch (error) {
      setFormError(error.message);
    } finally {
      setVerifying(false);
    }
  }

  async function handleResend() {
    if (!challengeId || resendSeconds > 0 || resending) return;
    setResending(true);
    setFormError("");
    setNotice("");
    try {
      const result = await resendStudentRegistration(challengeId);
      setResendSeconds(result.resend_after_seconds ?? 60);
      setOtp("");
      setNotice("If this registration can be completed, a new verification code will be sent. The previous code may no longer be valid.");
    } catch (error) {
      setFormError(error.message);
    } finally {
      setResending(false);
    }
  }

  const fields = [
    { name: "full_name", label: "Full Name", autoComplete: "name" },
    { name: "usn", label: "USN", autoComplete: "username", autoCapitalize: "none" },
    { name: "mobile_number", label: "Mobile Number", type: "tel", autoComplete: "tel" },
    { name: "password", label: "Password", type: "password", autoComplete: "new-password" },
    {
      name: "confirm_password",
      label: "Confirm Password",
      type: "password",
      autoComplete: "new-password",
    },
  ];

  return (
    <main className="auth-page">
      <header className="auth-header"><Link className="auth-brand" to="/">Court<span>Side</span></Link><span>PLAYER PORTAL</span></header>
      <section className="auth-visual" aria-label="Sports booking"><div>
          <p className="eyebrow">SPORTS VENUE &amp; EQUIPMENT BOOKING</p>
          <h1>Make time<br />for the game.</h1>
          <p>Create your player account to explore configured sports and book an available interval.</p>
        </div><span className="auth-court-mark" aria-hidden="true">PLAY <i /> MORE</span>
      </section>
      <section className="auth-form-panel">
        <div className="auth-form-content">
          <p className="eyebrow">STUDENT ACCOUNT</p>
          <h2>Create your account</h2>
          <p className="auth-intro">{challengeId ? "Verify your email to finish registration." : "Enter your details to register."}</p>
          <form onSubmit={challengeId ? handleVerify : handleSubmit} noValidate>
            {!challengeId ? <>
            {fields.slice(0, 2).map((field) => (
              <FormField
                key={field.name}
                {...field}
                value={values[field.name]}
                error={errors[field.name]}
                onChange={updateField}
              />
            ))}

            <label className="form-field">
              <span>Email <span className="field-note">(generated from USN)</span></span>
              <input
                type="email"
                name="email"
                value={validation.email}
                readOnly
                aria-label="Generated email address"
                placeholder="Enter a valid USN to generate your email"
              />
            </label>

            <label className="form-field">
              <span>Branch</span>
              <select
                name="branch"
                value={values.branch}
                onChange={updateField}
                aria-invalid={Boolean(errors.branch)}
                aria-describedby={errors.branch ? "branch-error" : undefined}
                required
              >
                <option value="">Select your branch</option>
                {BRANCH_CODES.map((branch) => (
                  <option value={branch} key={branch}>{branch}</option>
                ))}
              </select>
              {errors.branch && <span className="field-error" id="branch-error">{errors.branch}</span>}
            </label>

            {fields.slice(2).map((field) => (
              <FormField
                key={field.name}
                {...field}
                value={values[field.name]}
                error={errors[field.name]}
                onChange={updateField}
              />
            ))}

            {formError && (
              <p className={submitted ? "form-message form-error" : "form-message form-success"} role={submitted ? "alert" : "status"}>
                {formError}
              </p>
            )}
            {notice && <p className="form-message form-success" role="status">{notice}</p>}
            <button className="button auth-submit" type="submit" disabled={submitting}>
              {submitting ? "Sending code…" : "Continue with email verification"}
            </button>
            </> : <>
              <p className="auth-intro">Enter the six-digit code sent to <strong>{challengeEmail}</strong>. It expires in 5 minutes.</p>
              <label className="form-field">
                <span>Email verification code</span>
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  name="otp"
                  value={otp}
                  onChange={(event) => setOtp(event.target.value.replace(/\D/g, "").slice(0, 6))}
                  maxLength={6}
                  pattern="[0-9]{6}"
                  required
                />
              </label>
              {formError && <p className="form-message form-error" role="alert">{formError}</p>}
              {notice && <p className="form-message form-success" role="status">{notice}</p>}
              <button className="button auth-submit" type="submit" disabled={verifying || otp.length !== 6}>
                {verifying ? "Verifying…" : "Verify email and register"}
              </button>
              <button className="button" type="button" onClick={handleResend} disabled={resending || resendSeconds > 0}>
                {resending ? "Sending…" : resendSeconds > 0 ? `Resend code in ${resendSeconds}s` : "Resend code"}
              </button>
            </>}
          </form>
          <p className="auth-switch">
            Already registered? <Link to="/login">Log in</Link>
          </p>
        </div>
      </section>
    </main>
  );
}

function FormField({
  name,
  label,
  type = "text",
  autoComplete,
  autoCapitalize,
  value,
  error,
  onChange,
}) {
  const errorId = `${name}-error`;
  return (
    <label className="form-field">
      <span>{label}</span>
      <input
        name={name}
        type={type}
        value={value}
        onChange={onChange}
        autoComplete={autoComplete}
        autoCapitalize={autoCapitalize}
        aria-invalid={Boolean(error)}
        aria-describedby={error ? errorId : undefined}
        required
      />
      {error && <span className="field-error" id={errorId}>{error}</span>}
    </label>
  );
}
