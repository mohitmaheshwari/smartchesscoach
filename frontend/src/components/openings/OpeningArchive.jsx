/**
 * The two things at the bottom of /openings that must stay reachable and must
 * not dominate: the full record of results, and every lesson in the library.
 * Both load only when the student opens them.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown } from "lucide-react";
import { API } from "@/App";
import { isNamedOpening, oncePerName } from "@/components/openings/openingNames";

function Fold({ title, note, open, onToggle, testid, children }) {
  return (
    <section className="border-t border-border" data-testid={testid}>
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center justify-between gap-4 py-5 text-left"
      >
        <span>
          <span className="block font-heading text-lead font-semibold text-foreground">{title}</span>
          <span className="block text-note text-muted-foreground">{note}</span>
        </span>
        <ChevronDown
          className={`h-5 w-5 shrink-0 text-muted-foreground transition-transform duration-200 ${
            open ? "rotate-180" : ""
          }`}
        />
      </button>
      {open && <div className="pb-8">{children}</div>}
    </section>
  );
}

function useOnOpen(open, path) {
  const [state, setState] = useState({ data: null, failed: false });
  const { data } = state;
  useEffect(() => {
    if (!open || data) return undefined;
    let live = true;
    fetch(`${API}${path}`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d) => live && setState({ data: d, failed: false }))
      .catch(() => live && setState({ data: null, failed: true }));
    return () => {
      live = false;
    };
  }, [open, path, data]);
  return state;
}

function Waiting({ failed }) {
  return (
    <p className="text-note text-muted-foreground">
      {failed ? "This did not load. Close it and open it again." : "Loading…"}
    </p>
  );
}

function Record({ title, rows }) {
  if (!rows.length) return null;
  const num = "w-[3.25rem] py-1.5 text-right";
  return (
    <div className="min-w-0">
      <h4 className="text-body font-semibold">{title}</h4>
      <table className="mt-2 w-full table-fixed text-note">
        <thead className="text-left text-muted-foreground">
          <tr>
            <th className="py-1.5 font-medium">Opening</th>
            <th className={`${num} font-medium`}>Games</th>
            <th className={`${num} font-medium`}>Won</th>
            <th className={`${num} font-medium`}>Drawn</th>
            <th className={`${num} font-medium`}>Lost</th>
          </tr>
        </thead>
        <tbody className="tabular-nums">
          {rows.map((o, i) => (
            <tr key={`${o.name}-${i}`} className="border-t border-border/60 align-top">
              <td className="py-1.5 pr-3">{isNamedOpening(o.name) ? o.name : "No opening name"}</td>
              <td className={num}>{o.games_played || 0}</td>
              <td className={num}>{o.wins || 0}</td>
              <td className={num}>{o.draws || 0}</td>
              <td className={num}>{o.losses || 0}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function LessonList({ title, lessons }) {
  if (!lessons.length) return null;
  return (
    <div>
      <h4 className="text-body font-semibold">{title}</h4>
      <ul className="mt-1 gap-x-10 sm:columns-2">
        {lessons.map((l) => (
          <li key={l.key} className="break-inside-avoid">
            <Link
              to={`/openings/${l.key}?player_color=${l.color === "black" ? "black" : "white"}`}
              className="block py-2.5 text-body text-foreground/90 hover:underline"
            >
              {l.name}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function OpeningArchive({ hasGames, openLibrary }) {
  const [stats, setStats] = useState(false);
  const [library, setLibrary] = useState(Boolean(openLibrary));
  const record = useOnOpen(stats, "/openings/repertoire");
  const lessons = useOnOpen(library, "/openings/library");
  const all = oncePerName(lessons.data?.openings);

  return (
    <div className="mt-12 sm:mt-16">
      {hasGames && (
        <Fold
          title="All your results"
          note="Every opening you have played, with wins and losses."
          open={stats}
          onToggle={() => setStats((v) => !v)}
          testid="opening-statistics"
        >
          {record.data ? (
            <div className="grid items-start gap-x-14 gap-y-8 lg:grid-cols-2">
              <Record title="With White" rows={record.data.white_repertoire || []} />
              <Record title="With Black" rows={record.data.black_repertoire || []} />
            </div>
          ) : (
            <Waiting failed={record.failed} />
          )}
        </Fold>
      )}
      <Fold
        title="Opening library"
        note="Every lesson, if you want to look around."
        open={library}
        onToggle={() => setLibrary((v) => !v)}
        testid="opening-library"
      >
        {lessons.data ? (
          <div className="grid items-start gap-x-14 gap-y-8 lg:grid-cols-2">
            <LessonList title="Openings for White" lessons={all.filter((l) => l.color !== "black")} />
            <LessonList title="Openings for Black" lessons={all.filter((l) => l.color === "black")} />
          </div>
        ) : (
          <Waiting failed={lessons.failed} />
        )}
      </Fold>
    </div>
  );
}
