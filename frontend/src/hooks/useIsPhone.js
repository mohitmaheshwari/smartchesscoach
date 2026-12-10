import { useEffect, useState } from "react";

// Tailwind's `md` starts at 768px; below it the app shows its bottom bar.
const PHONE = "(max-width: 767px)";

const matches = () =>
  typeof window !== "undefined" && Boolean(window.matchMedia?.(PHONE)?.matches);

/** Is the window phone-width right now? Follows a rotation or a resize. */
export default function useIsPhone() {
  const [phone, setPhone] = useState(matches);
  useEffect(() => {
    const query = window.matchMedia?.(PHONE);
    if (!query?.addEventListener) return undefined;
    const follow = () => setPhone(query.matches);
    follow();
    query.addEventListener("change", follow);
    return () => query.removeEventListener("change", follow);
  }, []);
  return phone;
}
