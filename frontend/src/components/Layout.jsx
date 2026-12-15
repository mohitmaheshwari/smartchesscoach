import BoardSoundToggle from "@/components/BoardSoundToggle";
import LiveGameBar from "@/components/LiveGameBar";
import usePageTwo from "@/pwc2/usePageTwo";
import { readRefusal } from "@/lib/liveGameNotice";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { useTheme } from "@/context/ThemeContext";
import {
  Home,
  FlaskConical,
  TrendingUp,
  Settings,
  Sun,
  Moon,
  LogOut,
  Menu,
  X,
  Bell,
  CheckCheck,
  Swords,
  ChevronLeft,
  ChevronRight,
  BookOpen,
  Flag,
  Target,
  Users,
  PlayCircle,
  GraduationCap
} from "lucide-react";
import { useState, useEffect, useCallback, useRef } from "react";
import { API } from "@/App";
import { EXPERIENCE_V1_ENABLED } from "@/lib/experience";
import { resetAnalyticsContext } from "@/lib/analytics";
import { Capacitor } from "@capacitor/core";
import {
  CURRICULUM_ROUTES,
  loadPersonalCurriculum,
} from "@/lib/personalCurriculum";

/**
 * `fullBleed` drops the centred document container for surfaces that are
 * applications rather than pages.
 *
 * Play with Coach is the case that forced it: every page was wrapped in
 * max-w-[1440px] with padding on all four sides, so on a 1920px screen the
 * board column lost ~480px to margins before it started, and ~56px of vertical
 * padding before that. The board then sized itself from that narrowed column
 * and read as a small board surrounded by furniture -- which is the opposite
 * of a board-led coaching screen.
 */
const ACADEMY_STAFF_KEY = "chessguru.academy_staff";
export const rememberAcademyStaff = (isStaff) => {
  try { window.localStorage.setItem(ACADEMY_STAFF_KEY, isStaff ? "1" : "0"); } catch { /* storage blocked */ }
};
const isAcademyStaff = () => {
  try { return window.localStorage.getItem(ACADEMY_STAFF_KEY) === "1"; } catch { return false; }
};

const Layout = ({ children, user, fullBleed = false }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { theme, toggleTheme } = useTheme();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  // Watch with coach page (2026-12-09): linked when /coach/watch/availability says yes (every student now).
  const [watchOn, setWatchOn] = useState(false);
  useEffect(() => {
    let alive = true;
    fetch(`${API}/coach/watch/availability`, { credentials: "include" })
      .then((res) => (res.ok ? res.json() : null))
      .then((body) => { if (alive) setWatchOn(Boolean(body?.available)); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);
  const watchNav = watchOn ? [{ name: 'Watch with coach', href: '/watch', icon: PlayCircle, bar: 'Watch' }] : [];
  const [notifications, setNotifications] = useState([]);
  const [unreadCount, setUnreadCount] = useState(0);
  const prevUnreadCountRef = useRef(0);
  const notificationRequestVersionRef = useRef(0);
  const notificationReadInProgressRef = useRef(false);
  const navigateRef = useRef(navigate);
  navigateRef.current = navigate;
  const [coachPulse, setCoachPulse] = useState(null);
  // Set when the coach-pulse poll is refused because a Lichess game is live.
  const [liveNotice, setLiveNotice] = useState(null);
  const [lossStreak, setLossStreak] = useState({ show: false, count: 0 });
  const [personalCurriculumEnabled, setPersonalCurriculumEnabled] = useState(false);

  useEffect(() => {
    let cancelled = false;
    loadPersonalCurriculum(API, user?.user_id)
      .then((data) => {
        if (!cancelled) setPersonalCurriculumEnabled(Boolean(data?.enabled));
      })
      .catch(() => {
        if (!cancelled) setPersonalCurriculumEnabled(false);
      });
    return () => {
      cancelled = true;
    };
  }, [user?.user_id]);

  useEffect(() => {
    const fetchCoachPulse = async () => {
      try {
        const streakRes = await fetch(`${API}/loss-streak-status`, { credentials: 'include' });
        // This poll is already being refused during a live Lichess game -- all
        // three of its endpoints are outside the guard's allowlist. Noticing
        // here costs no extra request and is the one place that sees it.
        const refused = await readRefusal(streakRes);
        setLiveNotice(refused);
        if (refused) { setCoachPulse(null); return; }
        if (streakRes.ok) {
          const streakData = await streakRes.json();
          setLossStreak({ show: streakData.show_plateau_breaker, count: streakData.consecutive_losses, message: streakData.message });
          if (streakData.show_plateau_breaker) {
            setCoachPulse({ type: "losing_streak", count: streakData.consecutive_losses, label: `${streakData.consecutive_losses} losses in a row` });
            return;
          }
        }
        const reflectRes = await fetch(`${API}/reflect/pending/count`, { credentials: 'include' });
        if (reflectRes.ok) {
          const data = await reflectRes.json();
          if (data.count > 0) { setCoachPulse({ type: "reflect", count: data.count, label: "Reflect on recent games" }); return; }
        }
        const lossRes = await fetch(`${API}/coach/fresh-loss`, { credentials: 'include' });
        if (lossRes.ok) {
          const data = await lossRes.json();
          if (data.has_fresh_loss) { setCoachPulse({ type: "loss", count: 1, label: "Fix your last loss", game_id: data.game_id }); return; }
        }
        setCoachPulse(null);
      } catch (e) {}
    };
    fetchCoachPulse();
    const interval = setInterval(fetchCoachPulse, 60000);
    return () => clearInterval(interval);
  }, []);

  const handleCoachPulseClick = () => {
    if (coachPulse?.type === "losing_streak") navigate("/plateau-breaker");
    else if (coachPulse?.type === "loss" && coachPulse?.game_id) navigate(`/recover/${coachPulse.game_id}`);
    else navigate("/lab");
  };

  useEffect(() => {
    if ("Notification" in window && Notification.permission === "default") {}
  }, []);

  const showBrowserNotification = useCallback((notif) => {
    if ("Notification" in window && window.Notification.permission === "granted") {
      const notification = new window.Notification(notif.title || "ChessGuru", { body: notif.message, icon: "/logo192.png", tag: "chessguru-" + (notif.id || Date.now()) });
      notification.onclick = () => { window.focus(); if (notif.action_url) navigateRef.current(notif.action_url); notification.close(); };
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const fetchNotifications = async () => {
      if (notificationReadInProgressRef.current) return;
      const requestVersion = ++notificationRequestVersionRef.current;
      try {
        const res = await fetch(`${API}/notifications?limit=10`, { credentials: 'include' });
        if (res.ok) {
          const data = await res.json();
          if (cancelled || requestVersion !== notificationRequestVersionRef.current) return;
          const newNotifications = data.notifications || [];
          const newUnread = data.unread_count || 0;
          if (newUnread > prevUnreadCountRef.current && newNotifications.length > 0) {
            const newest = newNotifications.find(n => !n.read);
            if (newest) showBrowserNotification(newest);
          }
          setNotifications(newNotifications);
          setUnreadCount(newUnread);
          prevUnreadCountRef.current = newUnread;
        }
      } catch (e) {}
    };
    fetchNotifications();
    const interval = setInterval(fetchNotifications, 30000);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [showBrowserNotification]);

  const markAllRead = async () => {
    notificationReadInProgressRef.current = true;
    notificationRequestVersionRef.current += 1;
    try {
      await fetch(`${API}/notifications/read`, { method: 'POST', credentials: 'include' });
      notificationRequestVersionRef.current += 1;
      setUnreadCount(0); prevUnreadCountRef.current = 0;
      setNotifications(prev => prev.map(n => ({ ...n, read: true })));
    } catch (e) {}
    finally { notificationReadInProgressRef.current = false; }
  };

  // The coach pages (docs/coach_pages_scope.md): one coach, five rooms. Home,
  // Games, Learn, Progress here; Play is the gold button below. Pattern
  // Training and the other drills fold into Learn's library. Only for a
  // player who can open Learn (user.learn_page) or has user.coach_pages.
  const coachNavigation = [
    { name: 'Home', href: '/home', icon: Home, bar: 'Home' },
    { name: 'Games', href: CURRICULUM_ROUTES.gameReview, icon: FlaskConical, bar: 'Games' },
    { name: 'Learn', href: '/learn', icon: BookOpen, bar: 'Learn' },
    { name: 'Progress', href: '/progress', icon: TrendingUp, bar: 'Progress' },
    ...watchNav,
    ...(isAcademyStaff() ? [{ name: 'Academy', href: '/academy', icon: Users }] : []),
  ];

  const navigation = user?.coach_pages || user?.learn_page ? coachNavigation : [
    { name: 'Home', href: '/home', icon: Home, bar: 'Home' },
    { name: 'Learn', href: personalCurriculumEnabled ? '/learn' : '/lab', icon: BookOpen, bar: 'Learn' },
    ...(personalCurriculumEnabled
      ? [{ name: 'Game Review', href: CURRICULUM_ROUTES.gameReview, icon: FlaskConical }]
      : []),
    // Pattern Training is a fully built, routed page (/training/prescribed,
    // App.js) that NOTHING in the frontend linked to - deep link only. Taken
    // from Meghanshu's New-Updation branch, which surfaced it top-level.
    // Ungated on purpose: the page does not depend on personalCurriculum.
    { name: 'Pattern Training', href: '/training/prescribed', icon: Target, bar: 'Train' },
    { name: 'Progress', href: '/progress', icon: TrendingUp, bar: 'Progress' },
    ...watchNav,
    // Academy staff only. Set by the academy page itself after the server
    // lists an academy for this account, so Layout makes no extra request.
    ...(isAcademyStaff() ? [{ name: 'Academy', href: '/academy', icon: Users }] : []),
  ];

  // Admin nav is locked to the owner email on top of the role check.
  // Server enforces the same rule.
  const ADMIN_EMAILS = new Set(['bhutramohit@gmail.com']);
  const isAdmin =
    (user?.role === 'super_admin' || user?.role === 'admin')
    && ADMIN_EMAILS.has((user?.email || '').trim().toLowerCase());
  const playTwo = usePageTwo("play_2", user?.user_id);
  const homeTwo = usePageTwo("home_2", user?.user_id);
  const homeThree = usePageTwo("home_3", user?.user_id);
  const myCoach = usePageTwo("my_coach", user?.user_id);
  // Opened from a My Coach step (scope piece 3): one link back to the same place.
  const fromMyCoach = new URLSearchParams(location.search).get("from") === "my-coach";
  const progressTwo = usePageTwo("progress_2", user?.user_id);
  const isActive = (href) => location.pathname === href ||
    (href === '/learn' && [
      '/training',
      '/openings',
      '/openings-overview',
      '/endgames',
      '/coach',
      '/focus',
    ].some((prefix) => location.pathname.startsWith(prefix))) ||
    (href === '/lab' && location.pathname.startsWith('/game/')) ||
    (href === '/lab' && location.pathname.startsWith('/lab/')) ||
    (href === CURRICULUM_ROUTES.gameReview && [
      '/game/',
      '/lab/game/',
      '/replay/',
    ].some((prefix) => location.pathname.startsWith(prefix))) ||
    (href === '/admin' && location.pathname.startsWith('/admin')) ||
    (href === '/review' && location.pathname.startsWith('/review'));

  /* The first Play with Coach is a gold call to action, so it reads as the
     selected item wherever you are. On any of the second pages that makes two
     things look current at once and the wrong one look chosen (4b, 10 Dec).
     There it is drawn as an ordinary link instead, so the only thing wearing
     the accent is the page you are on.

     It was /play-with-coach-2 alone until 10 Dec; the pictures of the three
     second pages side by side showed the gold still sitting on Play with
     Coach while you were reading Home 2 or Progress 2, which is the same
     mistake on two more pages. Today's pages are untouched by this: on /home
     or /progress the gold stays exactly as it is. */
  const PAGES_TWO = ['/home-2', '/home-3', '/my-coach', '/play-with-coach-2', '/progress-2'];
  const onCoachTwo = location.pathname === '/play-with-coach-2';
  const onPageTwo = PAGES_TWO.includes(location.pathname);

  const isReviewer = !!user?.is_reviewer;

  const handleLogout = async () => {
    const nativeToken = Capacitor.isNativePlatform()
      ? localStorage.getItem('session_token')
      : null;
    try {
      await fetch(`${API}/auth/logout`, {
        method: 'POST',
        credentials: 'include',
        headers: nativeToken ? { Authorization: `Bearer ${nativeToken}` } : {},
      });
      localStorage.removeItem('session_token');
      localStorage.removeItem('authToken');
      resetAnalyticsContext();
      navigate('/');
    } catch (e) {
      localStorage.removeItem('session_token');
      localStorage.removeItem('authToken');
      resetAnalyticsContext();
      navigate('/');
    }
  };

  const userName = user?.name || "User";
  const userEmail = user?.email || "";
  const userPicture = user?.picture || "";
  const userInitial = userName.charAt(0);

  return (
    <div className={`min-h-screen flex bg-background ${EXPERIENCE_V1_ENABLED ? "experience-v1" : ""}`}>
      <LiveGameBar notice={liveNotice} onClear={() => setLiveNotice(null)} />
      {/* ═══ Desktop Sidebar ═══ */}
      <aside
        className={`experience-sidebar hidden md:flex flex-col fixed left-0 top-0 h-full z-40 transition-all duration-300 sidebar-gradient ${
          sidebarCollapsed ? 'w-[68px]' : 'w-[240px]'
        }`}
      >
        {/* Logo */}
        <div className={`flex items-center h-16 px-4 ${sidebarCollapsed ? 'justify-center' : 'justify-between'}`}>
          <Link to="/home" className="flex min-h-[44px] items-center gap-3 group">
            <div className="experience-brand-mark w-9 h-9 rounded-xl flex items-center justify-center">
              <img src="/chessguru-logo.svg" alt="" className="h-7 w-7" />
            </div>
            {!sidebarCollapsed && (
              <span className="text-foreground font-heading font-bold text-[15px] tracking-tight">
                ChessGuru
              </span>
            )}
          </Link>
          {!sidebarCollapsed && (
            <button
              type="button"
              aria-label="Collapse sidebar"
              className="flex h-11 w-11 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-white/5 hover:text-foreground"
              onClick={() => setSidebarCollapsed(true)}
            >
              <ChevronLeft className="w-4 h-4" strokeWidth={1.5} />
            </button>
          )}
        </div>

        {/* Navigation */}
        <nav className="flex-1 py-4 px-3 space-y-1">
          {navigation.filter((item) => item.bar).map((item) => {
            const IconComponent = item.icon;
            const active = isActive(item.href);
            return (
              <Link key={item.href} to={item.href}>
                <div
                  className={`relative w-full flex min-h-[44px] items-center gap-3 px-3 py-2.5 rounded-lg transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${active
                    ? 'bg-primary/15 text-primary font-medium'
                    : 'text-muted-foreground hover:text-foreground hover:bg-white/5 dark:hover:bg-white/5'
                  }`}
                  data-testid={"nav-" + item.name.toLowerCase().replaceAll(" ", "-")}
                  title={sidebarCollapsed ? item.name : undefined}
                >
                  {active && (
                    <div className="absolute left-0 top-1/2 -translate-y-1/2 w-[3px] h-5 rounded-r-full bg-primary" />
                  )}
                  <IconComponent className={`w-[18px] h-[18px] flex-shrink-0 ${active ? 'text-primary' : ''}`} strokeWidth={active ? 2 : 1.5} />
                  {!sidebarCollapsed && <span className="text-[13px]">{item.name}</span>}
                </div>
              </Link>
            );
          })}

          {/* Play with Coach — Golden CTA */}
          <div className={`pt-5 ${sidebarCollapsed ? 'px-0' : 'px-0'}`}>
            <Link to="/play-with-coach">
              <div
                className={`relative w-full flex items-center gap-2.5 px-3 py-3 rounded-xl transition-all duration-200 hover:scale-[1.02] active:scale-[0.98] ${
                  sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                } ${onPageTwo
                  ? 'text-muted-foreground hover:text-foreground hover:bg-white/5'
                  : 'experience-coach-cta text-black font-semibold'}`}
                data-testid="nav-play-coach"
                title={sidebarCollapsed ? "Play with Coach" : undefined}
              >
                <Swords className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                {!sidebarCollapsed && <span className="text-[13px]">Play with Coach</span>}
              </div>
            </Link>
            {homeTwo && (
              <Link to="/home-2" aria-current={location.pathname === '/home-2' ? 'page' : undefined}>
                <div
                  className={`mt-2 w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/home-2' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-home-2"
                  title={sidebarCollapsed ? "Home 2" : undefined}
                >
                  <Home className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                  {!sidebarCollapsed && <span>Home 2</span>}
                </div>
              </Link>
            )}
            {homeThree && (
              <Link to="/home-3" aria-current={location.pathname === '/home-3' ? 'page' : undefined}>
                <div
                  className={`mt-2 w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/home-3' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-home-3"
                  title={sidebarCollapsed ? "Home 3" : undefined}
                >
                  <Home className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                  {!sidebarCollapsed && <span>Home 3</span>}
                </div>
              </Link>
            )}
            {myCoach && (
              <Link to="/my-coach" aria-current={location.pathname === '/my-coach' ? 'page' : undefined}>
                <div
                  className={`mt-2 w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/my-coach' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-my-coach"
                  title={sidebarCollapsed ? "My Coach" : undefined}
                >
                  <GraduationCap className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                  {!sidebarCollapsed && <span>My Coach</span>}
                </div>
              </Link>
            )}
            {playTwo && (
              <Link to="/play-with-coach-2" aria-current={onCoachTwo ? 'page' : undefined}>
                <div
                  className={`mt-2 w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/play-with-coach-2' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-play-coach-2"
                  title={sidebarCollapsed ? "Play with Coach 2" : undefined}
                >
                  <Swords className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                  {!sidebarCollapsed && <span>Play with Coach 2</span>}
                </div>
              </Link>
            )}
            {progressTwo && (
              <Link to="/progress-2">
                <div
                  className={`mt-2 w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/progress-2' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-progress-2"
                  title={sidebarCollapsed ? "Progress 2" : undefined}
                >
                  <TrendingUp className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={2} />
                  {!sidebarCollapsed && <span>Progress 2</span>}
                </div>
              </Link>
            )}
          </div>

          {isReviewer && (
            <div className="pt-2 space-y-1">
              <Link to="/review">
                <div
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/review' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-review"
                  title={sidebarCollapsed ? 'Review' : undefined}
                >
                  <Flag className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={1.5} />
                  {!sidebarCollapsed && <span>Review</span>}
                </div>
              </Link>
              <Link to="/review/authoring">
                <div
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${location.pathname === '/review/authoring' ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-review-authoring"
                  title={sidebarCollapsed ? 'Authoring' : undefined}
                >
                  <Flag className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={1.5} />
                  {!sidebarCollapsed && <span>Authoring</span>}
                </div>
              </Link>
            </div>
          )}

          {isAdmin && (
            <div className="pt-2">
              <Link to="/admin">
                <div
                  className={`w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-[13px] transition-all duration-200 ${
                    sidebarCollapsed ? 'justify-center px-2' : 'justify-start'
                  } ${isActive('/admin') ? 'bg-primary/15 text-primary' : 'text-muted-foreground hover:text-foreground hover:bg-white/5'}`}
                  data-testid="nav-admin"
                >
                  <Settings className="w-[18px] h-[18px] flex-shrink-0" strokeWidth={1.5} />
                  {!sidebarCollapsed && <span>Admin</span>}
                </div>
              </Link>
            </div>
          )}
        </nav>

        {/* Collapse toggle */}
        {sidebarCollapsed && (
          <div className="px-3 pb-2">
            <button className="w-full h-8 flex items-center justify-center text-muted-foreground hover:text-foreground transition-colors rounded-lg hover:bg-white/5"
              onClick={() => setSidebarCollapsed(false)}>
              <ChevronRight className="w-4 h-4" strokeWidth={1.5} />
            </button>
          </div>
        )}

        {/* Bottom */}
        <div className="p-3 space-y-1 border-t border-border/50">
          <button
            onClick={toggleTheme}
            className={`w-full flex min-h-[44px] items-center gap-3 px-3 py-2 text-muted-foreground hover:text-foreground hover:bg-white/5 transition-all rounded-lg ${sidebarCollapsed ? 'justify-center px-2' : 'justify-start'}`}
            data-testid="sidebar-theme-toggle"
          >
            {theme === "dark" ? <Sun className="w-[18px] h-[18px]" strokeWidth={1.5} /> : <Moon className="w-[18px] h-[18px]" strokeWidth={1.5} />}
            {!sidebarCollapsed && <span className="text-[13px]">{theme === "dark" ? "Light" : "Dark"}</span>}
          </button>

          <BoardSoundToggle label={!sidebarCollapsed} iconClass="w-[18px] h-[18px]" testId="sidebar-sound-toggle"
            className={`w-full flex min-h-[44px] items-center gap-3 px-3 py-2 text-muted-foreground hover:text-foreground hover:bg-white/5 transition-all rounded-lg ${sidebarCollapsed ? 'justify-center px-2' : 'justify-start'}`} />

          <Link to="/settings">
            <div className={`w-full flex min-h-[44px] items-center gap-3 px-3 py-2 text-muted-foreground hover:text-foreground hover:bg-white/5 transition-all rounded-lg ${sidebarCollapsed ? 'justify-center px-2' : 'justify-start'}`} data-testid="nav-settings">
              <Settings className="w-[18px] h-[18px]" strokeWidth={1.5} />
              {!sidebarCollapsed && <span className="text-[13px]">Settings</span>}
            </div>
          </Link>

          {/* User */}
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="ghost" className={`w-full gap-3 hover:bg-white/5 h-auto py-2 ${sidebarCollapsed ? 'justify-center px-2' : 'justify-start'}`} data-testid="user-menu-trigger">
                <div className="relative">
                  <Avatar className="h-8 w-8 ring-2 ring-primary/20">
                    <AvatarImage src={userPicture} alt={userName} />
                    <AvatarFallback className="text-xs font-bold bg-primary/20 text-primary">{userInitial}</AvatarFallback>
                  </Avatar>
                  <div className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-emerald-500 border-2 border-background" />
                </div>
                {!sidebarCollapsed && (
                  <div className="flex flex-col items-start min-w-0">
                    <span className="text-[13px] font-medium truncate max-w-[130px] text-foreground">{userName}</span>
                    <span className="text-[11px] text-muted-foreground truncate max-w-[130px]">{userEmail}</span>
                  </div>
                )}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" side="top" className="w-52">
              <div className="flex items-center gap-2 p-2">
                <Avatar className="h-8 w-8"><AvatarImage src={userPicture} alt={userName} /><AvatarFallback className="text-xs bg-primary/20 text-primary">{userInitial}</AvatarFallback></Avatar>
                <div className="flex flex-col min-w-0">
                  <span className="text-sm font-medium truncate">{userName}</span>
                  <span className="text-xs text-muted-foreground truncate">{userEmail}</span>
                </div>
              </div>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={handleLogout} className="text-destructive cursor-pointer focus:text-destructive" data-testid="menu-logout">
                <LogOut className="w-4 h-4 mr-2" /> Sign out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </aside>

      {/* ═══ Mobile Header ═══ */}
      <header className="experience-mobile-header md:hidden fixed top-0 left-0 right-0 z-50 border-b border-border/50 bg-background/90 backdrop-blur-xl">
        <div className="flex items-center justify-between h-14 px-4">
          <Link to="/home" className="flex min-h-[44px] items-center gap-2.5">
            <div className="experience-brand-mark w-8 h-8 rounded-xl flex items-center justify-center">
              <img src="/chessguru-logo.svg" alt="" className="h-6 w-6" />
            </div>
            <span className="font-heading font-bold text-sm text-foreground">ChessGuru</span>
          </Link>
          <div className="flex items-center gap-2">
            <BoardSoundToggle testId="mobile-sound-toggle"
              className="flex h-11 w-11 items-center justify-center rounded-md text-foreground hover:bg-accent" />
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="ghost" size="icon" className="h-11 w-11 relative" data-testid="notifications-bell">
                  <Bell className="w-4 h-4" />
                  {unreadCount > 0 && (
                    <span className="absolute -top-0.5 -right-0.5 w-4 h-4 experience-acid-badge text-[10px] font-bold text-black rounded-full flex items-center justify-center">
                      {unreadCount > 9 ? '9+' : unreadCount}
                    </span>
                  )}
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="w-72">
                <div className="flex items-center justify-between px-3 py-2 border-b border-border">
                  <span className="text-sm font-semibold">Notifications</span>
                  {unreadCount > 0 && (
                    <button onClick={markAllRead} className="text-xs text-muted-foreground hover:text-foreground flex items-center gap-1">
                      <CheckCheck className="w-3 h-3" /> Mark all read
                    </button>
                  )}
                </div>
                {notifications.length === 0 ? (
                  <div className="py-6 text-center text-muted-foreground text-sm">No notifications yet</div>
                ) : (
                  <div className="max-h-60 overflow-y-auto">
                    {notifications.slice(0, 5).map((notif, idx) => (
                      <div key={notif.id || idx} className={`px-3 py-2 border-b border-border last:border-0 cursor-pointer hover:bg-muted/50 transition-colors ${!notif.read ? 'bg-primary/5' : ''}`}
                        onClick={() => notif.action_url && navigate(notif.action_url)}>
                        <p className="text-sm font-medium">{notif.title}</p>
                        <p className="text-xs text-muted-foreground mt-0.5 line-clamp-1">{notif.message}</p>
                      </div>
                    ))}
                  </div>
                )}
              </DropdownMenuContent>
            </DropdownMenu>
            <Button variant="ghost" size="icon" aria-label={mobileMenuOpen ? "Close menu" : "Open menu"} className="h-11 w-11" onClick={() => setMobileMenuOpen(!mobileMenuOpen)} data-testid="mobile-menu-toggle">
              {mobileMenuOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
            </Button>
          </div>
        </div>
        <AnimatePresence>
          {mobileMenuOpen && (
            <motion.div initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }} transition={{ duration: 0.2 }} className="border-t border-border bg-card overflow-hidden">
              <nav className="flex flex-col p-3 gap-1">
                {navigation.map((item) => { const IconComponent = item.icon; const active = isActive(item.href); return (
                  <Link key={item.href} to={item.href} onClick={() => setMobileMenuOpen(false)}>
                    <Button variant={active ? "secondary" : "ghost"} className={`w-full justify-start gap-3 ${active ? 'bg-primary/10 text-primary' : ''}`} data-testid={"mobile-nav-" + item.name.toLowerCase().replaceAll(" ", "-")}>
                      <IconComponent className="w-4 h-4" /> {item.name}
                    </Button>
                  </Link>
                ); })}
                <div className="border-t border-border my-2" />
                <Link to="/play-with-coach" onClick={() => setMobileMenuOpen(false)}>
                  <Button
                    variant={onPageTwo ? "ghost" : undefined}
                    className={`w-full justify-start gap-3 ${onPageTwo
                      ? ''
                      : 'experience-coach-cta text-black font-semibold hover:opacity-90 border-0'}`}
                  >
                    <Swords className="w-4 h-4" /> Play with Coach
                  </Button>
                </Link>
                {homeTwo && (
                  <Link to="/home-2" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-home-2">
                      <Home className="w-4 h-4" /> Home 2
                    </Button>
                  </Link>
                )}
                {homeThree && (
                  <Link to="/home-3" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-home-3">
                      <Home className="w-4 h-4" /> Home 3
                    </Button>
                  </Link>
                )}
                {myCoach && (
                  <Link to="/my-coach" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-my-coach">
                      <GraduationCap className="w-4 h-4" /> My Coach
                    </Button>
                  </Link>
                )}
                {playTwo && (
                  <Link to="/play-with-coach-2" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-play-coach-2">
                      <Swords className="w-4 h-4" /> Play with Coach 2
                    </Button>
                  </Link>
                )}
                {progressTwo && (
                  <Link to="/progress-2" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-progress-2">
                      <TrendingUp className="w-4 h-4" /> Progress 2
                    </Button>
                  </Link>
                )}
                {isReviewer && (
                  <Link to="/review" onClick={() => setMobileMenuOpen(false)}>
                    <Button variant="ghost" className="w-full justify-start gap-3" data-testid="mobile-nav-review">
                      <Flag className="w-4 h-4" /> Review
                    </Button>
                  </Link>
                )}
                <div className="border-t border-border my-2" />
                <Button variant="ghost" onClick={toggleTheme} className="w-full justify-start gap-3">
                  {theme === "dark" ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />} {theme === "dark" ? "Light mode" : "Dark mode"}
                </Button>
                <Link to="/settings" onClick={() => setMobileMenuOpen(false)}>
                  <Button variant="ghost" className="w-full justify-start gap-3"><Settings className="w-4 h-4" /> Settings</Button>
                </Link>
                <Button variant="ghost" onClick={handleLogout} className="w-full justify-start gap-3 text-destructive"><LogOut className="w-4 h-4" /> Sign out</Button>
              </nav>
            </motion.div>
          )}
        </AnimatePresence>
      </header>

      {/* ═══ Main Content ═══ */}
      <main className={`experience-main flex-1 min-h-0 transition-all duration-300 ${sidebarCollapsed ? 'md:ml-[68px]' : 'md:ml-[240px]'} pt-14 md:pt-0 bg-background ${EXPERIENCE_V1_ENABLED ? 'pb-20 md:pb-0' : ''}`}>
        <div
          className={
            fullBleed
              ? "h-full min-h-0 flex flex-col"
              : `${EXPERIENCE_V1_ENABLED ? "max-w-[1440px]" : "max-w-6xl"} mx-auto px-4 sm:px-6 lg:px-8 py-6 md:py-8`
          }
        >
          <motion.div
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.25 }}
            className={fullBleed ? "flex-1 min-h-0 flex flex-col" : undefined}
          >
            {fromMyCoach && (
              <Link to="/my-coach" data-testid="back-to-my-coach"
                className={`${fullBleed ? "mx-4 mt-3 shrink-0 self-start" : "mb-4"} inline-flex min-h-[40px] items-center gap-1.5 text-note font-medium text-primary hover:underline`}>
                <ChevronLeft className="h-4 w-4" aria-hidden="true" /> Back to My Coach
              </Link>
            )}
            {children}
          </motion.div>
        </div>
      </main>

      {EXPERIENCE_V1_ENABLED && (
        <nav className="experience-mobile-nav md:hidden" aria-label="Primary navigation">
          {navigation.map((item) => {
            const IconComponent = item.icon;
            const active = isActive(item.href);
            return (
              <Link
                key={item.href}
                to={item.href}
                className={active ? "is-active" : ""}
                aria-current={active ? "page" : undefined}
              >
                <IconComponent aria-hidden="true" />
                <span>{item.bar}</span>
              </Link>
            );
          })}
          <Link
            to="/play-with-coach"
            /* On a second page it is an ordinary tile, like the sidebar's
               ordinary link: dimming the gold still left the gold. */
            className={`${onPageTwo ? '' : 'experience-mobile-coach'} ${location.pathname === '/play-with-coach' ? 'is-active' : ''}`}
            aria-current={location.pathname === '/play-with-coach' ? 'page' : undefined}
          >
            <Swords aria-hidden="true" />
            <span>Coach</span>
          </Link>
        </nav>
      )}
    </div>
  );
};

export default Layout;
