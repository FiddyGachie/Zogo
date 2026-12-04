import { IdLookupField, useNavigate } from "@zogo/ui";
import type { ReactElement, ReactNode } from "react";

export interface IdLookupProps {
  readonly label: string;
  readonly hint?: ReactNode;
  /** Route prefix, e.g. `/missions`. The validated ID is appended. */
  readonly basePath: string;
  readonly submitLabel: string;
}

/** Opens a record by ID. `IdLookupField` validates the UUID before it is placed in a path. */
export function IdLookup({ label, hint, basePath, submitLabel }: IdLookupProps): ReactElement {
  const navigate = useNavigate();
  return <IdLookupField label={label} hint={hint} submitLabel={submitLabel} onSubmit={(id) => navigate(`${basePath}/${id}`)} />;
}
