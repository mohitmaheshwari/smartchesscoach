/**
 * /onboarding — "connect your games".
 *
 * The same lesson as /welcome, opened at that step. Kept as its own address
 * because the app, and emails already sent, link to it. It never redirects a
 * student who has finished onboarding: this is also where an interrupted
 * import is retried.
 */
import ActivationHub from "@/pages/ActivationHub";

export default function Onboarding() {
  return <ActivationHub startAt="connect" />;
}
