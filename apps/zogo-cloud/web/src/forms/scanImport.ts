/**
 * Logic of the scan-import form. The file is read as bytes and sent unchanged; it is never
 * parsed, previewed or rendered. Messages come from the API's own error envelope and never
 * echo submitted values.
 */
import { useApiClient } from "@zogo/ui";
import { useCallback, useRef, useState, type FormEvent } from "react";
import { parseScanImport, type ScanImport } from "../cloud/model";
import { mapFormFailure } from "./errors";
import { SCAN_IMPORT_SENDS_GENERATED_AT, buildScanImportRequest, type ScanFormat } from "./requests";
import { formatBytes, validateGeneratedAt, validateScanFileSize } from "./validators";

export const SCAN_FORMATS_ALL: readonly ScanFormat[] = ["sarif", "pip_audit", "npm_audit"];

export const SCAN_FORMAT_LABELS: Readonly<Record<ScanFormat, string>> = {
  sarif: "SARIF",
  pip_audit: "pip-audit JSON",
  npm_audit: "npm audit JSON",
};

export const SCAN_FILE_ACCEPT = ".json,.sarif";
export const NO_TIMESTAMP_NOTE = "This format carries no timestamp. If you know when the file was produced, enter it; otherwise it is recorded as unknown.";
export const SCAN_IMPORT_SCOPE_NOTE = "ZOGO imports results produced by tools you run. The file is sent as it is and is not shown or parsed in the browser.";

export type ImportStatus = "idle" | "pending" | "success" | "error";

export interface ImportSummary {
  readonly message: string;
  readonly correlationId?: string | undefined;
  readonly code?: string | undefined;
  /** JSON path and reason pairs of `scan_import_invalid`; never submitted values. */
  readonly details: readonly { readonly path: string; readonly reason: string }[];
}

export interface ScanImportForm {
  readonly formats: readonly ScanFormat[];
  readonly format: ScanFormat;
  readonly fileName: string | null;
  readonly fileSize: number | null;
  readonly generatedAt: string;
  /** True when the format has no embedded timestamp and the route accepts one. */
  readonly showGeneratedAt: boolean;
  readonly status: ImportStatus;
  readonly errors: Readonly<Record<string, string>>;
  readonly summary: ImportSummary | null;
  readonly result: ScanImport | null;
  readonly focusSignal: number;
  /** Changes after each success so the file input is emptied. */
  readonly inputKey: number;
  readonly setFormat: (value: ScanFormat) => void;
  readonly setFile: (file: File | null) => void;
  readonly setGeneratedAt: (value: string) => void;
  readonly submit: (event?: FormEvent) => Promise<void>;
}

const IMPORT_FIELDS: readonly string[] = ["format", "format_name", "generated_at"];

async function readBytes(file: File): Promise<ArrayBuffer> {
  if (typeof file.arrayBuffer === "function") return file.arrayBuffer();
  return new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => (reader.result instanceof ArrayBuffer ? resolve(reader.result) : reject(new Error("read")));
    reader.onerror = () => reject(new Error("read"));
    reader.readAsArrayBuffer(file);
  });
}

export function useScanImport(
  repositoryId: string,
  maxScanBytes: number,
  allowedFormats: readonly string[],
  onImported?: () => void,
): ScanImportForm {
  const client = useApiClient();
  const formats = SCAN_FORMATS_ALL.filter((item) => allowedFormats.includes(item));
  const [chosen, setChosen] = useState<ScanFormat | null>(null);
  const format = chosen !== null && formats.includes(chosen) ? chosen : (formats[0] ?? "sarif");
  const [file, setFileState] = useState<File | null>(null);
  const [generatedAt, setGeneratedAtState] = useState("");
  const [status, setStatus] = useState<ImportStatus>("idle");
  const [errors, setErrors] = useState<Readonly<Record<string, string>>>({});
  const [summary, setSummary] = useState<ImportSummary | null>(null);
  const [result, setResult] = useState<ScanImport | null>(null);
  const [focusSignal, setFocusSignal] = useState(0);
  const [inputKey, setInputKey] = useState(0);
  const pending = useRef(false);

  const showGeneratedAt = SCAN_IMPORT_SENDS_GENERATED_AT && format !== "sarif";

  const fail = useCallback((next: Readonly<Record<string, string>>, message: string) => {
    setErrors(next);
    setSummary({ message, details: [] });
    setStatus("error");
    setFocusSignal((value) => value + 1);
  }, []);

  const submit = useCallback(
    async (event?: FormEvent): Promise<void> => {
      event?.preventDefault();
      if (pending.current) return;
      if (file === null) {
        fail({ file: "Choose a scan file." }, "Choose a scan file. Nothing was sent.");
        return;
      }
      const sizeIssue = validateScanFileSize(file.size, maxScanBytes);
      if (sizeIssue !== null) {
        fail({ file: sizeIssue.message }, "The file was not sent.");
        return;
      }
      const stamp = showGeneratedAt ? generatedAt.trim() : "";
      const stampIssue = validateGeneratedAt(stamp);
      if (stampIssue !== null) {
        fail({ generated_at: stampIssue.message }, "Check the field marked below. Nothing was sent.");
        return;
      }
      pending.current = true;
      setStatus("pending");
      setErrors({});
      setSummary(null);
      setResult(null);
      try {
        const bytes = await readBytes(file);
        if (validateScanFileSize(bytes.byteLength, maxScanBytes) !== null) {
          fail({ file: `The file is larger than the ${formatBytes(maxScanBytes)} limit.` }, "The file was not sent.");
          return;
        }
        const request = buildScanImportRequest({ repositoryId, format, generatedAt: stamp, bytes });
        const { "Content-Type": contentType = "application/json", ...headers } = request.headers;
        const imported = await client.request(request.path, {
          method: request.method,
          rawBody: { data: request.rawBody, contentType },
          headers,
          parse: parseScanImport,
        });
        setResult(imported);
        setStatus("success");
        setFileState(null);
        setGeneratedAtState("");
        setInputKey((value) => value + 1);
        onImported?.();
      } catch (error) {
        const failure = mapFormFailure(error, IMPORT_FIELDS);
        setErrors(failure.fields);
        setSummary({ message: failure.message, correlationId: failure.correlationId, code: failure.code, details: failure.scanDetails });
        setStatus("error");
        setFocusSignal((value) => value + 1);
      } finally {
        pending.current = false;
      }
    },
    [client, fail, file, format, generatedAt, maxScanBytes, onImported, repositoryId, showGeneratedAt],
  );

  return {
    formats,
    format,
    fileName: file?.name ?? null,
    fileSize: file?.size ?? null,
    generatedAt,
    showGeneratedAt,
    status,
    errors,
    summary,
    result,
    focusSignal,
    inputKey,
    setFormat: (value) => {
      setChosen(value);
      setErrors({});
    },
    setFile: (next) => {
      setFileState(next);
      setErrors({});
    },
    setGeneratedAt: (value) => {
      setGeneratedAtState(value);
      setErrors({});
    },
    submit,
  };
}
