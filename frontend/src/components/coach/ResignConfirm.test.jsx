import React, { act } from "react";
import { createRoot } from "react-dom/client";

import ResignConfirm from "./ResignConfirm";

jest.mock("@/components/ui/alert-dialog", () => {
  const Box = ({ children }) => <div>{children}</div>;
  const Btn = ({ children, ...p }) => <button {...p}>{children}</button>;
  return {
    AlertDialog: ({ open, children }) => (open ? <div>{children}</div> : null),
    AlertDialogContent: Box, AlertDialogHeader: Box, AlertDialogFooter: Box,
    AlertDialogTitle: Box, AlertDialogDescription: Box,
    AlertDialogCancel: Btn, AlertDialogAction: Btn,
  };
}, { virtual: true });

test("nothing is resigned until the student says yes", () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  const host = document.createElement("div");
  const root = createRoot(host);
  const onResign = jest.fn();
  act(() => root.render(<ResignConfirm open={false} onResign={onResign} />));
  expect(host.textContent).toBe("");
  act(() => root.render(<ResignConfirm open onResign={onResign} />));
  expect(host.textContent).toContain("Resign this game?");
  expect(onResign).not.toHaveBeenCalled();
  act(() => host.querySelector('[data-testid="resign-confirm-yes"]').click());
  expect(onResign).toHaveBeenCalledTimes(1);
  act(() => root.unmount());
});
