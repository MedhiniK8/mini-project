import { Link } from "react-router-dom";

export default function NotImplementedPage({ title }) {
  return (
    <main className="placeholder-page">
      <Link className="wordmark" to="/">CourtSide</Link>
      <p className="eyebrow">PLANNED — NOT IMPLEMENTED</p>
      <h1>{title}</h1>
      <p>This page is part of the planned student workflow. Its functionality is not implemented yet.</p>
    </main>
  );
}
