import React from "react";
import { Button } from "@/components/ui/button";

// Clock practice: after each try, the next position of the run, or at the
// end one plain line about the run (words from the server, no numbers; the
// most/some/none rule is services/clock_practice.end_key).
const ClockRunStep = ({ objective, onNext }) => {
  const run = objective?.run || [];
  const index = objective?.index || 0;
  if (index < run.length - 1) {
    return (
      <Button size="sm" className="mt-2.5" onClick={onNext} data-testid="clock-next">
        Next position
      </Button>
    );
  }
  const codes = objective?.results || [];
  const good = codes.filter((c) => c === "safe_fast").length;
  const key = codes.length && good * 2 > codes.length ? "most" : good ? "some" : "none";
  const line = objective?.endLines?.[key];
  return line ? (
    <p className="text-note leading-relaxed text-foreground mt-2.5 font-medium" data-testid="clock-end">
      {line}
    </p>
  ) : null;
};

export default ClockRunStep;
