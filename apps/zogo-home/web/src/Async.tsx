import type { ReactElement, ReactNode } from "react";
import { RegionEmpty, RemoteView } from "@zogo/ui";
import type { AsyncState } from "./useAsync";

/**
 * One data region: exactly one of loading, error, empty or success (see RemoteView in @zogo/ui).
 * Keeps Home's wording ("Loading x", "Could not load x") in one place.
 */
export function AsyncView<T>(props: {
  readonly state: AsyncState<T>;
  readonly label: string;
  readonly onRetry: () => void;
  /** Return true when the loaded data is empty. */
  readonly isEmpty?: (data: T) => boolean;
  readonly empty: { readonly title: string; readonly description: ReactNode };
  readonly headingLevel?: 2 | 3;
  readonly children: (data: T) => ReactNode;
}): ReactElement {
  const level = props.headingLevel ?? 2;
  return (
    <RemoteView
      state={props.state}
      onRetry={props.onRetry}
      loadingLabel={`Loading ${props.label}`}
      errorTitle={`Could not load ${props.label}`}
      headingLevel={level}
      empty={(data) =>
        props.isEmpty?.(data) === true ? (
          <RegionEmpty headingLevel={level} title={props.empty.title} description={props.empty.description} />
        ) : null
      }
    >
      {props.children}
    </RemoteView>
  );
}
