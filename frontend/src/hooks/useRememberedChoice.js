import { useCallback, useEffect, useState } from "react";

const read = (key) => {
  try {
    return Boolean(key) && window.localStorage.getItem(key) === "1";
  } catch {
    return false;   // private window, blocked storage
  }
};

/** A yes or no kept on this device. No until he says yes. */
export default function useRememberedChoice(key) {
  const [on, setOn] = useState(() => read(key));
  useEffect(() => setOn(read(key)), [key]);
  const choose = useCallback((next) => {
    setOn(next);
    try {
      if (!key) return;
      if (next) window.localStorage.setItem(key, "1");
      else window.localStorage.removeItem(key);
    } catch {
      // It still holds for this visit.
    }
  }, [key]);
  return [on, choose];
}
