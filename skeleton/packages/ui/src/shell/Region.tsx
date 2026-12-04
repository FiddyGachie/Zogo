import type { ReactElement, ReactNode } from "react";
import { EmptyState, ErrorState, LoadingState } from "../components/States";

/** Result of one data request: loading, failed, or loaded. */
export type RemoteState<T> =
  | { readonly status: "loading" }
  | { readonly status: "error"; readonly error: unknown }
  | { readonly status: "success"; readonly data: T };

export type RegionHeading = 2 | 3 | 4;

export type RegionStateKind = "loading" | "error" | "empty" | "success";

export interface RemoteViewProps<T> {
  readonly state: RemoteState<T>;
  readonly onRetry: () => void;
  readonly loadingLabel: string;
  readonly errorTitle: string;
  /** Heading level of the error/empty state; one below the enclosing heading. Default 2. */
  readonly headingLevel?: RegionHeading;
  /** Return an element to show the empty state, or null when data should render. */
  readonly empty: (data: T) => ReactElement | null;
  readonly children: (data: T) => ReactNode;
}

/**
 * Every data region goes through here, so it renders exactly one of loading (role=status,
 * aria-busy), error (role=alert), empty or success. `data-region-state` names the one shown.
 */
export function RemoteView<T>(props: RemoteViewProps<T>): ReactElement {
  const { state } = props;
  let kind: RegionStateKind;
  let body: ReactNode;
  if (state.status === "loading") {
    kind = "loading";
    body = <LoadingState label={props.loadingLabel} skeletons={1} />;
  } else if (state.status === "error") {
    kind = "error";
    const error = state.error instanceof Error ? state.error : "The request failed.";
    body = <ErrorState title={props.errorTitle} error={error} onRetry={props.onRetry} headingLevel={props.headingLevel ?? 2} />;
  } else {
    const empty = props.empty(state.data);
    kind = empty === null ? "success" : "empty";
    body = empty ?? props.children(state.data);
  }
  return (
    <div className="zogo-region" data-region-state={kind}>
      {body}
    </div>
  );
}

export interface RegionEmptyProps {
  readonly title: string;
  readonly description: ReactNode;
  readonly action?: ReactNode;
  readonly headingLevel: RegionHeading;
}

/** Empty state helper with the region's heading level. */
export function RegionEmpty(props: RegionEmptyProps): ReactElement {
  return (
    <EmptyState
      headingLevel={props.headingLevel}
      title={props.title}
      description={props.description}
      {...(props.action === undefined ? {} : { action: props.action })}
    />
  );
}
