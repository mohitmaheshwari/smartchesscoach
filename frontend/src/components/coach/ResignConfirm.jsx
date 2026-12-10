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
    <AlertDialogContent className="max-w-sm" data-testid="resign-confirm">
      <AlertDialogHeader>
        <AlertDialogTitle>Resign this game?</AlertDialogTitle>
        <AlertDialogDescription className="text-base">
          The game will end and count as a loss.
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogCancel className="h-11">Keep playing</AlertDialogCancel>
        <AlertDialogAction className="h-11" onClick={onResign} data-testid="resign-confirm-yes">
          Resign
        </AlertDialogAction>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
);

export default ResignConfirm;
