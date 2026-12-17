import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { registerStudent } from "../api.js";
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
  const [submitted, setSubmitted] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const currentYear = new Date().getFullYear();
  const validation = useMemo(
    () => validateRegistration(values, currentYear),
    [values, currentYear],
  );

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
    const result = validateRegistration(values, currentYear);
    setErrors(result.errors);
    setSubmitted(true);
    setFormError("");
    if (Object.keys(result.errors).length > 0) return;

    setSubmitting(true);
    try {
      await registerStudent({
        ...values,
        usn: result.normalizedUsn,
        email: result.email,
      });
      setFormError("");
      setValues(initialValues);
      setErrors({});
      setSubmitted(false);
      setFormError("Registration completed.");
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
          <p className="auth-intro">Enter your details to register.</p>
          <form onSubmit={handleSubmit} noValidate>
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
              <p
                className={submitted ? "form-message form-error" : "form-message form-success"}
                role={submitted ? "alert" : "status"}
              >
                {formError}
              </p>
            )}
            <button className="button auth-submit" type="submit" disabled={submitting}>
              {submitting ? "Creating account…" : "Create account"}
            </button>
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
