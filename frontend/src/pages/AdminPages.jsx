import { useEffect, useState } from "react";
import { apiRequest } from "../api.js";
import { useAdminAuth } from "../adminAuth.jsx";
import AdminLayout from "../components/AdminLayout.jsx";

function useAdminData(path) {
  const [data, setData] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const reload = async () => {
    setLoading(true);
    setError("");
    try {
      setData(await apiRequest(path));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => { reload(); }, [path]);
  return { data, loading, error, reload };
}

function PageFrame({ title, loading, error, children }) {
  return (
    <section>
      <p className="eyebrow">ADMINISTRATION</p>
      <h1>{title}</h1>
      {loading && <p role="status">Loading…</p>}
      {error && <p className="form-message form-error" role="alert">{error}</p>}
      {!loading && !error && children}
    </section>
  );
}

function formatBookingTime(value, timeZone) {
  const displayZone = timeZone || "Asia/Kolkata";
  try {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: displayZone,
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  } catch {
    return new Intl.DateTimeFormat(undefined, {
      timeZone: "Asia/Kolkata",
      dateStyle: "medium",
      timeStyle: "short",
    }).format(new Date(value));
  }
}

function toLocalDateTimeInput(value) {
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

export function AdminHomePage() {
  const [stats, setStats] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    apiRequest("/api/admin/dashboard").then(setStats).catch((requestError) => setError(requestError.message));
  }, []);
  return (
    <AdminLayout>
      <PageFrame title="Admin Home" loading={!stats && !error} error={error}>
        {stats && (
          <div className="admin-stat-grid">
            {[
              ["Students", stats.total_students],
              ["Admins", stats.total_admins],
              ["Sports", stats.total_sports],
              ["Courts", stats.total_courts],
              ["Equipment items", stats.total_equipment],
              ["Upcoming bookings", stats.upcoming_bookings],
              ["Active announcements", stats.active_announcements],
              ["Active blockouts", stats.active_blockouts],
            ].map(([label, value]) => (
              <article className="admin-stat-card" key={label}><span>{label}</span><strong>{value}</strong></article>
            ))}
          </div>
        )}
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminAnnouncementsPage() {
  const { csrfToken } = useAdminAuth();
  const { data, loading, error, reload } = useAdminData("/api/admin/announcements");
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [editingId, setEditingId] = useState("");
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");
  async function create(event) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    try {
      await apiRequest(editingId ? `/api/admin/announcements/${editingId}` : "/api/admin/announcements", {
        method: editingId ? "PUT" : "POST",
        body: { title, content, start_at: new Date(startAt).toISOString(), end_at: new Date(endAt).toISOString() },
        csrfToken,
      });
      setContent("");
      setTitle("");
      setStartAt("");
      setEndAt("");
      setEditingId("");
      await reload();
      setFormSuccess(editingId ? "Announcement updated." : "Announcement created.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function remove(id) {
    if (!window.confirm("Delete this announcement?")) return;
    setFormError("");
    setFormSuccess("");
    try {
      await apiRequest(`/api/admin/announcements/${id}`, { method: "DELETE", csrfToken });
      await reload();
      setFormSuccess("Announcement deleted.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  function edit(item) {
    setEditingId(item.announcement_id);
    setTitle(item.title || "");
    setContent(item.content);
    setStartAt(toLocalDateTimeInput(item.start_at));
    setEndAt(toLocalDateTimeInput(item.end_at));
    setFormError("");
  }
  return (
    <AdminLayout>
      <PageFrame title="Announcements" loading={loading} error={error}>
        <form className="admin-form" onSubmit={create}>
          <label className="form-field"><span>Title (optional)</span><input value={title} maxLength={180} onChange={(event) => setTitle(event.target.value)} /></label>
          <label className="form-field"><span>Announcement</span><textarea value={content} onChange={(event) => setContent(event.target.value)} required /></label>
          <label className="form-field"><span>Start</span><input type="datetime-local" value={startAt} onChange={(event) => setStartAt(event.target.value)} required /></label>
          <label className="form-field"><span>End</span><input type="datetime-local" value={endAt} onChange={(event) => setEndAt(event.target.value)} required /></label>
          {formError && <p className="form-message form-error" role="alert">{formError}</p>}
          {formSuccess && <p className="form-message form-success" role="status">{formSuccess}</p>}
          <div className="form-actions">
            <button className="button" type="submit">{editingId ? "Save announcement" : "Create announcement"}</button>
            {editingId && <button className="text-button" type="button" onClick={() => { setEditingId(""); setTitle(""); setContent(""); setStartAt(""); setEndAt(""); }}>Cancel edit</button>}
          </div>
        </form>
        <div className="admin-table-wrap">
          <table className="admin-table"><thead><tr><th>Title</th><th>Content</th><th>Start</th><th>End</th><th>Status</th><th></th></tr></thead>
            <tbody>{data.map((item) => <tr key={item.announcement_id}>
              <td>{item.title || "—"}</td><td>{item.content}</td><td>{new Date(item.start_at).toLocaleString()}</td><td>{new Date(item.end_at).toLocaleString()}</td><td>{item.status}</td>
              <td><button className="text-button" type="button" onClick={() => edit(item)}>Edit</button> <button className="text-button" type="button" onClick={() => remove(item.announcement_id)}>Delete</button></td>
            </tr>)}</tbody>
          </table>
          {data.length === 0 && <p className="empty-state">No announcements.</p>}
        </div>
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminBookingsPage() {
  const [filters, setFilters] = useState({ date: "", sport_id: "", court_id: "", status: "" });
  const [sports, setSports] = useState([]);
  const [courts, setCourts] = useState([]);
  const [filterError, setFilterError] = useState("");
  const query = new URLSearchParams(
    Object.entries(filters).filter(([, value]) => value),
  ).toString();
  const { data, loading, error } = useAdminData(`/api/admin/bookings${query ? `?${query}` : ""}`);
  useEffect(() => {
    Promise.all([apiRequest("/api/admin/sports"), apiRequest("/api/admin/courts")])
      .then(([sportsResponse, courtsResponse]) => {
        setSports(sportsResponse);
        setCourts(courtsResponse);
        setFilterError("");
      })
      .catch((requestError) => setFilterError(requestError.message));
  }, []);
  return (
    <AdminLayout>
      <PageFrame title="Bookings" loading={loading} error={error}>
        {filterError && <p className="form-message form-error" role="alert">{filterError}</p>}
        <form className="admin-form admin-filter-form" onSubmit={(event) => event.preventDefault()}>
          <label className="form-field"><span>Date (Asia/Kolkata)</span><input type="date" value={filters.date} onChange={(event) => setFilters({ ...filters, date: event.target.value })} /></label>
          <label className="form-field"><span>Sport</span><select value={filters.sport_id} onChange={(event) => setFilters({ ...filters, sport_id: event.target.value })}><option value="">All sports</option>{sports.map((sport) => <option value={sport.sport_id} key={sport.sport_id}>{sport.name}</option>)}</select></label>
          <label className="form-field"><span>Court</span><select value={filters.court_id} onChange={(event) => setFilters({ ...filters, court_id: event.target.value })}><option value="">All courts</option>{courts.map((court) => <option value={court.court_id} key={court.court_id}>{court.sport} — {court.court_name}</option>)}</select></label>
          <label className="form-field"><span>Status</span><select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}><option value="">All statuses</option><option value="confirmed">Confirmed</option><option value="cancelled">Cancelled</option></select></label>
          <button className="text-button" type="button" onClick={() => setFilters({ date: "", sport_id: "", court_id: "", status: "" })}>Clear filters</button>
        </form>
        <div className="admin-table-wrap"><table className="admin-table"><thead><tr><th>Reference</th><th>Student</th><th>USN</th><th>Sport</th><th>Court</th><th>Start</th><th>End</th><th>Status</th></tr></thead>
          <tbody>{data.map((item) => <tr key={item.booking_id}><td>{item.reference}</td><td>{item.student_name}</td><td>{item.student_usn}</td><td>{item.sport}</td><td>{item.court}</td><td>{formatBookingTime(item.start, item.timezone)} ({item.timezone})</td><td>{formatBookingTime(item.end, item.timezone)} ({item.timezone})</td><td>{item.status}</td></tr>)}</tbody>
        </table>{data.length === 0 && <p className="empty-state">No bookings in the seven-calendar-day window.</p>}</div>
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminBlockoutsPage() {
  const { csrfToken } = useAdminAuth();
  const { data, loading, error, reload } = useAdminData("/api/admin/blockouts");
  const [sports, setSports] = useState([]);
  const [courts, setCourts] = useState([]);
  const [sportsLoading, setSportsLoading] = useState(true);
  const [courtsLoading, setCourtsLoading] = useState(false);
  const [sportId, setSportId] = useState("");
  const [courtId, setCourtId] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [reason, setReason] = useState("");
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");
  const [creating, setCreating] = useState(false);
  const [cancellingId, setCancellingId] = useState("");
  useEffect(() => {
    let active = true;
    apiRequest("/api/admin/sports")
      .then((items) => { if (active) setSports(items); })
      .catch((requestError) => { if (active) setFormError(requestError.message); })
      .finally(() => { if (active) setSportsLoading(false); });
    return () => { active = false; };
  }, []);
  useEffect(() => {
    let active = true;
    setCourts([]);
    setCourtId("");
    if (!sportId) {
      setCourtsLoading(false);
      return () => { active = false; };
    }
    setCourtsLoading(true);
    apiRequest("/api/admin/courts")
      .then((items) => {
        if (active) setCourts(items.filter((item) => item.sport_id === sportId && item.active));
      })
      .catch((requestError) => { if (active) setFormError(requestError.message); })
      .finally(() => { if (active) setCourtsLoading(false); });
    return () => { active = false; };
  }, [sportId]);
  async function create(event) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const startTime = new Date(start).getTime();
    const endTime = new Date(end).getTime();
    if (!Number.isFinite(startTime) || !Number.isFinite(endTime) || endTime <= startTime) {
      setFormError("End time must be later than start time.");
      return;
    }
    setCreating(true);
    try {
      await apiRequest("/api/admin/blockouts", {
        method: "POST",
        body: { sport_id: sportId, court_id: courtId, start: new Date(start).toISOString(), end: new Date(end).toISOString(), reason: reason || null },
        csrfToken,
      });
      await reload();
      setStart("");
      setEnd("");
      setReason("");
      setFormSuccess("Blockout created.");
    } catch (requestError) {
      setFormError(requestError.message);
    } finally {
      setCreating(false);
    }
  }
  async function cancel(id) {
    if (!window.confirm("Cancel this blockout?")) return;
    setFormError("");
    setFormSuccess("");
    setCancellingId(id);
    try {
      await apiRequest(`/api/admin/blockouts/${id}/cancel`, { method: "POST", csrfToken });
      await reload();
      setFormSuccess("Blockout cancelled.");
    } catch (requestError) {
      setFormError(requestError.message);
    } finally {
      setCancellingId("");
    }
  }
  return (
    <AdminLayout>
      <PageFrame title="Block Out" loading={loading} error={error}>
        <form className="admin-form" onSubmit={create}>
          <label className="form-field"><span>Sport</span><select value={sportId} onChange={(event) => setSportId(event.target.value)} disabled={sportsLoading} required><option value="">{sportsLoading ? "Loading sports…" : "Select sport"}</option>{sports.map((sport) => <option value={sport.sport_id} key={sport.sport_id}>{sport.name}</option>)}</select></label>
          <label className="form-field"><span>Court</span><select value={courtId} onChange={(event) => setCourtId(event.target.value)} disabled={!sportId || courtsLoading || !courts.length} required><option value="">{courtsLoading ? "Loading courts…" : sportId ? "Select court" : "Select sport first"}</option>{courts.map((court) => <option value={court.court_id} key={court.court_id}>Court {court.court_number}</option>)}</select></label>
          <label className="form-field"><span>Start</span><input type="datetime-local" value={start} onChange={(event) => setStart(event.target.value)} required /></label>
          <label className="form-field"><span>End</span><input type="datetime-local" value={end} min={start || undefined} onChange={(event) => setEnd(event.target.value)} required /></label>
          <label className="form-field"><span>Reason</span><input value={reason} onChange={(event) => setReason(event.target.value)} maxLength={500} /></label>
          {sportId && !courtsLoading && !courts.length && !formError && <p className="empty-state">No active courts are configured for this sport.</p>}
          {formError && <p className="form-message form-error" role="alert">{formError}</p>}
          {formSuccess && <p className="form-message form-success" role="status">{formSuccess}</p>}
          <button className="button" type="submit" disabled={creating || sportsLoading || courtsLoading}>{creating ? "Creating…" : "Create blockout"}</button>
        </form>
        <div className="admin-table-wrap"><table className="admin-table"><thead><tr><th>Sport</th><th>Court</th><th>Start</th><th>End</th><th>Status</th><th>Reason</th><th></th></tr></thead>
          <tbody>{data.map((item) => <tr key={item.blockout_id}><td>{item.sport}</td><td>{item.court}</td><td>{new Date(item.start).toLocaleString()}</td><td>{new Date(item.end).toLocaleString()}</td><td>{item.status}</td><td>{item.reason || "—"}</td><td>{item.status === "active" && <button className="text-button" type="button" disabled={Boolean(cancellingId)} onClick={() => cancel(item.blockout_id)}>{cancellingId === item.blockout_id ? "Cancelling…" : "Cancel"}</button>}</td></tr>)}</tbody>
        </table>{data.length === 0 && <p className="empty-state">No blockouts.</p>}</div>
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminSportsPage() {
  const { data, loading, error, reload } = useAdminData("/api/admin/sports");
  const { csrfToken } = useAdminAuth();
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");
  async function saveLimits(event, sportId) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest(`/api/admin/sports/${sportId}/player-limits`, {
        method: "PUT",
        body: { min_players: Number(form.get("min_players")), max_players: Number(form.get("max_players")) },
        csrfToken,
      });
      await reload();
      setFormSuccess("Player limits updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  return (
    <AdminLayout>
      <PageFrame title="Sports" loading={loading} error={error}>
        {formError && <p className="form-message form-error" role="alert">{formError}</p>}
        {formSuccess && <p className="form-message form-success" role="status">{formSuccess}</p>}
        <div className="admin-card-grid">{data.map((sport) => <article className="admin-resource-card" key={sport.sport_id}>
          <h2>{sport.name}</h2><p>{sport.description}</p><p><strong>Courts:</strong> {sport.courts.length}</p>
          <form className="admin-form" onSubmit={(event) => saveLimits(event, sport.sport_id)}>
            <label className="form-field"><span>Minimum players</span><input name="min_players" type="number" min="1" defaultValue={sport.min_players ?? ""} required /></label>
            <label className="form-field"><span>Maximum players</span><input name="max_players" type="number" min="1" defaultValue={sport.max_players ?? ""} required /></label>
            <button className="button" type="submit">Save player limits</button>
          </form>
        </article>)}</div>
        {!data.length && !loading && <p className="empty-state">No sports are currently configured.</p>}
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminCourtsPage() {
  const { data, loading, error, reload } = useAdminData("/api/admin/courts");
  const { csrfToken } = useAdminAuth();
  const [sports, setSports] = useState([]);
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");
  useEffect(() => {
    apiRequest("/api/admin/sports").then(setSports).catch((requestError) => setFormError(requestError.message));
  }, []);
  function collectHours(form) {
    return Array.from({ length: 7 }, (_, weekday) => ({
      weekday,
      opens_at: form.get(`opens_${weekday}`),
      closes_at: form.get(`closes_${weekday}`),
    })).filter((hour) => form.get(`enabled_${hour.weekday}`) === "on");
  }
  async function createCourt(event) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      const operatingHours = collectHours(form);
      if (!operatingHours.length) {
        setFormError("Select at least one operating day.");
        return;
      }
      await apiRequest("/api/admin/courts", {
        method: "POST",
        body: {
          sport_id: form.get("sport_id"),
          court_number: form.get("court_number"),
          court_name: form.get("court_name"),
          capacity: Number(form.get("capacity")),
          timezone: form.get("timezone"),
          active: form.get("active") === "true",
          operating_hours: operatingHours,
        },
        csrfToken,
      });
      formElement.reset();
      await reload();
      setFormSuccess("Court created.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function updateCapacity(event, courtId) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const capacity = Number(new FormData(event.currentTarget).get("capacity"));
    try {
      await apiRequest(`/api/admin/courts/${courtId}/capacity`, { method: "PUT", body: { capacity }, csrfToken });
      await reload();
      setFormSuccess("Court capacity updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function toggleCourt(court) {
    setFormError("");
    setFormSuccess("");
    try {
      await apiRequest(`/api/admin/courts/${court.court_id}/active`, {
        method: "PUT",
        body: { active: !court.active },
        csrfToken,
      });
      await reload();
      setFormSuccess("Court status updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function updateTimezone(event, courtId) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const timezone = new FormData(event.currentTarget).get("timezone");
    try {
      await apiRequest(`/api/admin/courts/${courtId}/timezone`, {
        method: "PUT",
        body: { timezone },
        csrfToken,
      });
      await reload();
      setFormSuccess("Court timezone updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function updateHours(event, courtId) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const hours = collectHours(new FormData(event.currentTarget));
    if (!hours.length) {
      setFormError("Select at least one operating day.");
      return;
    }
    try {
      await apiRequest(`/api/admin/courts/${courtId}/hours`, {
        method: "PUT",
        body: { hours },
        csrfToken,
      });
      await reload();
      setFormSuccess("Operating hours updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  return (
    <AdminLayout>
      <PageFrame title="Courts" loading={loading} error={error}>
        {formError && <p className="form-message form-error" role="alert">{formError}</p>}
        {formSuccess && <p className="form-message form-success" role="status">{formSuccess}</p>}
        <form className="admin-form" onSubmit={createCourt}>
          <label className="form-field"><span>Sport</span><select name="sport_id" required><option value="">Select sport</option>{sports.map((sport) => <option value={sport.sport_id} key={sport.sport_id}>{sport.name}</option>)}</select></label>
          <label className="form-field"><span>Court name</span><input name="court_name" maxLength={100} required /></label>
          <label className="form-field"><span>Court number</span><input name="court_number" required /></label>
          <label className="form-field"><span>Capacity</span><input name="capacity" type="number" min="1" required /></label>
          <label className="form-field"><span>Timezone</span><input name="timezone" defaultValue="Asia/Kolkata" required /></label>
          <label className="form-field"><span>Initial status</span><select name="active" defaultValue="true"><option value="true">Active</option><option value="false">Inactive</option></select></label>
          <fieldset className="admin-hours"><legend>Operating hours</legend>
            {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, weekday) => (
              <div className="admin-hours-row" key={day}>
                <label><input type="checkbox" name={`enabled_${weekday}`} /> {day}</label>
                <input aria-label={`${day} opens at`} type="time" name={`opens_${weekday}`} defaultValue="09:00" />
                <input aria-label={`${day} closes at`} type="time" name={`closes_${weekday}`} defaultValue="17:00" />
              </div>
            ))}
          </fieldset>
          <button className="button" type="submit">Add court</button>
        </form>
        <div className="admin-card-grid">{data.map((court) => (
          <article className="admin-resource-card" key={court.court_id}>
            <h2>{court.court_name}</h2><p>{court.sport} · Court {court.court_number} · {court.active ? "Active" : "Inactive"}</p>
            <form className="inline-form" onSubmit={(event) => updateCapacity(event, court.court_id)}>
              <label>Capacity <input name="capacity" type="number" min="1" defaultValue={court.capacity ?? ""} required /></label>
              <button className="text-button" type="submit">Save capacity</button>
            </form>
            <form className="admin-form" onSubmit={(event) => updateTimezone(event, court.court_id)}>
              <label className="form-field"><span>Timezone</span><input name="timezone" defaultValue={court.timezone || "Asia/Kolkata"} required /></label>
              <button className="text-button" type="submit">Save timezone</button>
            </form>
            <details className="admin-hours-editor"><summary>Operating hours</summary>
              <form className="admin-form" onSubmit={(event) => updateHours(event, court.court_id)}>
                {["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((day, weekday) => {
                  const hours = court.operating_hours.find((item) => item.weekday === weekday);
                  return (
                    <div className="admin-hours-row" key={day}>
                      <label><input type="checkbox" name={`enabled_${weekday}`} defaultChecked={Boolean(hours)} /> {day}</label>
                      <input aria-label={`${day} opens at`} type="time" name={`opens_${weekday}`} defaultValue={hours?.opens_at || "09:00"} />
                      <input aria-label={`${day} closes at`} type="time" name={`closes_${weekday}`} defaultValue={hours?.closes_at || "17:00"} />
                    </div>
                  );
                })}
                <button className="text-button" type="submit">Save operating hours</button>
              </form>
            </details>
            <button className="text-button" type="button" onClick={() => toggleCourt(court)}>{court.active ? "Deactivate court" : "Activate court"}</button>
          </article>
        ))}</div>
        {!data.length && !loading && <p className="empty-state">No courts.</p>}
      </PageFrame>
    </AdminLayout>
  );
}

export function AdminEquipmentPage() {
  const { data, loading, error, reload } = useAdminData("/api/admin/equipment");
  const { csrfToken } = useAdminAuth();
  const [sports, setSports] = useState([]);
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");
  useEffect(() => {
    apiRequest("/api/admin/sports").then(setSports).catch((requestError) => setFormError(requestError.message));
  }, []);
  async function createEquipment(event) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const formElement = event.currentTarget;
    const form = new FormData(event.currentTarget);
    try {
      await apiRequest("/api/admin/equipment", {
        method: "POST",
        body: { sport_id: form.get("sport_id"), name: form.get("name"), stock: Number(form.get("stock")), active: true },
        csrfToken,
      });
      formElement.reset();
      await reload();
      setFormSuccess("Equipment added.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function saveStock(event, itemId) {
    event.preventDefault();
    setFormError("");
    setFormSuccess("");
    const stock = Number(new FormData(event.currentTarget).get("stock"));
    try {
      await apiRequest(`/api/admin/equipment/${itemId}/stock`, { method: "PUT", body: { stock }, csrfToken });
      await reload();
      setFormSuccess("Equipment stock updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  async function toggleEquipment(item) {
    setFormError("");
    setFormSuccess("");
    try {
      await apiRequest(`/api/admin/equipment/${item.equipment_id}/active`, {
        method: "PUT",
        body: { active: !item.active },
        csrfToken,
      });
      await reload();
      setFormSuccess("Equipment status updated.");
    } catch (requestError) {
      setFormError(requestError.message);
    }
  }
  return (
    <AdminLayout>
      <PageFrame title="Equipment" loading={loading} error={error}>
        {formSuccess && <p className="form-message form-success" role="status">{formSuccess}</p>}
        <form className="admin-form" onSubmit={createEquipment}>
          <label className="form-field"><span>Sport</span><select name="sport_id" required><option value="">Select sport</option>{sports.map((sport) => <option value={sport.sport_id} key={sport.sport_id}>{sport.name}</option>)}</select></label>
          <label className="form-field"><span>Equipment name</span><input name="name" maxLength={100} required /></label>
          <label className="form-field"><span>Stock</span><input name="stock" type="number" min="0" required /></label>
          <button className="button" type="submit">Add equipment</button>
        </form>
        {formError && <p className="form-message form-error" role="alert">{formError}</p>}
        <div className="admin-table-wrap"><table className="admin-table"><thead><tr><th>Sport</th><th>Equipment</th><th>Stock</th><th>Status</th><th>Actions</th></tr></thead><tbody>{data.map((item) => <tr key={item.equipment_id}><td>{item.sport}</td><td>{item.name}</td><td><form className="inline-form" onSubmit={(event) => saveStock(event, item.equipment_id)}><input name="stock" type="number" min="0" defaultValue={item.stock} required /><button className="text-button" type="submit">Save</button></form></td><td>{item.active ? "Active" : "Inactive"}</td><td><button className="text-button" type="button" onClick={() => toggleEquipment(item)}>{item.active ? "Disable" : "Enable"}</button></td></tr>)}</tbody></table>{data.length === 0 && <p className="empty-state">No equipment.</p>}</div>
      </PageFrame>
    </AdminLayout>
  );
}
