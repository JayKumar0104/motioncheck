/** A button that starts a job or writes a report. It is off, with the reason, when this server only shows (workflow/viewerOnly.ts). */
import type { ComponentProps } from "react";
import { useStore } from "../../store";
import { viewerOnlyDisabled } from "../../workflow/viewerOnly";
import { Button, IconButton } from "./controls";

export const useJobLock = (): string | null => useStore((s) => viewerOnlyDisabled(s.health));

export function JobButton({ disabledReason, ...rest }: ComponentProps<typeof Button>) {
  return <Button {...rest} disabledReason={useJobLock() ?? disabledReason} />;
}

export function JobIconButton({ disabledReason, ...rest }: ComponentProps<typeof IconButton>) {
  return <IconButton {...rest} disabledReason={useJobLock() ?? disabledReason} />;
}
