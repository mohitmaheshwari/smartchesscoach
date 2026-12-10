import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";

/** Resigning ends the game for good, and on a phone its button is a thumb's
 *  width from Flip. It is asked about once before it happens. */
const ResignConfirm = ({ open, onOpenChange, onResign }) => (
  <AlertDialog open={open} onOpenChange={onOpenChange}>
    <AlertDialogContent className="w-[calc(100%-2rem)] max-w-sm rounded-2xl sm:rounded-2xl" data-testid="resign-confirm">
      <AlertDialogHeader>
        <AlertDialogTitle>Resign this game?</AlertDialogTitle>
        <AlertDialogDescription className="text-base">
          The game will end and count as a loss.
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel className="h-11 rounded-xl border-0 bg-foreground text-base text-background hover:bg-foreground hover:text-background">Keep playing</AlertDialogCancel>
        <AlertDialogAction className="h-11 rounded-xl border border-border bg-transparent text-base text-foreground hover:bg-muted" onClick={onResign} data-testid="resign-confirm-yes">
          Resign
        </AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
);

export default ResignConfirm;
