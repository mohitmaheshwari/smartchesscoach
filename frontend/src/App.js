import { lazy, Suspense, useEffect, useState } from "react";
import { BrowserRouter, Routes, Route, useLocation, useNavigate, Navigate } from "react-router-dom";
import ViewAsBanner from "@/components/ViewAsBanner";
import ErrorBoundary from "@/components/ErrorBoundary";
import { Capacitor } from "@capacitor/core";
import { AUTH_TIMEOUT_MS, readSession } from "@/lib/authReachability";
import { App as CapApp } from "@capacitor/app";
import { Browser } from "@capacitor/browser";
import "@/App.css";

// Pages
import Landing from "@/pages/Landing";
import LandingCoach from "@/pages/LandingCoach";
import LandingV2 from "@/pages/LandingV2";
import HomeV2 from "@/pages/HomeV2";
import Login from "@/pages/Login";
import ResetPassword from "@/pages/ResetPassword";
import RequestInvite from "./pages/RequestInvite";
import AdminWaitlist from "./pages/AdminWaitlist";
import Pricing from "@/pages/Pricing";
import TermsOfService from "@/pages/TermsOfService";
import PrivacyPolicy from "@/pages/PrivacyPolicy";
import RefundPolicy from "@/pages/RefundPolicy";
import ContactUs from "@/pages/ContactUs";
import Dashboard from "@/pages/Dashboard";
import HomePageNew from "@/pages/HomePageNew";  // NEW focused homepage (2026-07-11)
// Page 2 (10 Dec 2026): the coach as a conversation, for the one account the
// server's /api/page-two lets in. Lazy, so nobody else downloads it.
const HomeTwo = lazy(() => import("@/pages/HomeTwo"));
const HomeThree = lazy(() => import("@/pages/HomeThree"));
const MyCoach = lazy(() => import("@/pages/MyCoach"));
const HomeDashboard = lazy(() => import("@/pages/HomeDashboard"));
const ProgressTwo = lazy(() => import("@/pages/ProgressTwo"));
import PersonalCurriculum from "@/pages/PersonalCurriculum";
import CoachLearn from "@/pages/CoachLearn";  // docs/coach_pages_scope.md, behind user.learn_page
import { TrapSchoolHome, TrapSchoolTrap } from "@/pages/TrapSchool";
import AdminPlanOutcomes from "@/pages/AdminPlanOutcomes";
import MyClass from "@/pages/MyClass";
import DailyFixDrill from "@/pages/DailyFixDrill";  // Daily Fix — timed rush-test drill
import ProbeSession from "@/pages/ProbeSession";    // Active Diagnostic — one question, 2-3 taps
import ImportGames from "@/pages/ImportGames";
import Lab from "@/pages/Lab";
import Coach2 from "@/pages/Coach2";  // /coach2 — Play-with-Coach redesign preview, static, no backend
import Coach2Settings from "@/pages/Coach2Settings";
import ShellPreview from "@/pages/ShellPreview";
import ThemePreview from "@/pages/ThemePreview";  // /shell2 — theme harness, real Layout, no backend  // /coach2/settings — dialog + settings preview
import Instrument from "@/pages/Instrument";      // /instrument — "Instrument" direction: the line AND what is under it
import LobbyPreview from "@/pages/LobbyPreview";  // /lobby2 — the seek screen, both states, no Lichess seek
import AcademyStart from "@/pages/AcademyStart";  // /academy/start — docs/academy_onboarding_scope.md
import AcademyStartPreview from "@/pages/AcademyStartPreview";  // /academy2 — every step, no backend
import ResultPreview from "@/pages/ResultPreview";  // /result2 — the game-over pop-up, every state, no Lichess game
import AllGames from "@/pages/AllGames";
import PersonalMoments from "@/pages/PersonalMoments";  // /coach/moments/:topic — email landing pages
import ReviewQueue from "@/pages/ReviewQueue";
import LabV2 from "@/pages/LabV2";
import WeaknessTracker from "@/pages/WeaknessTracker";
import PrescribedTraining from "@/pages/PrescribedTraining";  // Canonical training page (all /training/* routes)
import SkillDrill from "@/pages/SkillDrill";  // Drill positions for an Engine 2 skill (detector-graded)
import MotifDrill from "@/pages/MotifDrill";  // Drill positions for motif weaknesses (pin/fork/skewer)
import BoardGeometryLesson from "@/pages/BoardGeometryLesson";  // Visual board-relationship curriculum
import AdminAuthoringReview from "@/pages/AdminAuthoringReview";  // Per-item review of Parth's authoring submissions
import OpeningQuizPage from "@/pages/OpeningQuizPage";  // Opening mastery quiz
import OpeningRepertoire from "@/pages/OpeningRepertoire";  // Opening Training Lab
import OpeningLesson from "@/pages/OpeningLesson";  // Individual opening lessons
import OpeningWalkthrough from "@/pages/OpeningWalkthrough";  // Guided opening lesson from your games
import Challenge from "@/pages/Challenge";
import Settings from "@/pages/Settings";
import AuthCallback from "@/pages/AuthCallback";
import UnifiedProgress from "@/pages/UnifiedProgress";  // Merged progress + journey
import WatchGames from "@/pages/WatchGames";  // Watch with coach: recent games with ETA (2026-12-09)
import WatchModel from "@/pages/WatchModel";  // A master game for an opening objective (section 16)
import SafetyLesson from "@/pages/SafetyLesson";  // show-don't-ask piece-safety lesson
import Reflect from "@/pages/Reflect";
import Onboarding from "@/pages/Onboarding";
import ReplyCheck from "@/pages/ReplyCheck";
import DiagnosticPuzzles from "@/pages/DiagnosticPuzzles";
import ActivationHub from "@/pages/ActivationHub";
import MissionRunner from "@/pages/MissionRunner";
import PostLossRecovery from "@/pages/PostLossRecovery";
import CoachPlay from "@/pages/CoachPlay";
import PlayWithCoachDoor from "@/pwc2/PlayWithCoachDoor";
import AdminOpenings from "@/pages/AdminOpenings";
import AdminDashboard from "@/pages/AdminDashboard";
import AdminAuthoring from "@/pages/AdminAuthoring";
import AdminCaptionAuthoring from "@/pages/AdminCaptionAuthoring";
import AdminPositionalReasons from "@/pages/AdminPositionalReasons";
import AdminReasonJudge from "@/pages/AdminReasonJudge";
import AdminGeometryGaps from "@/pages/AdminGeometryGaps";
import AdminLlmCost from "@/pages/AdminLlmCost";
import AdminWhyQueue from "@/pages/AdminWhyQueue";
import { AcademyHome, AcademyBatch, AcademyStudent } from "@/pages/Academy";
import AcademyStudentGame from "@/pages/AcademyStudentGame";  // docs/play_any_line_scope.md
import { FamilyConsent, FamilyReport, FamilyHomework, FamilyClassGame } from "@/pages/AcademyFamily";
import FirstStepsClass from "@/pages/FirstStepsClass";
import ClassReflect from "@/pages/ClassReflect";
import CalculationTest from "@/pages/CalculationTest";
import MotifFindDrill from "@/pages/MotifFindDrill";
import StudyGame from "@/pages/StudyGame";  // docs/daily_coach_plan_scope.md, section 9
import AdminDetectorReview from "@/pages/AdminDetectorReview";
import AdminDetectorCatalogue from "@/pages/AdminDetectorCatalogue";
import AdminMaiaReview from "@/pages/AdminMaiaReview";
import AdminReasoningTrace from "@/pages/AdminReasoningTrace";
import AdminCaptionDrafts from "@/pages/AdminCaptionDrafts";
import OpeningsOverview from "@/pages/OpeningsOverview";
import VerifiedEndgameLesson from "@/pages/VerifiedEndgameLesson";
import ChecksFirstLesson from "@/pages/ChecksFirstLesson";
import DefensiveMoveLesson from "@/pages/DefensiveMoveLesson";
import RookEndingsCheck from "@/pages/RookEndingsCheck";
import CoachReplay from "@/pages/CoachReplay";  // Guided behavioral game review
import { configureAnalyticsContext, resetAnalyticsContext, pageOpened } from "@/lib/analytics";

// V1 Plateau Breaker Mode (Enforced Learning)
import PlateauBreakerDashboard from "@/pages/PlateauBreakerDashboard";
import PlateauBreakerReview from "@/pages/PlateauBreakerReview";
import ApplyMode from "@/pages/ApplyMode";

// Public SEO pages — no auth, served to crawlers + cold visitors
import OpeningsIndex from "@/pages/OpeningsIndex";
import OpeningGuide from "@/pages/OpeningGuide";

// Prototype/demo pages — for design review, not feature surfaces
import PrototypeInteractiveMoment from "@/pages/PrototypeInteractiveMoment";
import NotFound from "@/pages/NotFound";

// Components
import { FloatingBoardSoundToggle } from "@/components/BoardSoundToggle";
import { Toaster } from "@/components/ui/sonner";
import { ThemeProvider } from "@/context/ThemeContext";
import { MotionConfig } from "framer-motion";
import { EXPERIENCE_V1_ENABLED } from "@/lib/experience";
import { CoachingRoomProvider, CoachingRoomPublic, isPublicCoachingRoomPath } from "@/lib/coachingRoom";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
export const API = BACKEND_URL ? `${BACKEND_URL}/api` : '/api';

const getStoredRedirectPath = () => {
  const savedPath = window.sessionStorage.getItem('post_auth_redirect');
  return savedPath || '/home';
};

const consumeStoredRedirectPath = () => {
  const savedPath = getStoredRedirectPath();
  window.sessionStorage.removeItem('post_auth_redirect');
  return savedPath;
};

const getExperienceFamily = (pathname) => {
  if (["/terms", "/privacy", "/refund", "/contact"].includes(pathname)) return "legal";
  if (pathname === "/" || pathname === "/login" || pathname === "/reset-password" || pathname === "/pricing" || pathname.startsWith("/learn/openings")) return "public";
  if (["/welcome", "/learn-the-moves", "/onboarding", "/diagnostic", "/import", "/settings"].some((path) => pathname === path || pathname.startsWith(`${path}/`))) return "setup";
  if (pathname.startsWith("/admin") || pathname.startsWith("/review/authoring")) return "admin";
  if (pathname.startsWith("/recover") || pathname.startsWith("/plateau-breaker") || pathname === "/reflect") return "recovery";
  if (pathname.startsWith("/game") || pathname.startsWith("/lab/game") || pathname.startsWith("/replay") || pathname === "/review" || pathname === "/games") return "review";
  if (pathname === "/learn" || pathname.startsWith("/training") || pathname.startsWith("/daily-fix") || pathname.startsWith("/openings") || pathname.startsWith("/opening-") || pathname.startsWith("/endgames") || pathname.startsWith("/mission") || pathname === "/challenge") return "learning";
  if (pathname.startsWith("/prototype")) return "prototype";
  return "core";
};

// Protected Route wrapper with onboarding check
// The second Play with Coach page. Loaded only when somebody opens it.
const PlayWithCoach2 = lazy(() => import("@/pwc2"));

const ProtectedRoute = ({ children, skipOnboardingCheck = false }) => {
  const [isResolved, setIsResolved] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [user, setUser] = useState(null);
  const [redirectTarget, setRedirectTarget] = useState(null);
  // A request that timed out or failed to connect says nothing about whether
  // the student is signed in, so it must never sign them out. Tracked apart
  // from `isAuthenticated` for exactly that reason.
  const [unreachable, setUnreachable] = useState(false);
  const [retryToken, setRetryToken] = useState(0);
  const location = useLocation();
  const demoBypass = location.search.includes('demo=true') || window.sessionStorage.getItem('demo_mode_bypass') === 'true';
  const activationHubBypass = location.state?.fromActivationHub === true;

  useEffect(() => {
    let cancelled = false;

    // Distinguishes "we could not reach the server" from "you are not signed
    // in". Only the second one may send the student to the sign-in page.
    let reachedServer = true;

    const resolveRouteAccess = async () => {
      try {
        setIsResolved(false);
        setRedirectTarget(null);
        setUnreachable(false);

        let userData = location.state?.user || null;

        // If user data passed from AuthCallback, use it directly
        if (!userData) {
          // Native apps keep their explicitly mobile bearer session. Browser
          // sessions authenticate only through the HttpOnly cookie.
          const token = Capacitor.isNativePlatform()
            ? localStorage.getItem('session_token')
            : null;
          const headers = {};
          if (token) {
            headers['Authorization'] = `Bearer ${token}`;
          }
          // Tried twice before the student is told anything (readSession).
          let session;
          try {
            session = await readSession((signal) => fetch(`${API}/auth/me`, {
              credentials: 'include',
              headers,
              signal,
            }));
          } catch (unreachableError) {
            // No attempt got a usable answer, so we know nothing about this
            // session: never sign them out for it.
            reachedServer = false;
            throw unreachableError;
          }
          if (!session.signedIn) {
            throw new Error('Not authenticated');
          }
          userData = session.user;
        }

        if (cancelled) return;

        configureAnalyticsContext(userData, { demoMode: demoBypass });
        setUser(userData);
        setIsAuthenticated(true);

        if (!skipOnboardingCheck && !demoBypass && !activationHubBypass) {
          // Same timeout, different consequence: a slow onboarding check must
          // not hold the page either, and the safe outcome is to let the
          // student through to the page they asked for.
          const onboardingController = new AbortController();
          const onboardingTimer = setTimeout(
            () => onboardingController.abort(), AUTH_TIMEOUT_MS,
          );
          let onboardingResponse = null;
          try {
            onboardingResponse = await fetch(`${API}/onboarding/status`, {
              credentials: 'include',
              signal: onboardingController.signal,
            });
          } catch (_onboardingError) {
            onboardingResponse = null;
          } finally {
            clearTimeout(onboardingTimer);
          }

          if (!cancelled && onboardingResponse?.ok) {
            // An unreadable onboarding answer must not reach the sign-out
            // path below: it says nothing about the session.
            const onboardingData = await onboardingResponse.json()
              .catch(() => ({}));
            if (onboardingData.needs_onboarding) {
              // Value-first: land un-activated users on the activation hub,
              // not the account wall (docs/activation_hub_scope.md).
              setRedirectTarget('/welcome');
            }
          }
        } else if (demoBypass) {
          window.sessionStorage.setItem('demo_mode_bypass', 'true');
        }
      } catch (error) {
        if (cancelled) return;
        if (!reachedServer) {
          // Do NOT sign them out and do NOT redirect: the cookie is almost
          // certainly still good and the next attempt will probably work.
          setUnreachable(true);
          return;
        }
        resetAnalyticsContext();
        const intendedPath = `${location.pathname}${location.search}`;
        if (intendedPath && intendedPath !== '/') {
          window.sessionStorage.setItem('post_auth_redirect', intendedPath);
        }
        setIsAuthenticated(false);
        setRedirectTarget('/');
      } finally {
        if (!cancelled) {
          setIsResolved(true);
        }
      }
    };
    
    resolveRouteAccess();

    return () => {
      cancelled = true;
    };
  }, [location.pathname, location.search, location.state, skipOnboardingCheck, demoBypass, activationHubBypass, retryToken]);

  if (unreachable) {
    return (
      <div
        className="min-h-screen bg-background flex items-center justify-center px-6"
        data-testid="protected-route-unreachable-state"
      >
        <div className="max-w-sm text-center">
          <p className="text-base text-foreground">
            We couldn’t reach ChessGuru.
          </p>
          <p className="mt-2 text-sm text-muted-foreground">
            You haven’t been signed out. Give it a moment and try again.
          </p>
          <button
            type="button"
            onClick={() => setRetryToken((n) => n + 1)}
            className="mt-5 rounded-full bg-primary px-5 py-2 text-sm font-medium text-primary-foreground"
            data-testid="protected-route-retry"
          >
            Try again
          </button>
        </div>
      </div>
    );
  }

  if (!isResolved) {
    return (
      <div className="min-h-screen bg-background flex items-center justify-center" data-testid="protected-route-loading-state">
        <div className="animate-pulse text-muted-foreground">Loading...</div>
      </div>
    );
  }

  if (!isAuthenticated || redirectTarget === '/') {
    return <Navigate to="/" replace />;
  }
  
  if (redirectTarget === '/welcome' && !skipOnboardingCheck && !demoBypass && !activationHubBypass) {
    return <Navigate to="/welcome" replace state={{ from: `${location.pathname}${location.search}` }} />;
  }

  // The coaching-room redesign is gated per account by the server, which
  // reports its decision on this same /auth/me payload. Wrapping here means
  // every protected page inherits it without a second fetch, and an account
  // that is not enrolled renders exactly what it renders today.
  return (
    <CoachingRoomProvider user={user}>
      {children({ user })}
    </CoachingRoomProvider>
  );
};

// App Router with auth detection
function AppRouter() {
  const location = useLocation();
  const navigate = useNavigate();
  const experienceFamily = getExperienceFamily(location.pathname);

  // Which page a student opened. One line, in the one place every route
  // change passes through, so no page can be missed by forgetting to add it.
  // pageOpened queues into the existing batch and swallows its own errors, so
  // it cannot slow or break a render, and the path it records is a route
  // pattern: game ids and class tokens never leave the browser.
  useEffect(() => {
    pageOpened(location.pathname);
  }, [location.pathname]);

  // Listen for native deep links when opened in Android APK
  useEffect(() => {
    let appUrlListener = null;

    if (Capacitor.isNativePlatform()) {
      const initAppListener = async () => {
        appUrlListener = await CapApp.addListener('appUrlOpen', async (data) => {
          try {
            await Browser.close();
          } catch (e) {}

          if (data.url && (data.url.includes('auth') || data.url.includes('token'))) {
            try {
              const url = new URL(data.url.replace(/^[a-zA-Z0-9_-]+:\/\//, 'https://dummy/'));
              const token = url.searchParams.get('token') || url.searchParams.get('session_token');
              if (token) {
                localStorage.setItem('session_token', token);
                const res = await fetch(`${API}/auth/me`, {
                  headers: { Authorization: `Bearer ${token}` },
                  credentials: 'include'
                });
                if (res.ok) {
                  const userData = await res.json();
                  navigate('/home', { state: { user: userData } });
                } else {
                  resetAnalyticsContext();
                  navigate('/');
                }
              }
            } catch (err) {
              console.error('Error handling deep link:', err);
            }
          }
        });
      };
      initAppListener();
    }

    return () => {
      if (appUrlListener && appUrlListener.remove) {
        appUrlListener.remove();
      }
    };
  }, [navigate]);

  // Complete browser OAuth without ever accepting credentials from the URL.
  useEffect(() => {
    if (Capacitor.isNativePlatform()) return;

    // Remove credentials left by versions that predate cookie-only web auth.
    localStorage.removeItem('session_token');
    localStorage.removeItem('authToken');

    const params = new URLSearchParams(location.search);
    const hadCredentialQuery = params.has('token') || params.has('session_token');
    params.delete('token');
    params.delete('session_token');

    if (params.get('auth') === 'success') {
      navigate(consumeStoredRedirectPath(), { replace: true });
      return;
    }

    if (hadCredentialQuery) {
      const safeSearch = params.toString();
      navigate(
        `${location.pathname}${safeSearch ? `?${safeSearch}` : ''}${location.hash || ''}`,
        { replace: true }
      );
    }
  }, [location.pathname, location.search, location.hash, navigate]);

  // Legacy: Check URL fragment for session_id (OAuth callback)
  if (location.hash?.includes('session_id=')) {
    return <AuthCallback />;
  }

  return (
    <div className={`experience-route experience-route-${experienceFamily}`} data-experience-family={experienceFamily}>
    {/* Above every route on purpose: an admin must never read a page as
        somebody else and think it is their own account. Renders null for
        everyone who is not in a view-as session, which is almost everyone. */}
    <ViewAsBanner />
    {/* Public pages have no account, so the per-account gate cannot reach
        them. They adopt the coaching room unconditionally (Mohit, 2026-09-22)
        rather than leave the front door contradicting the signed-in app.
        Mounts only on public paths, so it never competes with the provider
        ProtectedRoute installs. */}
    {isPublicCoachingRoomPath(location.pathname) && <CoachingRoomPublic />}
    {/* Every page, not just the one that crashed first. A boundary on one
        page does not help the next page, and `//` is NOT a comment inside
        JSX -- written that way it renders as visible text at the top of the
        app, which is exactly what it did. */}
    <ErrorBoundary where="route">
    <Routes>
      {/* The public landing page. The previous one stays reachable at
          /landing-old so nothing is lost while the new one is being judged. */}
      <Route path="/" element={<LandingCoach />} />
      <Route path="/landing-old" element={<Landing />} />
      {/* design preview routes - not linked from anywhere */}
      <Route path="/v2" element={<LandingV2 />} />
      <Route path="/home-v2" element={<HomeV2 />} />
      <Route path="/login" element={<Login />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      {/* Invite-only pre-launch: landing CTAs and uninvited sign-ins land here. */}
      <Route path="/invite" element={<RequestInvite />} />
      <Route path="/pricing" element={<Pricing />} />
      {/* Public policy pages — required for Razorpay compliance. */}
      <Route path="/terms" element={<TermsOfService />} />
      <Route path="/privacy" element={<PrivacyPolicy />} />
      <Route path="/refund" element={<RefundPolicy />} />
      <Route path="/contact" element={<ContactUs />} />
      <Route path="/prototype/interactive-moment" element={<PrototypeInteractiveMoment />} />
      {/* Design preview, unlinked from nav. Static position, no API call, so
          it renders without a backend. The live screen is /play-with-coach. */}
      <Route path="/coach2" element={<Coach2 />} />
      <Route path="/coach2/settings" element={<Coach2Settings />} />
      <Route path="/shell2" element={<ShellPreview />} />
      <Route path="/theme2" element={<ThemePreview />} />
      <Route path="/instrument" element={<Instrument />} />
      <Route path="/lobby2" element={<LobbyPreview />} />
      <Route path="/result2" element={<ResultPreview />} />
      <Route path="/academy2" element={<AcademyStartPreview />} />

      {/* Public SEO routes — no auth required. Indexed by crawlers,
          served to cold visitors as marketing/teaching content. */}
      <Route path="/learn/openings" element={<OpeningsIndex />} />
      <Route path="/learn/openings/:slug" element={<OpeningGuide />} />

      {/* Academy pilot family links: no account, a long random token each.
          docs/academy_pilot_scope.md. */}
      <Route path="/consent/:token" element={<FamilyConsent />} />
      <Route path="/r/:token" element={<FamilyReport />} />
      <Route path="/homework/:token" element={<FamilyHomework />} />
      <Route path="/play/:token" element={<FamilyClassGame />} />
      <Route path="/class/:token" element={<FirstStepsClass />} />
      {/* A signed-in academy child goes to his own classes. */}
      <Route path="/my-class" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <MyClass />}
        </ProtectedRoute>
      } />
      <Route path="/class/:token/reflect" element={<ClassReflect />} />

      <Route path="/welcome" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <ActivationHub />}
        </ProtectedRoute>
      } />
      {/* How the pieces move, for a student new to chess (First Steps). */}
      <Route path="/learn-the-moves" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <ActivationHub startAt="steps" />}
        </ProtectedRoute>
      } />
      <Route path="/onboarding" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <Onboarding user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/reply-check" element={
        <ProtectedRoute>
          {({ user }) => <ReplyCheck user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/diagnostic" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <DiagnosticPuzzles />}
        </ProtectedRoute>
      } />
      <Route path="/coach" element={
        <ProtectedRoute>
          {() => <Navigate to="/training?weakness=current" replace />}
        </ProtectedRoute>
      } />
      <Route path="/focus" element={
        <ProtectedRoute>
          {() => <Navigate to="/training?weakness=current" replace />}
        </ProtectedRoute>
      } />
      <Route path="/training/safety" element={
        <ProtectedRoute>
          {({ user }) => <SafetyLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/progress" element={
        <ProtectedRoute>
          {({ user }) => <UnifiedProgress user={user} />}
        </ProtectedRoute>
      } />
      {/* Progress 2. /api/progress-2 is gated server-side, so an account
          outside the gate gets the page's "nothing here" state and no data. */}
      <Route path="/progress-2" element={
        <ProtectedRoute>
          {({ user }) => (
            <Suspense fallback={null}>
              <ProgressTwo user={user} />
            </Suspense>
          )}
        </ProtectedRoute>
      } />
      <Route path="/watch/model" element={
        <ProtectedRoute>
          {() => <WatchModel />}
        </ProtectedRoute>
      } />
      <Route path="/watch" element={
        <ProtectedRoute>
          {({ user }) => <WatchGames user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/journey" element={
        <Navigate to="/progress" replace />
      } />
      <Route path="/dashboard" element={<Navigate to="/home" replace />} />
      <Route path="/home" element={
        <ProtectedRoute>
          {({ user }) => (user?.role === "student" ? <Navigate to="/my-class" replace /> : <HomePageNew user={user} />)}
        </ProtectedRoute>
      } />
      {/* Home 2. The page itself only renders what the server gives it, and
          /api/home-2 is gated server-side, so an account outside the gate
          gets nothing here either way. */}
      <Route path="/home-2" element={
        <ProtectedRoute>
          {({ user }) => (
            <Suspense fallback={null}>
              <HomeTwo user={user} />
            </Suspense>
          )}
        </ProtectedRoute>
      } />
      {/* Home 3: Home 1's day and plan with Home 2's conversation. Gated on
          the server (/api/home-3 answers 404 outside the page-2 gate). */}
      <Route path="/home-3" element={
        <ProtectedRoute>
          {({ user }) => (
            <Suspense fallback={null}>
              <HomeThree user={user} />
            </Suspense>
          )}
        </ProtectedRoute>
      } />
      {/* My Coach: today's activities in order, the talk with the board beside
          it. A new route beside /home, which is not touched. Gated on the
          server (/api/my-coach answers 404 outside the page-2 gate). */}
      <Route path="/my-coach" element={
        <ProtectedRoute>
          {({ user }) => (
            <Suspense fallback={null}>
              <MyCoach user={user} />
            </Suspense>
          )}
        </ProtectedRoute>
      } />
      {/* The Home dashboard (HOME_AND_MY_COACH scope, piece 5): greeting,
          rating and goal, today's coaching, the way into My Coach. A new
          route beside /home, which is not touched. Gated on the server
          (/api/home-dashboard answers 404 outside the page-2 gate). */}
      <Route path="/home-dashboard" element={
        <ProtectedRoute>
          {({ user }) => (
            <Suspense fallback={null}>
              <HomeDashboard user={user} />
            </Suspense>
          )}
        </ProtectedRoute>
      } />
      <Route path="/learn" element={
        <ProtectedRoute>
          {({ user }) => (user?.coach_pages || user?.learn_page
            ? <CoachLearn user={user} />
            : <PersonalCurriculum user={user} />)}
        </ProtectedRoute>
      } />
      {/* Trap school (services/trap_school.py): opening traps that really
          happen at club level, with real games. Linked from the coach pages. */}
      <Route path="/learn/traps" element={
        <ProtectedRoute>
          {({ user }) => <TrapSchoolHome user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/learn/traps/:slug" element={
        <ProtectedRoute>
          {({ user }) => <TrapSchoolTrap user={user} />}
        </ProtectedRoute>
      } />
      {/* /today is now an alias for /home — one landing page */}
      <Route path="/today" element={<Navigate to="/home" replace />} />
      <Route path="/lab" element={
        <ProtectedRoute>
          {({ user }) => <Dashboard user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/coach/moments/:topic" element={
        <ProtectedRoute>
          {({ user }) => <PersonalMoments user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/games" element={
        <ProtectedRoute>
          {({ user }) => <AllGames user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/review" element={
        <ProtectedRoute>
          {({ user }) => <ReviewQueue user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/import" element={
        <ProtectedRoute>
          {({ user }) => <ImportGames user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/replay/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <CoachReplay user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/game/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <LabV2 user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/lab/game/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <LabV2 user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/game-old/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <Lab user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/weaknesses" element={
        <ProtectedRoute>
          {({ user }) => <WeaknessTracker user={user} />}
        </ProtectedRoute>
      } />
      {/* Training — consolidated to one page. All three URLs below render
          the same PrescribedTraining component; weakness is taken from
          ?weakness=X query param OR :pattern URL segment.
          `/training/legacy` has been removed (zero incoming references
          per audit; it pointed to a superseded Training component). */}
      <Route path="/calculation-test" element={
        <ProtectedRoute>
          {({ user }) => <CalculationTest user={user} />}
        </ProtectedRoute>
      } />
      {/* SPOTTING a pin or skewer (docs/pin_skewer_drill_scope.md) -- the other
          half of /training/motif/:motif, which teaches AVOIDING one. That page
          replays positions he walked into; this one asks him to find the move.
          Two sides of the same shape, as the motif-profile backlog asked for,
          so they are separate routes rather than one page with a mode flag. */}
      <Route path="/training/find/:motif" element={
        <ProtectedRoute>
          {({ user }) => <MotifFindDrill user={user} />}
        </ProtectedRoute>
      } />
      {/* Practice for a topic our own games cannot prove. king_safety has 151
          community puzzles and not one passes verification, so these come from
          Lichess where the proof already exists. docs/home_session_scope.md */}
      <Route path="/study/:puzzleId" element={
        <ProtectedRoute>
          {({ user }) => <StudyGame user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/theme/:topic" element={
        <ProtectedRoute>
          {({ user }) => <MotifFindDrill user={user} source="theme" />}
        </ProtectedRoute>
      } />
      <Route path="/training" element={
        <ProtectedRoute>
          {({ user }) => <PrescribedTraining user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/daily-fix/drill" element={
        <ProtectedRoute>
          {({ user }) => <DailyFixDrill user={user} />}
        </ProtectedRoute>
      } />
      {/* Active Diagnostic: the one surface that collects evidence a game
          record cannot hold — which candidates he weighed, what reply he
          expected, how sure he was. Two or three taps per question. */}
      <Route path="/probe" element={
        <ProtectedRoute>
          {() => <ProbeSession />}
        </ProtectedRoute>
      } />
      <Route path="/training/prescribed" element={
        <ProtectedRoute>
          {({ user }) => <PrescribedTraining user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/pattern/:pattern" element={
        <ProtectedRoute>
          {({ user }) => <PrescribedTraining user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/skill/:skillId" element={
        <ProtectedRoute>
          {({ user }) => <SkillDrill user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/motif/:motif" element={
        <ProtectedRoute>
          {({ user }) => <MotifDrill user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/geometry" element={
        <ProtectedRoute>
          {({ user }) => <BoardGeometryLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/geometry/:moduleId" element={
        <ProtectedRoute>
          {({ user }) => <BoardGeometryLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/training/quiz/:openingKey" element={
        <ProtectedRoute>
          {({ user }) => <OpeningQuizPage user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/openings" element={
        <ProtectedRoute>
          {({ user }) => <OpeningRepertoire user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/openings/:openingKey" element={
        <ProtectedRoute>
          {({ user }) => <OpeningLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/opening-walkthrough" element={
        <ProtectedRoute>
          {({ user }) => <OpeningWalkthrough user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/openings" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminOpenings user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/review/authoring" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminAuthoring user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/captions" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminCaptionAuthoring user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/positional-reasons" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminPositionalReasons user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/reason-judge" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminReasonJudge user={user} />}
        </ProtectedRoute>
      } />
      {/* Who asked for an invite, and one click to let them in. */}
      {/* Academy staff: owner and coaches. The server checks the academy. */}
      {/* The guided set-up a coach or parent lands on straight after
          signing up. docs/academy_onboarding_scope.md. */}
      <Route path="/academy/start" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AcademyStart />}
        </ProtectedRoute>
      } />
      <Route path="/academy" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AcademyHome />}
        </ProtectedRoute>
      } />
      <Route path="/academy/batch/:batchId" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AcademyBatch />}
        </ProtectedRoute>
      } />
      <Route path="/academy/student/:studentId" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AcademyStudent />}
        </ProtectedRoute>
      } />
      <Route path="/academy/student/:studentId/game/:gameId" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AcademyStudentGame />}
        </ProtectedRoute>
      } />
      <Route path="/admin/waitlist" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminWaitlist user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/geometry-gaps" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminGeometryGaps user={user} />}
        </ProtectedRoute>
      } />
      {/* What the LLM is costing, by day, surface and user. Nothing was
          recorded before services/llm_usage.py: both provider calls got a
          usage object and dropped it, so this reports only from the day the
          recorder shipped and says so on the page. */}
      <Route path="/admin/llm-cost" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminLlmCost user={user} />}
        </ProtectedRoute>
      } />
      {/* Every position the Why button sent to Claude: board, games, and
          Claude's text or "To be processed". Read-only; rulings stay on
          /admin/geometry-gaps. docs/why_queue_admin_page_scope.md */}
      <Route path="/admin/plan-outcomes" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AdminPlanOutcomes />}
        </ProtectedRoute>
      } />
      <Route path="/admin/why-queue" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AdminWhyQueue />}
        </ProtectedRoute>
      } />
      {/* Read what a shadow detector would say, and rule on it. Pre-launch,
          a claim nobody can see is a claim nobody can fix. */}
      <Route path="/admin/detector-review" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminDetectorReview user={user} />}
        </ProtectedRoute>
      } />
      {/* All 523 catalogue rows: built, allowed to speak, and -- for the
          rows that describe the player -- measured to separate players.
          523 built-or-not / 222 built / 12 that may speak had never been
          visible anywhere a person could look. */}
      <Route path="/admin/detectors" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {() => <AdminDetectorCatalogue />}
        </ProtectedRoute>
      } />
      {/* Stockfish's move beside the move a human of that rating would
          actually play. Read-only: Maia2 runs on Mohit's machine and writes
          the collection this reads, because the model needs ~800MB resident
          and the server has none spare yet. */}
      <Route path="/admin/maia-review" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminMaiaReview user={user} />}
        </ProtectedRoute>
      } />
      {/* The reasoning engine's own account of its work: the eight steps, and
          every question it asked including the ones it threw out. Read-only;
          the steps come from the engine, so the page cannot drift from it.
          See docs/reasoning_trace_admin_scope.md. */}
      <Route path="/admin/reasoning-trace" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminReasoningTrace user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/captions/drafts" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminCaptionDrafts user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminDashboard user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/admin/authoring-review" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <AdminAuthoringReview user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/openings-overview" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <OpeningsOverview user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/lessons/checks-first" element={
        <ProtectedRoute>
          {({ user }) => <ChecksFirstLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/lessons/defensive-move" element={
        <ProtectedRoute>
          {({ user }) => <DefensiveMoveLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/lessons/rook-endings-check" element={
        <ProtectedRoute>
          {({ user }) => <RookEndingsCheck user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/endgames/:categoryKey/:lessonKey" element={
        <ProtectedRoute>
          {({ user }) => <VerifiedEndgameLesson user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/challenge" element={
        <ProtectedRoute>
          {({ user }) => <Challenge user={user} />}
        </ProtectedRoute>
      } />
      {/* Reachable before onboarding: a new account must be able to delete
          itself or change its password without importing games first. */}
      <Route path="/settings" element={
        <ProtectedRoute skipOnboardingCheck={true}>
          {({ user }) => <Settings user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/reflect" element={
        <ProtectedRoute>
          {({ user }) => <Reflect user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/mission/:missionId" element={
        <ProtectedRoute>
          {({ user }) => <MissionRunner user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/play-with-coach" element={
        <ProtectedRoute>
          {({ user }) => <PlayWithCoachDoor user={user}><CoachPlay user={user} /></PlayWithCoachDoor>}
        </ProtectedRoute>
      } />
      <Route path="/play-with-coach-2" element={
        <ProtectedRoute>
          {({ user }) => <Suspense fallback={null}><PlayWithCoach2 user={user} /></Suspense>}
        </ProtectedRoute>
      } />
      <Route path="/recover/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <PostLossRecovery user={user} />}
        </ProtectedRoute>
      } />
      
      {/* V1 Plateau Breaker Mode (Enforced Learning) */}
      <Route path="/plateau-breaker" element={
        <ProtectedRoute>
          {({ user }) => <PlateauBreakerDashboard user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/plateau-breaker/review/:gameId" element={
        <ProtectedRoute>
          {({ user }) => <PlateauBreakerReview user={user} />}
        </ProtectedRoute>
      } />
      <Route path="/plateau-breaker/apply" element={
        <ProtectedRoute>
          {({ user }) => <ApplyMode user={user} />}
        </ProtectedRoute>
      } />

      {/* Any address we do not know. Without it React Router draws nothing. */}
      <Route path="*" element={<NotFound />} />
    </Routes>
    </ErrorBoundary>
    </div>
  );
}

function App() {
  return (
    <ThemeProvider>
      {/* reducedMotion="user" — all Framer Motion animations respect prefers-reduced-motion */}
      <MotionConfig reducedMotion="user">
        <div className={`App min-h-screen bg-background ${EXPERIENCE_V1_ENABLED ? "experience-v1" : ""}`}>
          <BrowserRouter>
            <AppRouter />
          </BrowserRouter>
          <FloatingBoardSoundToggle />
          <Toaster position="bottom-right" />
        </div>
      </MotionConfig>
    </ThemeProvider>
  );
}

export default App;
