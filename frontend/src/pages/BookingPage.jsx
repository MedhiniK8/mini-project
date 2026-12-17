import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { API_BASE_URL, apiRequest } from "../api.js";
import { useAuth } from "../auth.jsx";
import SiteShell from "../components/SiteShell.jsx";

const sportOrder = ["Basketball", "Badminton", "Table Tennis", "Squash", "Volleyball", "Kabaddi"];
const bookingRecoveryKey = "courtside.booking-recovery.v1";

function resourceLabel(sport, number) {
  return sport === "Table Tennis" ? `Table ${number}` : `Court ${number}`;
}

function validationField(location) {
  const path = Array.isArray(location) ? location.map(String).filter((part) => part !== "body") : [];
  if (path.some((part) => ["start", "start_time", "startTime"].includes(part))) return "startTime";
  if (path.some((part) => ["end", "end_time", "endTime"].includes(part))) return "endTime";
  if (path.includes("player_count") || path.includes("playerCount")) return "playerCount";
  if (path.includes("equipment") || path.includes("equipment_id") || path.includes("quantity")) return "equipment";
  return null;
}

function inferredValidationField(message) {
  const normalized = message.toLowerCase();
  if (normalized.includes("player count") || normalized.includes("capacity")) return "playerCount";
  if (normalized.includes("equipment") || normalized.includes("quantity")) return "equipment";
  if (normalized.includes("start time") || normalized.includes("start must")) return "startTime";
  if (normalized.includes("end time") || normalized.includes("end must")) return "endTime";
  return null;
}

function validationSummary(error) {
  const fields = {};
  const unassigned = [];
  const issues = Array.isArray(error.detail)
    ? error.detail
    : typeof error.detail === "string"
      ? [{ msg: error.detail }]
      : [];
  for (const issue of issues) {
    const message = issue?.msg;
    if (!message) continue;
    const field = validationField(issue.loc) || inferredValidationField(message);
    if (field) fields[field] = fields[field] ? `${fields[field]} ${message}` : message;
    else unassigned.push(message);
  }
  if (!Object.keys(fields).length && !unassigned.length) return null;
  return {
    fields,
    message: unassigned.length
      ? unassigned.join(" ")
      : Object.keys(fields).length
        ? "Please correct the highlighted booking details."
        : "",
  };
}

function requestErrorMessage(error, context = "booking") {
  const detail = error?.detail;
  const code = detail?.code;
  const backendMessage = typeof detail === "string"
    ? detail
    : typeof detail?.message === "string"
      ? detail.message
      : null;
  const codeMessages = {
    court_blocked: "This interval is blocked by facility administration.",
    court_booked: "This court interval is already booked.",
    court_unavailable: "This time interval is no longer available. Refresh and choose another.",
    booking_conflict: "This court interval was just booked. Refresh and choose another interval.",
    booking_busy: "The booking service is busy. Please try again.",
    equipment_unavailable: "The requested equipment is no longer available for this interval.",
    idempotency_conflict: "This request key is already associated with a different booking.",
    session_expired: "Your session expired. Sign in again to continue.",
    calendar_data_invalid: "Court availability is temporarily inconsistent. Please try again later.",
  };
  if (error?.status >= 500) {
    if (code && codeMessages[code]) return codeMessages[code];
    if (context === "calendar") return "Court availability could not be loaded or refreshed. Please try again.";
    if (context === "equipment") return "The equipment catalog is temporarily unavailable.";
    if (context === "equipment-preview") return "Equipment availability could not be verified. Please try again.";
    if (context === "booking-commit") {
      return "The booking service is temporarily unavailable. The result may be unknown; retry this same confirmation to check safely.";
    }
    if (context === "catalog") return "Sports and court information are temporarily unavailable.";
    return "The booking request could not be completed because a service is temporarily unavailable.";
  }
  if (code && codeMessages[code]) return backendMessage || codeMessages[code];
  if (error?.status === 401) return "Your session expired. Sign in again to continue.";
  if (error?.status === 403) {
    return "The request could not be verified. Refresh the page and try again; if the problem continues, sign in again.";
  }
  if (Array.isArray(detail)) {
    const messages = detail.map((issue) => issue?.msg).filter(Boolean);
    if (messages.length) return messages.join(" ");
  }
  if (backendMessage) return backendMessage;
  if (!error?.status && error?.name === "TypeError") {
    if (context === "calendar") return "Could not connect to load court availability. Check your connection and try again.";
    if (context === "equipment") return "Could not connect to load the equipment catalog.";
    if (context === "booking-commit") {
      return "The booking result could not be verified. Retry this same confirmation to check safely.";
    }
    return "Could not connect to the booking service. Check your connection and try again.";
  }
  return error?.message || "An unexpected error occurred. Please try again.";
}

function BookingFeedback({ error, calendarError, authError }) {
  const messages = [error, authError, calendarError].filter(Boolean);
  if (!messages.length) return null;
  return (
    <div className="booking-feedback" role="alert" aria-live="assertive">
      {messages.map((message, index) => <p key={`${index}-${message}`}>{message}</p>)}
    </div>
  );
}

function freeIntervalState(interval, day, timezone, now) {
  const today = localDateInZone(now, timezone);
  if (day < today) return { past: true, interval };
  const start = new Date(interval.start);
  const end = new Date(interval.end);
  if (day > today || start > now) return { past: false, interval };
  if (end <= now) return { past: true, interval };

  const nextMinute = new Date(now);
  nextMinute.setSeconds(0, 0);
  nextMinute.setMinutes(nextMinute.getMinutes() + 1);
  if (nextMinute >= end) return { past: true, interval };
  return {
    past: false,
    interval: { ...interval, start: nextMinute.toISOString() },
  };
}

function recoveryPath(context) {
  const params = new URLSearchParams({ resume: "booking" });
  if (context?.sportId) params.set("sport_id", context.sportId);
  if (context?.courtId) params.set("court_id", context.courtId);
  if (context?.selectedDate) params.set("date", context.selectedDate);
  return `/booking?${params.toString()}`;
}

function timeInZone(instant, timezone) {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: timezone,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(instant));
}

function minuteOfDay(instant, timezone) {
  const [hour, minute] = timeInZone(instant, timezone).split(":").map(Number);
  return hour * 60 + minute;
}

function localDateInZone(instant, timezone) {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: timezone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date(instant));
  const values = Object.fromEntries(parts.map(({ type, value }) => [type, value]));
  return `${values.year}-${values.month}-${values.day}`;
}

function localTimeToIso(day, clock, timezone) {
  const [year, month, date] = day.split("-").map(Number);
  const [hour, minute] = clock.split(":").map(Number);
  const desired = Date.UTC(year, month - 1, date, hour, minute);
  let timestamp = desired;
  for (let attempt = 0; attempt < 4; attempt += 1) {
    const formatted = new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    }).formatToParts(new Date(timestamp));
    const parts = Object.fromEntries(formatted.map(({ type, value }) => [type, value]));
    const shown = Date.UTC(
      Number(parts.year),
      Number(parts.month) - 1,
      Number(parts.day),
      Number(parts.hour),
      Number(parts.minute),
    );
    const difference = desired - shown;
    if (difference === 0) return new Date(timestamp).toISOString();
    timestamp += difference;
  }
  throw new Error("That local time is not valid in the court's timezone.");
}

function makeRequestKey() {
  if (!globalThis.crypto?.randomUUID) {
    throw new Error("Secure request identifiers are unavailable in this browser.");
  }
  return globalThis.crypto.randomUUID();
}

export default function BookingPage() {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const {
    user,
    csrfToken,
    loading: authLoading,
    authError,
    expireSession,
    consumeBookingResume,
  } = useAuth();
  const [sports, setSports] = useState([]);
  const [courts, setCourts] = useState([]);
  const [equipment, setEquipment] = useState([]);
  const [equipmentError, setEquipmentError] = useState("");
  const [sportId, setSportId] = useState(searchParams.get("sport_id") || "");
  const [courtId, setCourtId] = useState(searchParams.get("court_id") || "");
  const [calendar, setCalendar] = useState(null);
  const [calendarError, setCalendarError] = useState("");
  const [selectedDate, setSelectedDate] = useState(searchParams.get("date") || "");
  const [flow, setFlow] = useState(null);
  const [confirmation, setConfirmation] = useState(null);
  const [equipmentChoice, setEquipmentChoice] = useState(false);
  const [requestedWithoutEquipment, setRequestedWithoutEquipment] = useState(false);
  const [playerCount, setPlayerCount] = useState(1);
  const [equipmentChoices, setEquipmentChoices] = useState({});
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState("");
  const [fieldErrors, setFieldErrors] = useState({});
  const [bookingNotice, setBookingNotice] = useState("");
  const [pendingAttempt, setPendingAttempt] = useState(null);
  const [uncertainOutcome, setUncertainOutcome] = useState(false);
  const [blockedRecovery, setBlockedRecovery] = useState(null);
  const restoredInterval = useRef(false);
  const recoveryRestored = useRef(false);
  const recoveryLoginRedirected = useRef(false);

  const orderedSports = useMemo(
    () => sportOrder.map((name) => sports.find((sport) => sport.name === name)).filter(Boolean),
    [sports],
  );
  const selectedSport = sports.find((sport) => sport.sport_id === sportId);
  const selectedCourt = courts.find((court) => court.court_id === courtId);
  const selectedDay = calendar?.days?.find((day) => day.date === selectedDate);
  const missingBookingConfiguration = [
    ...(selectedCourt && !Number.isInteger(selectedCourt.capacity) ? ["court capacity"] : []),
    ...(selectedCourt && !selectedCourt.timezone ? ["court timezone"] : []),
    ...(selectedCourt && !selectedCourt.operating_hours?.length ? ["court operating hours"] : []),
    ...(selectedSport && !selectedSport.configured ? [`${selectedSport.name} player limits`] : []),
  ];
  const missingBookingConfigurationText = missingBookingConfiguration.length > 2
    ? `${missingBookingConfiguration.slice(0, -1).join(", ")}, and ${missingBookingConfiguration[missingBookingConfiguration.length - 1]}`
    : missingBookingConfiguration.join(" and ");

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const sportItems = await apiRequest("/api/sports");
      setSports(sportItems);
      if (sportItems.length) setSportId((current) => current || sportItems[0].sport_id);
    } catch (requestError) {
      setSports([]);
      setError(requestErrorMessage(requestError, "catalog"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadCatalog();
  }, [loadCatalog]);

  useEffect(() => {
    if (!sportId) {
      setCourts([]);
      setCourtId("");
      return;
    }
    let active = true;
    setCourts([]);
    setCourtId("");
    setCalendar(null);
    apiRequest(`/api/sports/${sportId}/courts`)
      .then((items) => {
        if (!active) return;
        setCourts(items);
        const requestedCourt = searchParams.get("court_id");
        setCourtId(items.some((item) => item.court_id === requestedCourt)
          ? requestedCourt
          : items[0]?.court_id || "");
      })
      .catch((requestError) => {
        if (active) setError(requestErrorMessage(requestError, "catalog"));
      });
    return () => {
      active = false;
    };
  }, [sportId, searchParams]);

  useEffect(() => {
    if (!sportId) {
      setEquipment([]);
      setEquipmentError("");
      return undefined;
    }
    let active = true;
    setEquipment([]);
    setEquipmentError("");
    apiRequest(`/api/equipment?sport_id=${encodeURIComponent(sportId)}`)
      .then((items) => {
        if (active) setEquipment(items);
      })
      .catch((requestError) => {
        if (active) {
          setEquipment([]);
          setEquipmentError(requestErrorMessage(requestError, "equipment"));
        }
      });
    return () => {
      active = false;
    };
  }, [sportId]);

  const refreshCalendar = useCallback(async () => {
    if (!courtId) {
      setCalendar(null);
      return null;
    }
    const result = await apiRequest(`/api/courts/${courtId}/calendar`);
    setCalendar(result);
    setCalendarError("");
    if (!selectedDate && result.days.length) setSelectedDate(result.days[0].date);
    return result;
  }, [courtId, selectedDate]);

  useEffect(() => {
    if (!courtId) return undefined;
    let active = true;
    const refresh = async () => {
      try {
        const result = await apiRequest(`/api/courts/${courtId}/calendar`);
        if (active) {
          setCalendar(result);
          setCalendarError("");
          if (!selectedDate && result.days.length) setSelectedDate(result.days[0].date);
        }
      } catch (requestError) {
        if (active) setCalendarError(requestErrorMessage(requestError, "calendar"));
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 5000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [courtId, selectedDate]);

  useEffect(() => {
    if (!courtId || typeof WebSocket === "undefined") return undefined;
    const url = new URL(`/api/ws/courts/${courtId}`, API_BASE_URL);
    url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(url);
    socket.onmessage = (event) => {
      try {
        const message = JSON.parse(event.data);
        if (message.type === "calendar.changed" && message.court_id === courtId) {
          refreshCalendar().catch((requestError) => {
            setCalendarError(requestErrorMessage(requestError, "calendar"));
          });
        }
      } catch {
        setCalendarError("A calendar update could not be read. Availability will continue to refresh automatically.");
      }
    };
    return () => socket.close();
  }, [courtId, refreshCalendar]);

  useEffect(() => {
    if (authLoading || recoveryRestored.current) return;

    let stored;
    try {
      stored = window.sessionStorage.getItem(bookingRecoveryKey);
    } catch {
      setError("Saved booking recovery details cannot be accessed in this browser.");
      return;
    }

    let context = null;
    if (stored) {
      try {
        context = JSON.parse(stored);
      } catch {
        setError("Saved booking recovery details are invalid. Check My Bookings before retrying.");
        return;
      }
    } else if (user) {
      context = consumeBookingResume();
    }
    if (!context) return;

    if (!user) {
      if (!recoveryLoginRedirected.current) {
        recoveryLoginRedirected.current = true;
        navigate("/login", {
          replace: true,
          state: {
            from: recoveryPath(context),
            notice: context.pendingAttempt
              ? "Sign in to safely resume your pending booking confirmation."
              : "Sign in to continue your saved booking.",
          },
        });
      }
      return;
    }

    if (context.userId && context.userId !== user.usn) {
      setBlockedRecovery(context);
      setError("This saved booking belongs to a different student account. No retry was sent.");
      return;
    }

    const validFlow = context.flow
      && context.flow.interval
      && typeof context.flow.interval.start === "string"
      && typeof context.flow.interval.end === "string";
    if (!validFlow) {
      setError("Saved booking details are incomplete. Choose a court interval again.");
      return;
    }

    const attempt = context.pendingAttempt || null;
    const attemptMatchesFlow = !attempt
      || (
        typeof attempt.key === "string"
        && attempt.fingerprint === JSON.stringify(attempt.payload)
        && attempt.fingerprint === JSON.stringify(context.flow.payload)
      );
    setSportId(context.sportId || "");
    setCourtId(context.courtId || "");
    setSelectedDate(context.selectedDate || "");
    setFlow(context.flow);
    setPlayerCount(context.playerCount ?? 1);
    setEquipmentChoices(context.equipmentChoices || {});
    setRequestedWithoutEquipment(Boolean(context.requestedWithoutEquipment));
    setPendingAttempt(attempt);
    setUncertainOutcome(Boolean(attempt));
    setBookingNotice("");
    restoredInterval.current = true;
    recoveryRestored.current = true;
    if (!attemptMatchesFlow) {
      setError("The saved booking request does not match its original details. Check My Bookings before retrying.");
      return;
    }
    if (!attempt) {
      try {
        window.sessionStorage.removeItem(bookingRecoveryKey);
      } catch {
        setError("Booking details were restored, but the saved recovery record could not be cleared.");
      }
    }
  }, [authLoading, consumeBookingResume, navigate, user]);

  useEffect(() => {
    const requestedStart = searchParams.get("start");
    const requestedEnd = searchParams.get("end");
    if (
      !user
      || searchParams.get("resume") === "booking"
      || !requestedStart
      || !requestedEnd
      || !selectedDay
      || restoredInterval.current
    ) return;
    const requestedDate = searchParams.get("date");
    if (requestedDate !== selectedDay.date) return;
    const interval = selectedDay.intervals.find((item) => (
      item.status === "FREE"
      && new Date(item.start) <= new Date(requestedStart)
      && new Date(item.end) >= new Date(requestedEnd)
    ));
    if (!interval) {
      setError("That interval is no longer available. Please choose another green interval.");
      restoredInterval.current = true;
      return;
    }
    restoredInterval.current = true;
    openDetails(interval);
  }, [user, selectedDay, searchParams]);

  function openDetails(interval) {
    if (uncertainOutcome || working) {
      setError("Resolve the previous booking request before choosing another interval.");
      return;
    }
    const available = freeIntervalState(interval, selectedDate, calendar.timezone, new Date());
    if (available.past) {
      setError("That free interval has already elapsed. Refresh the calendar and choose a future interval.");
      refreshCalendar().catch((requestError) => {
        setCalendarError(requestErrorMessage(requestError, "calendar"));
      });
      return;
    }
    interval = available.interval;
    if (!user) {
      const params = new URLSearchParams({
        sport_id: sportId,
        court_id: courtId,
        date: selectedDate,
        start: interval.start,
        end: interval.end,
      });
      navigate(`/login`, { state: { from: `/booking?${params.toString()}` } });
      return;
    }
    setFlow({
      interval,
      startTime: timeInZone(interval.start, calendar.timezone),
      endTime: timeInZone(interval.end, calendar.timezone),
      step: "details",
    });
    setPlayerCount(selectedSport?.min_players || 1);
    setEquipmentChoices({});
    setEquipmentChoice(false);
    setRequestedWithoutEquipment(false);
    setError("");
    setFieldErrors({});
    setBookingNotice("");
    setConfirmation(null);
  }

  function buildPayload(withEquipment = true) {
    if (!flow || !selectedCourt || !calendar) throw new Error("Select a free court interval first.");
    if (!/^\d{2}:\d{2}$/.test(flow.startTime) || !/^\d{2}:\d{2}$/.test(flow.endTime)) {
      throw new Error("Enter valid start and end times.");
    }
    const start = localTimeToIso(selectedDate, flow.startTime, calendar.timezone);
    const end = localTimeToIso(selectedDate, flow.endTime, calendar.timezone);
    if (new Date(start) < new Date(flow.interval.start) || new Date(end) > new Date(flow.interval.end)) {
      throw new Error("Start and end times must be inside the selected free interval.");
    }
    if (new Date(start) <= new Date()) {
      throw new Error("Start time must be in the future in the court's timezone.");
    }
    if (new Date(start) >= new Date(end)) throw new Error("End time must be after start time.");
    return {
      court_id: selectedCourt.court_id,
      interval: { start, end },
      player_count: Number(playerCount),
      equipment: withEquipment
        ? Object.entries(equipmentChoices)
          .filter(([, quantity]) => Number(quantity) > 0)
          .map(([equipment_id, quantity]) => ({ equipment_id, quantity: Number(quantity) }))
        : [],
    };
  }

  function recoveryContext(flowSnapshot = flow, attempt = pendingAttempt) {
    return {
      sportId,
      courtId,
      selectedDate,
      userId: user?.usn || null,
      flow: flowSnapshot,
      playerCount,
      equipmentChoices,
      requestedWithoutEquipment,
      pendingAttempt: attempt,
    };
  }

  function persistRecovery(context) {
    window.sessionStorage.setItem(bookingRecoveryKey, JSON.stringify(context));
  }

  function clearRecovery() {
    try {
      window.sessionStorage.removeItem(bookingRecoveryKey);
    } catch {
      setError("The booking result is known, but its saved retry record could not be cleared.");
    }
  }

  function expireBookingSession(context) {
    let notice = "Your session expired. Sign in again to continue your booking.";
    try {
      persistRecovery(context);
    } catch {
      notice = "Your session expired. Sign in again. The booking can only be resumed in this page session.";
    }
    expireSession(context);
    recoveryLoginRedirected.current = true;
    navigate("/login", {
      replace: true,
      state: { from: recoveryPath(context), notice },
    });
  }

  function applyValidationError(requestError, context = "booking") {
    const summary = validationSummary(requestError);
    if (summary) {
      setFieldErrors(summary.fields);
      setError(summary.message);
      return true;
    }
    const message = requestErrorMessage(requestError, context);
    const field = inferredValidationField(message);
    if (field) {
      setFieldErrors({ [field]: message });
      setError("Please correct the highlighted booking details.");
      return true;
    }
    setError(message);
    return false;
  }

  function clearFieldError(field) {
    setFieldErrors((current) => ({ ...current, [field]: "" }));
    setError("");
  }

  async function nextToConfirmation() {
    setError("");
    setFieldErrors({});
    setBookingNotice("");
    setWorking(true);
    try {
      const payload = buildPayload(true);
      if (payload.equipment.length) {
        const preview = await apiRequest("/api/bookings/equipment-preview", {
          method: "POST",
          body: payload,
          csrfToken,
        });
        if (preview.equipment.some((item) => !item.is_available)) {
          setEquipmentChoice(true);
          return;
        }
      }
      setEquipmentChoice(false);
      setRequestedWithoutEquipment(false);
      setFlow({ ...flow, step: "confirm", payload });
    } catch (requestError) {
      if (requestError.status === 401) {
        expireBookingSession(recoveryContext({ ...flow, step: "details" }, null));
      } else {
        applyValidationError(requestError, "equipment-preview");
      }
    } finally {
      setWorking(false);
    }
  }

  function proceedWithoutEquipment() {
    try {
      const payload = buildPayload(false);
      setEquipmentChoices({});
      setRequestedWithoutEquipment(true);
      setEquipmentChoice(false);
      setFlow({ ...flow, step: "confirm", payload });
      setError("");
      setFieldErrors({});
    } catch (requestError) {
      applyValidationError(requestError);
    }
  }

  async function confirmBooking() {
    if (!flow?.payload || working) return;
    const fingerprint = JSON.stringify(flow.payload);
    if (pendingAttempt && pendingAttempt.fingerprint !== fingerprint && uncertainOutcome) {
      setError("The booking details changed while an earlier outcome is unresolved. Retry the original request first.");
      return;
    }

    let attempt = pendingAttempt;
    if (!attempt || attempt.fingerprint !== fingerprint) {
      try {
        attempt = {
          key: makeRequestKey(),
          fingerprint,
          payload: flow.payload,
        };
      } catch (requestError) {
        setError(requestErrorMessage(requestError));
        return;
      }
    }
    const currentContext = recoveryContext(flow, attempt);
    try {
      persistRecovery(currentContext);
    } catch {
      setError("The booking was not sent because this browser could not save a safe retry record.");
      return;
    }

    setPendingAttempt(attempt);
    setWorking(true);
    setUncertainOutcome(true);
    setError("");
    setFieldErrors({});
    setBookingNotice("");
    try {
      const booking = await apiRequest("/api/bookings", {
        method: "POST",
        body: attempt.payload,
        csrfToken,
        headers: { "Idempotency-Key": attempt.key },
      });
      if (booking.status === "confirmed") {
        setConfirmation(booking);
        setFlow(null);
        setEquipmentChoice(false);
        setPendingAttempt(null);
        setUncertainOutcome(false);
        clearRecovery();
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(
            `Booking confirmed, but court availability could not refresh: ${requestErrorMessage(calendarRequestError, "calendar")}`,
          );
        });
      } else if (booking.status === "cancelled") {
        setBookingNotice("This request refers to a booking that was already cancelled. No reservation was created.");
        setFlow(null);
        setPendingAttempt(null);
        setUncertainOutcome(false);
        setConfirmation(null);
        clearRecovery();
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(
            `The cancelled booking was reconciled, but court availability could not refresh: ${requestErrorMessage(calendarRequestError, "calendar")}`,
          );
        });
      } else {
        setUncertainOutcome(true);
        setError("The booking response did not confirm a reservation. Retry to safely reconcile the same request.");
      }
    } catch (requestError) {
      if (requestError.status === 401) {
        setUncertainOutcome(true);
        expireBookingSession(currentContext);
      } else if (requestError.detail?.code === "equipment_unavailable" && attempt.payload.equipment.length) {
        setPendingAttempt(null);
        setUncertainOutcome(false);
        clearRecovery();
        setEquipmentChoice(true);
        setError(requestErrorMessage(requestError));
      } else if ([
        "court_blocked",
        "court_booked",
        "court_unavailable",
        "booking_conflict",
      ].includes(requestError.detail?.code)) {
        setPendingAttempt(null);
        setUncertainOutcome(false);
        clearRecovery();
        setError(requestErrorMessage(requestError));
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(requestErrorMessage(calendarRequestError, "calendar"));
        });
      } else if (requestError.detail?.code === "idempotency_conflict") {
        setPendingAttempt(null);
        setUncertainOutcome(false);
        setFlow(null);
        clearRecovery();
        setError(requestErrorMessage(requestError));
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(requestErrorMessage(calendarRequestError, "calendar"));
        });
      } else if (requestError.status === 422) {
        setPendingAttempt(null);
        setUncertainOutcome(false);
        clearRecovery();
        setFlow({ ...flow, step: "details" });
        applyValidationError(requestError);
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(requestErrorMessage(calendarRequestError, "calendar"));
        });
      } else if (requestError.outcomeUnknown || !requestError.status || requestError.status >= 500) {
        setPendingAttempt(attempt);
        setUncertainOutcome(true);
        setError(requestErrorMessage(requestError, "booking-commit"));
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(requestErrorMessage(calendarRequestError, "calendar"));
        });
      } else {
        setPendingAttempt(null);
        setUncertainOutcome(false);
        clearRecovery();
        setError(requestErrorMessage(requestError));
        await refreshCalendar().catch((calendarRequestError) => {
          setCalendarError(requestErrorMessage(calendarRequestError, "calendar"));
        });
      }
    } finally {
      setWorking(false);
    }
  }

  function editDetails() {
    if (!flow || uncertainOutcome) return;
    setFlow({ ...flow, step: "details" });
    setError("");
    setFieldErrors({});
  }

  function closeFlow() {
    if (uncertainOutcome || working) {
      setError("Retry the same booking request before closing this confirmation.");
      return;
    }
    setFlow(null);
    setEquipmentChoice(false);
    setError("");
    setFieldErrors({});
    setPendingAttempt(null);
    setBookingNotice("");
  }

  const durationMinutes = flow?.payload
    ? (new Date(flow.payload.interval.end) - new Date(flow.payload.interval.start)) / 60000
    : flow
      ? (() => {
        try {
          return (new Date(localTimeToIso(selectedDate, flow.endTime, calendar.timezone))
            - new Date(localTimeToIso(selectedDate, flow.startTime, calendar.timezone))) / 60000;
        } catch {
          return 0;
        }
      })()
      : 0;
  const calendarNow = new Date();

  return (
    <SiteShell>
      <main className="content-page booking-page">
        <div className="booking-masthead">
          <div><p className="eyebrow">PLAN YOUR NEXT GAME</p><h1>Book a court</h1><p>Select your sport and a free time on the live availability calendar.</p></div>
          <div className="booking-steps" aria-label="Booking steps"><span><b>1</b> Choose</span><i /><span><b>2</b> Details</span><i /><span><b>3</b> Confirm</span></div>
        </div>
        {!flow && <BookingFeedback error={error} calendarError={calendarError} authError={authError} />}
        {bookingNotice && <p className="form-message" role="status">{bookingNotice}</p>}
        {loading && <p role="status">Loading sports and equipment…</p>}
        {!loading && sports.length === 0 && !error && <p className="setup-notice" role="status">No sports are available in the catalog.</p>}
        <div className="booking-workspace">
          <section className="booking-main-card">
            <div className="booking-section-head"><span>1</span><div><h2>Choose your sport</h2><p>Pick the game you want to play.</p></div></div>
        {orderedSports.length > 0 && (
          <section aria-label="Choose a sport" className="sport-selector">
            {orderedSports.map((sport) => (
              <button
                type="button"
                className={`sport-choice ${sportId === sport.sport_id ? "selected" : ""}`}
                key={sport.sport_id}
                onClick={() => {
                  setSportId(sport.sport_id);
                  setSearchParamsForSport(sport.sport_id, navigate);
                }}
              >
                <span className="sport-choice-icon" aria-hidden="true">{sport.name.slice(0, 1)}</span>
                <span>{sport.name}</span>
              </button>
            ))}
          </section>
        )}
        {selectedSport && !selectedSport.configured && (
          <p className="setup-notice">
            Player limits for {selectedSport.name} have not been configured.
          </p>
        )}
        {selectedCourt && missingBookingConfiguration.length > 0 && (
          <p className="setup-notice" role="status">
            Booking confirmation is unavailable until configuration for {missingBookingConfigurationText} is complete.
          </p>
        )}
        {courts.length > 0 && (
          <section className="court-select-section">
            <h2>Select a {selectedSport?.name === "Table Tennis" ? "table" : "court"}</h2>
            <div className="court-options">
              {courts.map((court) => (
                <button
                  type="button"
                  className={`court-option ${courtId === court.court_id ? "selected" : ""}`}
                  key={court.court_id}
                  onClick={() => setCourtId(court.court_id)}
                >
                  {resourceLabel(selectedSport?.name, court.court_number)}
                </button>
              ))}
            </div>
          </section>
        )}
        {sportId && courts.length === 0 && !loading && (
          <p className="setup-notice">
            No courts are configured for {selectedSport?.name || "this sport"}. Facility setup is needed before booking.
          </p>
        )}
        {selectedCourt && (
          <section className="calendar-panel" aria-label="Seven-day availability">
            <div className="calendar-heading">
              <div>
                <div className="booking-section-head"><span>2</span><div><h2>Choose a free interval</h2><p>Select a date, then choose an available time.</p></div></div>
                <h2>{resourceLabel(selectedSport?.name, selectedCourt.court_number)}</h2>
                <p>
                  {calendar?.timezone
                    ? `Times shown in ${calendar.timezone}`
                    : calendar && !calendar.configured
                      ? "Court timezone has not been configured."
                      : "Loading court timezone…"}
                </p>
              </div>
            </div>
            {calendar && !calendar.configured && (
              <p className="setup-notice">Court operating hours have not been configured.</p>
            )}
            {calendar?.days?.length > 0 && (
              <>
                <div className="calendar-date-tabs" role="tablist" aria-label="Choose a date">
                  {calendar.days.map((day) => (
                    <button
                      type="button"
                      role="tab"
                      aria-selected={selectedDate === day.date}
                      className={selectedDate === day.date ? "active" : ""}
                      key={day.date}
                      onClick={() => setSelectedDate(day.date)}
                    >
                      <span>{new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: calendar.timezone }).format(new Date(`${day.date}T12:00:00`))}</span>
                      <strong>{day.date.slice(8)}</strong>
                    </button>
                  ))}
                </div>
                {!selectedDay?.configured && (
                  <p className="setup-notice">Operating hours are not configured for this date.</p>
                )}
                {selectedDay?.configured && (
                  <>
                  <div className="calendar-legend" aria-label="Calendar status legend">
                    <span><i className="legend-free" />Free</span><span><i className="legend-booked" />Booked</span><span><i className="legend-mine" />My booking</span><span><i className="legend-blocked" />Blocked</span><span><i className="legend-past" />Past</span>
                  </div>
                  <div className="availability-scale" aria-hidden="true"><span>06:00</span><span>08:00</span><span>10:00</span><span>12:00</span><span>14:00</span><span>16:00</span><span>18:00</span><span>20:00</span></div>
                  <div className="availability-track" aria-label={`Availability from ${selectedDay.date} in ${calendar.timezone}`}>
                    {selectedDay.intervals.map((interval) => {
                      if (interval.status === "FREE") {
                        const state = freeIntervalState(
                          interval,
                          selectedDay.date,
                          calendar.timezone,
                          calendarNow,
                        );
                        const displayInterval = state.interval;
                        const start = minuteOfDay(state.past ? interval.start : displayInterval.start, calendar.timezone);
                        const end = minuteOfDay(interval.end, calendar.timezone);
                        const position = { left: `${Math.max(0, ((start - 360) / 840) * 100)}%`, width: `${Math.max(0.55, ((end - start) / 840) * 100)}%` };
                        if (state.past) {
                          return (
                            <div className="calendar-interval interval-past"
                              key={`${interval.start}-${interval.end}`}
                              style={position}
                              aria-label={`Past ${timeInZone(interval.start, calendar.timezone)} to ${timeInZone(interval.end, calendar.timezone)}`}
                            >
                              <span>{timeInZone(interval.start, calendar.timezone)}–{timeInZone(interval.end, calendar.timezone)}</span>
                              <strong>PAST</strong>
                            </div>
                          );
                        }
                        return (
                          <button type="button" className="calendar-interval interval-free"
                            key={`${displayInterval.start}-${displayInterval.end}`}
                            style={position}
                            onClick={() => openDetails(displayInterval)}
                            aria-label={`Free ${timeInZone(displayInterval.start, calendar.timezone)} to ${timeInZone(displayInterval.end, calendar.timezone)}`}
                          >
                            <span>{timeInZone(displayInterval.start, calendar.timezone)}–{timeInZone(displayInterval.end, calendar.timezone)}</span>
                            <strong>FREE</strong>
                          </button>
                        );
                      }
                      return (
                        <div className={`calendar-interval interval-${interval.status.toLowerCase().replace("_", "-")}`}
                          key={`${interval.start}-${interval.end}`}
                          style={{ left: `${Math.max(0, ((minuteOfDay(interval.start, calendar.timezone) - 360) / 840) * 100)}%`, width: `${Math.max(0.55, ((minuteOfDay(interval.end, calendar.timezone) - minuteOfDay(interval.start, calendar.timezone)) / 840) * 100)}%` }}
                          aria-label={`${interval.status.replace("_", " ")} ${timeInZone(interval.start, calendar.timezone)} to ${timeInZone(interval.end, calendar.timezone)}`}
                        >
                          <span>{timeInZone(interval.start, calendar.timezone)}–{timeInZone(interval.end, calendar.timezone)}</span>
                          <strong>{interval.status.replace("_", " ")}</strong>
                        </div>
                      );
                    })}
                    {selectedDay.intervals.length === 0 && <p>No operating hours are configured.</p>}
                  </div>
                  <div className="calendar-time-labels" aria-hidden="true"><span>06</span><span>08</span><span>10</span><span>12</span><span>14</span><span>16</span><span>18</span><span>20</span></div>
                  <p className="calendar-minute-note">Intervals can be selected and adjusted by the minute.</p>
                  </>
                )}
              </>
            )}
          </section>
        )}
          </section>
          <aside className="booking-side-card">
            <div className="booking-side-card-head"><div><p className="eyebrow">YOUR SELECTION</p><h2>Booking overview</h2></div></div>
            <div className="booking-side-card-body">
              <dl>
                <div><dt>Sport</dt><dd>{selectedSport?.name || "Choose a sport"}</dd></div>
                <div><dt>{selectedSport?.name === "Table Tennis" ? "Table" : "Court"}</dt><dd>{selectedCourt ? resourceLabel(selectedSport?.name, selectedCourt.court_number) : "Choose a court"}</dd></div>
                <div><dt>Date</dt><dd>{selectedDate || "Choose a date"}</dd></div>
                <div><dt>Timezone</dt><dd>{calendar?.timezone || "Asia/Kolkata"}</dd></div>
              </dl>
              <button className="button" type="button" onClick={() => document.querySelector(".calendar-panel")?.scrollIntoView({ behavior: "smooth", block: "center" })}>Select a time <span aria-hidden="true">→</span></button>
            </div>
          </aside>
        </div>
        {confirmation && (
          <section className="confirmation-banner" role="status">
            <div>
              <p className="eyebrow">BOOKING CONFIRMED</p>
              <h2>Your court is reserved.</h2>
              <p>Reference: <strong>{confirmation.reference}</strong></p>
            </div>
            <Link className="button" to="/my-bookings">View My Bookings</Link>
            <button type="button" className="text-button" onClick={() => setConfirmation(null)}>Dismiss</button>
          </section>
        )}
      </main>
      {blockedRecovery && (
        <div className="modal-backdrop" role="presentation">
          <section className="booking-modal" role="alertdialog" aria-modal="true" aria-labelledby="recovery-modal-title">
            <h2 id="recovery-modal-title">Booking recovery needs the original account</h2>
            <BookingFeedback error={error} calendarError={calendarError} authError={authError} />
            <p>This saved booking request belongs to a different student. Sign in as the original student before retrying it.</p>
            <div className="modal-actions">
              <button
                className="button"
                type="button"
                onClick={() => {
                  expireSession(blockedRecovery);
                  navigate("/login", {
                    replace: true,
                    state: { from: recoveryPath(blockedRecovery) },
                  });
                }}
              >
                Sign in as the original student
              </button>
            </div>
          </section>
        </div>
      )}
      {flow && (
        <div className="modal-backdrop" role="presentation">
          <section className={`booking-modal booking-modal-${flow.step}`} role="dialog" aria-modal="true" aria-labelledby="booking-modal-title">
            <button
              className="modal-close"
              type="button"
              aria-label="Close booking"
              onClick={closeFlow}
              disabled={uncertainOutcome || working}
            >×</button>
            <div className="modal-progress" aria-label="Booking progress">
              <span className={flow.step === "details" ? "current" : "complete"}><b>01</b> Details</span><i />
              <span className={flow.step === "confirm" ? "current" : ""}><b>02</b> Review</span>
            </div>
            {flow.step === "details" ? (
              <>
                <p className="eyebrow">STEP 1 OF 2</p>
                <h2 id="booking-modal-title">Booking Details</h2>
                <BookingFeedback error={error} calendarError={calendarError} authError={authError} />
                <dl className="selection-summary">
                  <div><dt>Sport</dt><dd>{selectedSport?.name}</dd></div>
                  <div><dt>{selectedSport?.name === "Table Tennis" ? "Table" : "Court"}</dt><dd>{selectedCourt?.court_number}</dd></div>
                  <div><dt>Date</dt><dd>{selectedDate}</dd></div>
                  <div><dt>Available interval</dt><dd>{timeInZone(flow.interval.start, calendar.timezone)}–{timeInZone(flow.interval.end, calendar.timezone)}</dd></div>
                </dl>
                <div className="booking-fields">
                  <label className="form-field">
                    <span>Start time</span>
                    <input
                      type="time"
                      step="60"
                      value={flow.startTime}
                      disabled={working}
                      aria-invalid={Boolean(fieldErrors.startTime)}
                      aria-describedby={fieldErrors.startTime ? "booking-start-error" : undefined}
                      onChange={(event) => {
                        setFlow({ ...flow, startTime: event.target.value });
                        clearFieldError("startTime");
                      }}
                    />
                    {fieldErrors.startTime && <span className="field-error" id="booking-start-error">{fieldErrors.startTime}</span>}
                  </label>
                  <label className="form-field">
                    <span>End time</span>
                    <input
                      type="time"
                      step="60"
                      value={flow.endTime}
                      disabled={working}
                      aria-invalid={Boolean(fieldErrors.endTime)}
                      aria-describedby={fieldErrors.endTime ? "booking-end-error" : undefined}
                      onChange={(event) => {
                        setFlow({ ...flow, endTime: event.target.value });
                        clearFieldError("endTime");
                      }}
                    />
                    {fieldErrors.endTime && <span className="field-error" id="booking-end-error">{fieldErrors.endTime}</span>}
                  </label>
                  <label className="form-field">
                    <span>Number of players</span>
                    <input
                      type="number"
                      min={selectedSport?.min_players || 1}
                      max={Math.min(selectedSport?.max_players || 1, selectedCourt?.capacity || 1)}
                      value={playerCount}
                      disabled={working}
                      aria-invalid={Boolean(fieldErrors.playerCount)}
                      aria-describedby={fieldErrors.playerCount ? "booking-player-count-error" : undefined}
                      onChange={(event) => {
                        setPlayerCount(event.target.value);
                        clearFieldError("playerCount");
                      }}
                    />
                    {fieldErrors.playerCount && <span className="field-error" id="booking-player-count-error">{fieldErrors.playerCount}</span>}
                    {selectedSport?.configured && (
                      <span className="field-note">
                        Allowed players for {selectedSport.name}: {selectedSport.min_players}–{Math.min(selectedSport.max_players, selectedCourt?.capacity || selectedSport.max_players)}
                      </span>
                    )}
                  </label>
                </div>
                <fieldset className="equipment-fieldset">
                  <legend>Optional equipment</legend>
                  {equipmentError && (
                    <p className="form-message form-error" role="alert">
                      Optional equipment could not be loaded: {equipmentError}
                    </p>
                  )}
                  {fieldErrors.equipment && (
                    <p className="field-error" id="booking-equipment-error" role="alert">
                      {fieldErrors.equipment}
                    </p>
                  )}
                            {equipment.length === 0 && !equipmentError && <p>No equipment types are configured.</p>}
                  {equipment.map((item) => (
                    <label className="equipment-choice" key={item.equipment_id}>
                      <span>{item.name}</span>
                      <input
                        type="number"
                        min="0"
                        step="1"
                        aria-label={`${item.name} quantity`}
                        aria-invalid={Boolean(fieldErrors.equipment)}
                        aria-describedby={fieldErrors.equipment ? "booking-equipment-error" : undefined}
                        value={equipmentChoices[item.equipment_id] || 0}
                        disabled={working}
                        onChange={(event) => {
                          setEquipmentChoices({
                            ...equipmentChoices,
                            [item.equipment_id]: Math.max(0, Number(event.target.value)),
                          });
                          clearFieldError("equipment");
                        }}
                      />
                    </label>
                  ))}
                </fieldset>
                {equipmentChoice && (
                  <div className="equipment-shortage" role="alert">
                    <p>Requested equipment is unavailable for this interval. Proceed without it or cancel the booking.</p>
                    <div className="modal-actions">
                      <button className="button" type="button" onClick={proceedWithoutEquipment}>
                        Proceed Without Equipment
                      </button>
                      <button className="button button-outline" type="button" onClick={closeFlow}>
                        Cancel Booking
                      </button>
                    </div>
                  </div>
                )}
                <div className="modal-actions">
                  <button className="button" type="button" onClick={nextToConfirmation} disabled={working || equipmentChoice}>
                    {working ? "Checking availability…" : "Next"}
                  </button>
                  <button className="button button-outline" type="button" onClick={closeFlow}>Cancel</button>
                </div>
              </>
            ) : (
              <>
                <p className="eyebrow">STEP 2 OF 2</p>
                <h2 id="booking-modal-title">Confirm Booking</h2>
                <BookingFeedback error={error} calendarError={calendarError} authError={authError} />
                {uncertainOutcome && !working && (
                  <p className="form-message form-error" role="alert">
                    The result is unresolved. Retry this same confirmation; its request key will not change.
                  </p>
                )}
                <dl className="selection-summary">
                  <div><dt>Sport</dt><dd>{selectedSport?.name}</dd></div>
                  <div><dt>{selectedSport?.name === "Table Tennis" ? "Table number" : "Court number"}</dt><dd>{selectedCourt?.court_number}</dd></div>
                  <div><dt>Date</dt><dd>{selectedDate}</dd></div>
                  <div><dt>Start time</dt><dd>{flow.startTime}</dd></div>
                  <div><dt>End time</dt><dd>{flow.endTime}</dd></div>
                  <div><dt>Duration</dt><dd>{durationMinutes} minutes</dd></div>
                  <div><dt>Number of players</dt><dd>{flow.payload.player_count}</dd></div>
                  <div>
                    <dt>Equipment</dt>
                    <dd>
                      {requestedWithoutEquipment || flow.payload.equipment.length === 0
                        ? "No equipment selected"
                        : flow.payload.equipment.map((item) => {
                          const detail = equipment.find((candidate) => candidate.equipment_id === item.equipment_id);
                          return `${detail?.name || "Equipment"} × ${item.quantity}`;
                        }).join(", ")}
                    </dd>
                  </div>
                </dl>
                {equipmentChoice && (
                  <div className="equipment-shortage" role="alert">
                    <p>Requested equipment is unavailable for this interval. Proceed without it or cancel the booking.</p>
                    <div className="modal-actions">
                      <button className="button" type="button" onClick={proceedWithoutEquipment}>Proceed Without Equipment</button>
                      <button className="button button-outline" type="button" onClick={closeFlow}>Cancel Booking</button>
                    </div>
                  </div>
                )}
                <div className="modal-actions">
                  <button className="button button-outline" type="button" onClick={editDetails} disabled={working || uncertainOutcome}>Back / Edit Details</button>
                  <button className="button" type="button" onClick={confirmBooking} disabled={working || equipmentChoice}>
                    {working ? "Confirming…" : uncertainOutcome ? "Retry Confirmation" : "Confirm Booking"}
                  </button>
                </div>
              </>
            )}
          </section>
        </div>
      )}
    </SiteShell>
  );
}

function setSearchParamsForSport(sportId, navigate) {
  navigate(`/booking?sport_id=${encodeURIComponent(sportId)}`, { replace: true });
}
