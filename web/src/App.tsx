import { useEffect, useRef, useState } from "react";
import { CircleAlert, FlaskConical, X } from "lucide-react";

import { getDemoFiles } from "./api";
import { DecisionLog, Pipeline } from "./components/Pipeline";
import { Results } from "./components/Results";
import { Upload } from "./components/Upload";
import example from "./mock/job.json";
import type { JobResult, Template } from "./model";
import { useJob } from "./useJob";

const exampleResult = example as unknown as JobResult;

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
  const [files, setFiles] = useState<File[]>([]);
  const [template, setTemplate] = useState<Template>("nature");
  const [uploadError, setUploadError] = useState<string | null>(null);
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
        setUploadError(reason instanceof Error ? reason.message : "Example files unavailable.");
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

  const visibleError = uploadError ?? (dismissedJobError ? null : error);
  const datasets = job?.result?.datasets ?? (job || pending ? [] : exampleResult.datasets);

  return (
    <>
      <a className="skip-link" href="#workspace">Skip to workspace</a>
      <header className="site-header">
        <div className="header-inner">
          <div className="wordmark">
            <span className="brand-mark"><FlaskConical size={23} strokeWidth={1.9} /></span>
            <span>bench<span className="wordmark-digit">2</span>paper</span>
          </div>
          <div className={`pill api-chip api-${apiState}`} role="status">
            <span className="pill-dot" /> {apiLabels[apiState]}
          </div>
        </div>
      </header>

      <main id="workspace" className="workspace">
        <div className="workspace-intro">
          <h1>Analysis workspace</h1>
          <p>Turn instrument files into traceable statistics, publication figures, and reproducible outputs.</p>
        </div>

        <div className="top-grid">
          <Upload
            files={files}
            template={template}
            pending={pending}
            loadingDemo={loadingDemo}
            onFiles={setFiles}
            onError={setUploadError}
            onTemplate={setTemplate}
            onRun={() => run(files, template)}
            onLoadDemo={() => void loadDemo()}
          />
          <Pipeline job={job} pending={pending} reconnecting={reconnecting} />
        </div>

        <div className="bottom-grid">
          <Results datasets={datasets} job={job} pending={pending} onTemplate={renderTemplate} />
          <DecisionLog job={job} />
        </div>
      </main>

      {visibleError ? (
        <div className="error-toast" role="alert">
          <CircleAlert size={20} />
          <div><strong>{uploadError ? "Files could not be added" : "Analysis error"}</strong><p>{visibleError}</p></div>
          <button type="button" aria-label="Dismiss error" className="icon-button" onClick={() => {
            if (uploadError) setUploadError(null);
            else setDismissedJobError(true);
          }}><X size={17} /></button>
        </div>
      ) : null}
    </>
  );
}
