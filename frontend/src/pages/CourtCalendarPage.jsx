import { useParams } from "react-router-dom";
import NotImplementedPage from "./NotImplementedPage.jsx";

export default function CourtCalendarPage() {
  const { courtId } = useParams();
  return <NotImplementedPage title={`Court calendar: ${courtId}`} />;
}
