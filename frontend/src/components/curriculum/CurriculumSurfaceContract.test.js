import fs from "fs";
import path from "path";

const source = (relativePath) => fs.readFileSync(
  path.join(process.cwd(), "src", relativePath),
  "utf8"
);

test("Lab, Progress, Game Review, and Play with Coach use one curriculum state projection", () => {
  const surfaces = {
    "pages/Dashboard.jsx": 'surface="lab"',
    "pages/AllGames.jsx": 'surface="game_review"',
    "components/coach/CoachPlaySetup.jsx": 'surface="play_with_coach"',
  };

  Object.entries(surfaces).forEach(([file, marker]) => {
    const text = source(file);
    expect(text).toContain("CurriculumStateStrip");
    expect(text).toContain(marker);
  });

  const progress = source("pages/UnifiedProgress.jsx");
  // CHANGED 2026-12-09. Progress names what the coach is working on from
  // services.coaching_objective (through /progress/student), the same answer
  // Home and Learn show, so it no longer asks the curriculum for a second one.
  expect(progress).toContain("/progress/student");
  expect(progress).not.toContain("loadPersonalCurriculum");
  expect(progress).not.toContain("CurriculumStateStrip");
});

test("legacy Play with Coach exposes all three evidence intents and sends the choice", () => {
  const setup = source("components/coach/CoachPlaySetup.jsx");
  const page = source("pages/CoachPlay.jsx");

  expect(setup).toContain('data-testid="evidence-mode-practice"');
  expect(setup).toContain('data-testid="evidence-mode-checkpoint"');
  expect(setup).toContain('data-testid="evidence-mode-just-play"');
  expect(page).toContain("requestBody.evidence_mode =");
  expect(page).toContain('requestBody.experience_version = "unified_v1"');
});

test("mobile Play with Coach keeps its fixed coach sheet viewport-anchored", () => {
  const theme = source("styles/pwc-theme.css");

  expect(theme).toMatch(
    /@media \(max-width: 1023px\)[\s\S]*?\.pwc-shell\s*{\s*transform: none !important;/
  );
});
