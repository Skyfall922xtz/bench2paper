import { ArrowRight, Beaker, ChevronDown, FileSpreadsheet, LoaderCircle, UploadCloud, X } from "lucide-react";
import { useDropzone } from "react-dropzone";

import { templates } from "../model";
import type { Template } from "../model";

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

interface UploadProps {
  files: File[];
  template: Template;
  pending: boolean;
  loadingDemo: boolean;
  onFiles: (files: File[]) => void;
  onError: (error: string | null) => void;
  onTemplate: (template: Template) => void;
  onRun: () => void;
  onLoadDemo: () => void;
}

export function Upload({ files, template, pending, loadingDemo, onFiles, onError, onTemplate, onRun, onLoadDemo }: UploadProps) {
  const locked = pending || loadingDemo;
  const { getRootProps, getInputProps, isDragActive, open } = useDropzone({
    accept: acceptedTypes,
    maxSize: maxFileSize,
    disabled: locked,
    noClick: true,
    noKeyboard: true,
    onDrop(accepted, rejected) {
      const uniqueFiles = new Map(files.map(file => [file.name, file]));
      const messages = rejected.map(({ file, errors }) => `${file.name}: ${errors.map(error =>
        error.code === "file-too-large" ? "exceeds the 32 MiB file limit" : error.message,
      ).join(", ")}`);
      let bytes = files.reduce((total, file) => total + file.size, 0);
      for (const file of accepted) {
        const previous = uniqueFiles.get(file.name);
        if (!previous && uniqueFiles.size === maxFiles) {
          messages.push(`${file.name}: at most eight files per analysis`);
          continue;
        }
        const nextBytes = bytes - (previous?.size ?? 0) + file.size;
        if (nextBytes > maxTotalSize) {
          messages.push(`${file.name}: the analysis would exceed the 80 MiB upload limit`);
          continue;
        }
        uniqueFiles.set(file.name, file);
        bytes = nextBytes;
      }
      onFiles([...uniqueFiles.values()]);
      onError(messages.length ? messages.join(". ") : null);
    },
  });

  return (
    <section id="sources" className="panel upload-panel" aria-labelledby="upload-heading">
      <div className="panel-heading">
        <span className="panel-icon"><UploadCloud size={19} /></span>
        <div>
          <h2 id="upload-heading">Source files</h2>
          <p>Upload instrument exports to start an analysis.</p>
        </div>
      </div>

      <div
        {...getRootProps({ className: `dropzone ${isDragActive ? "dropzone-active" : ""}` })}
        aria-busy={locked}
      >
        <input {...getInputProps({ "aria-label": "Upload instrument files" })} />
        <div className="dropzone-icon"><FileSpreadsheet size={26} strokeWidth={1.5} /></div>
        <p className="dropzone-title">{isDragActive ? "Drop files to add them" : "Drop instrument files here"}</p>
        <button className="button button-neutral" type="button" onClick={open} disabled={locked}>Browse files</button>
        <p className="formats">.CSV <span>·</span> .TSV <span>·</span> .TXT <span>·</span> .XLSX</p>
      </div>

      {files.length ? (
        <ul className="file-list" aria-label="Selected files">
          {files.map(file => (
            <li key={file.name}>
              <FileSpreadsheet size={16} />
              <span className="file-name" title={file.name}>{file.name}</span>
              <span className="file-size">{fileSize(file.size)}</span>
              <button
                type="button"
                className="icon-button"
                aria-label={`Remove ${file.name}`}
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
          <span>Journal template</span>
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
          {pending ? "Analyzing files" : "Run analysis"}
          {pending ? null : <ArrowRight size={17} />}
        </button>
      </div>

      <button type="button" className="text-button demo-button" onClick={onLoadDemo} disabled={locked}>
        {loadingDemo ? <LoaderCircle size={16} className="spinner" /> : <Beaker size={16} />}
        {loadingDemo ? "Loading example files" : "Load example files"}
      </button>
    </section>
  );
}
