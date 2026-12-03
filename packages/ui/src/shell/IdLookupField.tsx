import { useState, type FormEvent, type ReactElement, type ReactNode } from "react";
import { Field } from "../components/Field";
import { isUuid } from "../ids";
import { Icon } from "./Icon";

export interface IdLookupFieldProps {
  readonly label: string;
  readonly hint?: ReactNode;
  readonly submitLabel: string;
  /** Receives the trimmed, lower-cased ID only after it passed `isUuid`. */
  readonly onSubmit: (id: string) => void;
  /** Message shown when the value is not a UUID. */
  readonly invalidMessage?: string;
}

/**
 * Inline "open by ID" form: input and submit button on one row. The value is checked with
 * `isUuid` before `onSubmit` runs, so callers can safely put it in a path. Errors are shown
 * inline and linked to the input with `aria-describedby` and `aria-invalid`.
 */
export function IdLookupField({
  label,
  hint,
  submitLabel,
  onSubmit,
  invalidMessage = "Enter a valid ID in UUID format.",
}: IdLookupFieldProps): ReactElement {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | undefined>(undefined);

  function submit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();
    const id = value.trim();
    if (!isUuid(id)) {
      setError(invalidMessage);
      return;
    }
    setError(undefined);
    onSubmit(id.toLowerCase());
  }

  return (
    <form className="zogo-lookup" onSubmit={submit} noValidate>
      <Field label={label} hint={hint} error={error}>
        {(control) => (
          <div className="zogo-lookup__row">
            <input
              {...control}
              className="zogo-control"
              value={value}
              onChange={(event) => setValue(event.target.value)}
              autoComplete="off"
              spellCheck={false}
            />
            <button type="submit" className="zogo-button" data-variant="secondary">
              <span>{submitLabel}</span>
              <Icon name="arrow_forward" />
            </button>
          </div>
        )}
      </Field>
    </form>
  );
}
