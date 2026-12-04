import { ActionLink } from "@zogo/ui";
import type { ReactElement } from "react";
import { useRepositories } from "../cloud/data";

/**
 * "Import scan file" call to action. The import form lives on `/repositories/:repositoryId`, so
 * the link goes there when the workspace has exactly one repository and to the list otherwise.
 */
export function ImportScanLink(): ReactElement {
  const { state } = useRepositories();
  const only = state.status === "success" && state.data.length === 1 ? state.data[0] : undefined;
  const to = only === undefined ? "/repositories" : `/repositories/${only.repository_id}`;
  return (
    <ActionLink to={to} variant="secondary" icon="upload_file" arrow={false}>
      Import scan file
    </ActionLink>
  );
}
