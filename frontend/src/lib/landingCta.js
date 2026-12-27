import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Capacitor } from "@capacitor/core";
import { Browser } from "@capacitor/browser";
import { API } from "@/App";
import { ANALYTICS_EVENTS, track } from "@/lib/analytics";

/**
 * What every public landing CTA has to do, in one place.
 *
 * Lifted out of pages/Landing.jsx when the new landing page was written, so
 * there is one copy of the invite gate rather than two drifting ones. The
 * behaviour is deliberately unchanged:
 *
 *  - /api/signup-status is the single source of truth. While signups are
 *    closed every CTA asks for an invite instead of starting Google sign-in,
 *    so flipping SIGNUPS_OPEN=true restores the normal flow with no code
 *    change (docs/invite_only_signup_scope.md).
 *  - the chosen landing place travels in sessionStorage as well as the URL,
 *    because a redirect through sign-up is where a query string is most
 *    likely to be dropped.
 *  - a parent and a coach must stay tellable apart, so `who` travels too.
 */
export default function useLandingCta() {
  const navigate = useNavigate();
  const [signupsOpen, setSignupsOpen] = useState(false);

  useEffect(() => {
    let live = true;
    fetch(`${API}/signup-status`)
      .then((response) => response.json())
      .then((data) => { if (live) setSignupsOpen(data.signups_open === true); })
      .catch(() => {});
    return () => { live = false; };
  }, []);

  const startPlan = useCallback(async (source = "hero") => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_CTA_CLICKED, { source });
    if (!signupsOpen) {
      navigate(`/invite?from=${encodeURIComponent(source)}`);
      return;
    }
    window.sessionStorage.setItem("post_auth_redirect", "/welcome");
    const startUrl = `${API}/auth/google/login?redirect_to=${encodeURIComponent("/welcome")}`;
    try {
      if (Capacitor.isNativePlatform()) {
        await Browser.open({ url: `${startUrl}&platform=mobile&flow=redirect` });
        return;
      }
      const response = await fetch(startUrl, { credentials: "include" });
      const data = await response.json();
      if (data.auth_url) {
        window.location.href = data.auth_url;
        return;
      }
    } catch (_) { /* The normal login page remains the safe fallback. */ }
    navigate(`/login?redirect_to=${encodeURIComponent("/welcome")}`);
  }, [navigate, signupsOpen]);

  /** /academy/start skips the adult onboarding and runs a guided set-up. */
  const startAcademy = useCallback((source) => {
    track(ANALYTICS_EVENTS.FUNNEL_LANDING_CTA_CLICKED, { source });
    if (!signupsOpen) {
      navigate(`/invite?from=${encodeURIComponent(source)}`);
      return;
    }
    const who = source === "families_coach" ? "coach" : "parent";
    const to = `/academy/start?who=${who}`;
    try { window.sessionStorage.setItem("chessguru.academy_who", who); } catch (e) { /* blocked */ }
    window.sessionStorage.setItem("post_auth_redirect", to);
    navigate(`/login?signup=1&redirect_to=${encodeURIComponent(to)}`);
  }, [navigate, signupsOpen]);

  return { signupsOpen, startPlan, startAcademy };
}
