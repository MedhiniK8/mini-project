import NotImplementedPage from "./NotImplementedPage.jsx";

export default function LoginPage({ notFound = false }) {
  return <NotImplementedPage title={notFound ? "Page not found" : "Log in"} />;
}
