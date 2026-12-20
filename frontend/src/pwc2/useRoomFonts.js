import { useEffect } from "react";

/** Manrope and Newsreader, self-hosted. The same link the first lesson adds. */
export default function useRoomFonts(on = true) {
  useEffect(() => {
    const href = "/fonts/fonts.css";
    if (!on || document.querySelector(`link[href="${href}"]`)) return;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = href;
    document.head.appendChild(link);
  }, [on]);
}
