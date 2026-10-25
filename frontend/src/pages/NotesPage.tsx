import { useEffect } from "react";
import { useNavigate } from "react-router-dom";
import { useNotes } from "../components/NotesDrawer";

export function NotesPage() {
  const { openNotes } = useNotes();
  const navigate = useNavigate();

  useEffect(() => {
    openNotes();
    navigate("/home", { replace: true });
  }, [navigate, openNotes]);

  return null;
}
