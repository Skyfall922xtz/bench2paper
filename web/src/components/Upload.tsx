import { ArrowRight, ChevronDown, CircleAlert, FileSpreadsheet, LoaderCircle, UploadCloud, X } from "lucide-react";
import { useDropzone } from "react-dropzone";

import { useLanguage } from "../language";
import { isStandaloneDemo } from "../standalone";
import { templates } from "../model";
import type { SchemaClarification, Template } from "../model";

const maxFiles = 8;
const maxFileSize = 32 * 1024 * 1024;
const maxTotalSize = 80 * 1024 * 1024;

const acceptedTypes = {
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
  "text/csv": [".csv"],
  "text/tab-separated-values": [".tsv"],
  "text/plain": [".txt"],
};

function fileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export interface UploadProblem {
  file: string;
  message: string;
}

interface UploadProps {
  files: File[];
  template: Template;
  pending: boolean;
  loadingDemo: boolean;
  clarification?: SchemaClarification;
  onFiles: (files: File[]) => void;
  onError: (error: UploadProblem[] | null) => void;
  onTemplate: (template: Template) => void;
  onRun: () => void;
  onLoadDemo: () => void;
}

export function Upload({ files, template, pending, loadingDemo, clarification, onFiles, onError, onTemplate, onRun, onLoadDemo }: UploadProps) {
  const { t } = useLanguage();
  const locked = pending || loadingDemo;
  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    accept: acceptedTypes,
    maxSize: maxFileSize,
    disabled: locked,
    noClick: true,
    noKeyboard: true,
    onDrop(accepted, rejected) {
      const uniqueFiles = new Map(files.map(file => [file.name, file]));
      const messages = rejected.flatMap(({ file, errors }) => errors.map(error => ({
        file: file.name,
        message: error.code === "file-too-large" ? "exceeds the 32 MiB file limit"
          : error.code === "file-invalid-type" ? "unsupported file type" : error.message,
      })));
      let bytes = files.reduce((total, file) => total + file.size, 0);
      for (const file of accepted) {
        if (!file.size) {
          messages.push({ file: file.name, message: "the file is empty" });
          continue;
        }
        const previous = uniqueFiles.get(file.name);
        if (!previous && uniqueFiles.size === maxFiles) {
          messages.push({ file: file.name, message: "at most eight files per analysis" });
          continue;
        }
        const nextBytes = bytes - (previous?.size ?? 0) + file.size;
        if (nextBytes > maxTotalSize) {
          messages.push({ file: file.name, message: "the analysis would exceed the 80 MiB upload limit" });
          continue;
        }
        uniqueFiles.set(file.name, file);
        bytes = nextBytes;
      }
      onFiles([...uniqueFiles.values()]);
      onError(messages.length ? messages : null);
    },
  });

  return (
    <section id="sources" className="panel upload-panel" aria-labelledby="upload-heading">
      <div className="panel-heading">
        <span className="panel-icon"><UploadCloud size={19} /></span>
        <div>
          <h2 id="upload-heading">{t("Source files")}</h2>

        </div>
      </div>

      <div
        {...getRootProps({ className: `dropzone ${isDragActive ? "dropzone-active" : ""}` })}
        aria-busy={locked}
      >
        <input {...getInputProps({ "aria-label": t("Upload instrument files") })} />
        <FileSpreadsheet className="dropzone-icon" size={23} aria-hidden="true" />
        <div className="dropzone-copy">
          <p className="dropzone-title">{t(isDragActive ? "Release to add files" : "Drop instrument files here")}</p>
          <p className="formats">CSV, TSV, TXT, XLSX</p>
        </div>
        <button className="button button-neutral" type="button" onClick={open} disabled={locked}>{t("Browse files")}</button>
      </div>

      {clarification ? (
        <div className="schema-notice" role="alert">
          <CircleAlert size={17} aria-hidden="true" />
          <div>
            <h3>{t("Check the column headers")}</h3>
            <p>{t("The role or unit for column {column} in {file} needs clarification.", {
              column: clarification.column, file: clarification.file,
            })}</p>
            <p>{t("Check that the file has a header row with descriptive names and units for measurement columns. Save the corrected file and upload it again.")}</p>
          </div>
        </div>
      ) : null}

      {files.length ? (
        <ul className="file-list" aria-label={t("Selected files")}>
          {files.map(file => (
            <li key={file.name}>
              <FileSpreadsheet size={16} />
              <span className="file-name" title={file.name}>{file.name}</span>
              <span className="file-size">{fileSize(file.size)}</span>
              <button
                type="button"
                className="icon-button"
                aria-label={t("Remove {file}", { file: file.name })}
                onClick={() => {
                  onFiles(files.filter(entry => file.name !== entry.name));
                  onError(null);
                }}
                disabled={locked}
              ><X size={15} /></button>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="upload-actions">
        <label className="template-field">
          <span>{t("Journal template")}</span>
          <div className="select-wrap">
            <select value={template} onChange={event => onTemplate(event.target.value as Template)} disabled={locked}>
              {templates.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
            </select>
            <ChevronDown size={15} aria-hidden="true" />
          </div>
        </label>
        <button
          type="button"
          className="button button-primary run-button"
          onClick={onRun}
          disabled={locked || !files.length}
        >
          {pending ? <LoaderCircle size={17} className="spinner" /> : null}
          {t(pending ? "Analyzing files" : "Run analysis")}
          {pending ? null : <ArrowRight size={17} />}
        </button>
      </div>

      {isStandaloneDemo ? <p className="standalone-note">{t("This HTML demo replays the bundled analyses offline.")}</p> : null}
      <button type="button" className="text-button demo-button" onClick={onLoadDemo} disabled={locked}>
        {loadingDemo ? <LoaderCircle size={16} className="spinner" aria-hidden="true" /> : null}
        {t(loadingDemo ? "Loading example files" : "Load example files")}
      </button>
    </section>
  );
}
