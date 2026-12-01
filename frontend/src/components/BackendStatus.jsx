import { useEffect, useState } from "react";
import { getHealth } from "../api.js";

export default function BackendStatus() {
  const [status, setStatus] = useState("Checking backend status…");

  useEffect(() => {
    let active = true;
    getHealth()
      .then((health) => {
        if (active) {
          setStatus(
            health.status === "ok"
              ? "Backend is responding."
              : "Backend health response was unexpected.",
          );
        }
      })
      .catch(() => {
        if (active) setStatus("Backend is unavailable.");
      });
    return () => {
      active = false;
    };
  }, []);

  return <p className="backend-status" role="status">{status}</p>;
}
