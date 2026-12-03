import {
  useId,
  type InputHTMLAttributes,
  type ReactElement,
  type ReactNode,
  type Ref,
  type SelectHTMLAttributes,
} from "react";
import { cx } from "./cx";

export interface ControlProps {
  readonly id: string;
  readonly "aria-describedby": string | undefined;
  readonly "aria-invalid": true | undefined;
  readonly required: boolean | undefined;
}

export interface FieldProps {
  readonly label: ReactNode;
  readonly hint?: ReactNode;
  /** When set, the control is marked invalid and the message is linked via aria-describedby. */
  readonly error?: ReactNode;
  readonly required?: boolean;
  /** Render the control with the supplied accessibility props spread onto it. */
  readonly children: (control: ControlProps) => ReactNode;
}

/** Label + control + hint + error, wired together with ids. */
export function Field({ label, hint, error, required, children }: FieldProps): ReactElement {
  const base = useId();
  const hintId = `${base}-hint`;
  const errorId = `${base}-error`;
  const hasError = error !== undefined && error !== null && error !== false && error !== "";
  const describedBy = [hint !== undefined ? hintId : null, hasError ? errorId : null].filter(Boolean).join(" ");
  return (
    <div className="zogo-field">
      <label className="zogo-field__label" htmlFor={base}>
        {label}
        {required === true ? <span aria-hidden="true"> *</span> : null}
      </label>
      {hint !== undefined ? (
        <p className="zogo-field__hint" id={hintId}>
          {hint}
        </p>
      ) : null}
      {children({
        id: base,
        "aria-describedby": describedBy === "" ? undefined : describedBy,
        "aria-invalid": hasError ? true : undefined,
        required: required === true ? true : undefined,
      })}
      {hasError ? (
        <p className="zogo-field__error" id={errorId}>
          {error}
        </p>
      ) : null}
    </div>
  );
}

type FieldWrapperProps = Pick<FieldProps, "label" | "hint" | "error" | "required">;

export interface InputProps extends FieldWrapperProps, Omit<InputHTMLAttributes<HTMLInputElement>, "required" | "id"> {
  readonly inputRef?: Ref<HTMLInputElement>;
}

export function Input({ label, hint, error, required, inputRef, className, ...rest }: InputProps): ReactElement {
  return (
    <Field label={label} hint={hint} error={error} required={required === true}>
      {(control) => <input {...rest} {...control} ref={inputRef} className={cx("zogo-control", className)} />}
    </Field>
  );
}

export interface SelectProps
  extends FieldWrapperProps,
    Omit<SelectHTMLAttributes<HTMLSelectElement>, "required" | "id"> {
  readonly children: ReactNode;
}

export function Select({ label, hint, error, required, className, children, ...rest }: SelectProps): ReactElement {
  return (
    <Field label={label} hint={hint} error={error} required={required === true}>
      {(control) => (
        <select {...rest} {...control} className={cx("zogo-control", className)}>
          {children}
        </select>
      )}
    </Field>
  );
}
