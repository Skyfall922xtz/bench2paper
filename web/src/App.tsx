import { useEffect, useRef, useState } from "react";
import { CircleAlert, FlaskConical, X } from "lucide-react";

import { LanguageSelect, useLanguage } from "./language";
import { getDemoFiles, RequestError } from "./api";
import { DatasetShortcuts, Overview } from "./components/Overview";
import { DecisionLog, Pipeline } from "./components/Pipeline";
import { Results } from "./components/Results";
import { Upload } from "./components/Upload";
import type { UploadProblem } from "./components/Upload";
import type { Tab, Template } from "./model";
import { useJob } from "./useJob";

type ApiState = "checking" | "connected" | "demo" | "offline";
const apiLabels = {
  checking: "Connecting",
  connected: "API connected",
  demo: "Demo mode",
  offline: "API unavailable",
};

function useHealth() {
  const [state, setState] = useState<ApiState>("checking");

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let retry: number | undefined;

    async function check() {
      try {
        const response = await fetch("/health", { signal, cache: "no-store" });
        if (!response.ok) throw new Error("Health check failed");
        const health: { status: string; demo_mode: boolean } = await response.json();
        if (health.status !== "ok") throw new Error("API unavailable");
        if (!signal.aborted) setState(health.demo_mode ? "demo" : "connected");
      } catch {
        if (!signal.aborted) {
          setState("offline");
          retry = window.setTimeout(() => void check(), 4000);
        }
      }
    }

    void check();
    return () => {
      controller.abort();
      window.clearTimeout(retry);
    };
  }, []);

  return state;
}

export function App() {
  const { t } = useLanguage();
  const [activeTab, setActiveTab] = useState<Tab>("Data");
  const [selectedFilename, setSelectedFilename] = useState<string>();
  const [files, setFiles] = useState<File[]>([]);
  const [template, setTemplate] = useState<Template>("nature");
  const [uploadError, setUploadError] = useState<string | RequestError | UploadProblem[] | null>(null);
  const [dismissedJobError, setDismissedJobError] = useState(false);
  const [loadingDemo, setLoadingDemo] = useState(false);
  const demoRequest = useRef<AbortController | null>(null);
  const submittedFiles = useRef<File[]>([]);
  const apiState = useHealth();
  const { job, pending, error, reconnecting, start } = useJob();

  useEffect(() => () => demoRequest.current?.abort(), []);

  function run(selectedFiles: File[], selectedTemplate: Template) {
    submittedFiles.current = selectedFiles;
    setUploadError(null);
    setDismissedJobError(false);
    void start(selectedFiles, selectedTemplate);
  }

  async function loadDemo() {
    const controller = new AbortController();
    demoRequest.current?.abort();
    demoRequest.current = controller;
    setUploadError(null);
    setLoadingDemo(true);

    try {
      const examples = await getDemoFiles(controller.signal);
      if (!controller.signal.aborted) setFiles(examples);
    } catch (reason) {
      if (!controller.signal.aborted) {
        setUploadError(reason instanceof RequestError ? reason : "Example files unavailable.");
      }
    } finally {
      if (!controller.signal.aborted) setLoadingDemo(false);
    }
  }

  function renderTemplate(nextTemplate: Template) {
    setTemplate(nextTemplate);
    // Results always belong to the original run, even if the upload queue has been edited.
    run(submittedFiles.current, nextTemplate);
  }

  const issue = job?.issue;
  const clarification = issue && files.some(file => file.name.normalize("NFC") === issue.file && submittedFiles.current.includes(file))
    ? issue : undefined;
  const visibleError = uploadError ?? (dismissedJobError || issue ? null : error);
  const datasets = job?.result?.datasets ?? [];

  return (
    <>
      <a className="skip-link" href="#workspace">{t("Skip to workspace")}</a>
      <header className="site-header">
        <div className="header-inner">
          <div className="wordmark">
            <span className="brand-mark"><FlaskConical size={23} strokeWidth={1.9} /></span>
            <span>bench<span className="wordmark-digit">2</span>paper</span>
          </div>
          <nav className="workspace-nav" aria-label={t("Workspace sections")}>
            <a href="#sources">{t("Source files")}</a>
            <a href="#pipeline">{t("Pipeline")}</a>
            <a href="#results">{t("Results")}</a>
          </nav>
          <div className="header-tools">
            <LanguageSelect />
            <div className={`pill api-chip api-${apiState}`} role="status">
              <span className="pill-dot" /> {t(apiLabels[apiState])}
            </div>
          </div>
        </div>
      </header>

      <main id="workspace" className="workspace">
        <section className="workspace-intro" aria-labelledby="workspace-title">
          <h1 id="workspace-title">{t("Analysis workspace")}</h1>
        </section>

        <Overview files={files.length} job={job} datasets={datasets} onTabChange={setActiveTab} />

        <div className="top-grid">
          <Upload
            files={files}
            template={template}
            pending={pending}
            loadingDemo={loadingDemo}
            clarification={clarification}
            onFiles={setFiles}
            onError={setUploadError}
            onTemplate={setTemplate}
            onRun={() => run(files, template)}
            onLoadDemo={() => void loadDemo()}
          />
          <Pipeline job={job} pending={pending} reconnecting={reconnecting} />
        </div>

        <DatasetShortcuts datasets={datasets} onSelect={setSelectedFilename} />

        <div className="bottom-grid">
          <Results
            datasets={datasets}
            job={job}
            pending={pending}
            onTemplate={renderTemplate}
            selectedFilename={selectedFilename}
            onDatasetChange={setSelectedFilename}
            activeTab={activeTab}
            onTabChange={setActiveTab}
          />
          <DecisionLog job={job} />
        </div>
      </main>

      {visibleError ? (
        <div className="error-toast" role="alert">
          <CircleAlert size={20} />
          <div>
            <strong>{t(uploadError ? "Files could not be added" : "Analysis error")}</strong>
            {Array.isArray(visibleError)
              ? visibleError.map(({ file, message }, index) => <p key={index}>{t("{file}: {message}", { file, message: t(message) })}</p>)
              : <p>{visibleError instanceof RequestError
                ? visibleError.detail ? t(visibleError.detail) : t("The server could not complete the request (HTTP {status}).", { status: visibleError.status })
                : t(visibleError)}</p>}
          </div>
          <button type="button" aria-label={t("Dismiss error")} className="icon-button" onClick={() => {
            if (uploadError) setUploadError(null);
            else setDismissedJobError(true);
          }}><X size={17} /></button>
        </div>
      ) : null}
    </>
  );
}
