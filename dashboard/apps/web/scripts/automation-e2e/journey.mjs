// Browser journey: refresh Issues, review, answer questions, implement, reload.
import {mkdir} from "node:fs/promises";
import path from "node:path";
import {browser} from "../cdp-browser.mjs";
import {defaultSelection, SIGN_IN} from "./config.mjs";

const REVIEW_TERMINAL = new Set(["ready", "failed", "needs_decision", "quota_blocked", "cancelled"]);
const RUN_TERMINAL = new Set([
  "completed",
  "failed",
  "partial",
  "needs_decision",
  "quota_blocked",
  "cancelled",
  "interrupted",
  "no_change",
  "needs_verification",
  "skipped",
]);

function js(value) {
  return JSON.stringify(value);
}

export class JourneyError extends Error {}

export async function runJourney({
  baseUrl,
  auth,
  repo,
  issueNumber,
  issueTitle,
  browserPath,
  screenshotsDir,
  timeoutMs,
  api,
  selection = defaultSelection(),
  onBrowser = async () => {},
  log = () => {},
}) {
  let b = null;
  let browserRecording = null;
  const screenshots = [];
  const reviewSelection = {};
  const implementationSelection = {};
  const started = Date.now();
  const remaining = () => Math.max(0, timeoutMs - (Date.now() - started));

  const evaluate = (expression) => b.evaluate(expression);
  const text = async (value) => Boolean(await evaluate(`document.body.innerText.includes(${js(value)})`));
  const pathIs = async (value) => {
    try {
      return Boolean(await evaluate(`location.pathname === ${js(value)}`));
    } catch {
      return false;
    }
  };
  const waitFor = async (condition, description, waitMs = 60_000) => {
    const deadline = Date.now() + Math.min(waitMs, remaining());
    let lastError = null;
    while (Date.now() < deadline) {
      try {
        const value = await condition();
        if (value) return value;
        lastError = null;
      } catch (error) {
        lastError = error;
      }
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    throw new JourneyError(
      `Timed out waiting for ${description}` + (lastError ? ` (${lastError.message})` : ""),
    );
  };
  const waitForText = (value, description, waitMs = 60_000) =>
    waitFor(() => text(value), description, waitMs);
  const waitForAnyText = (values, description, waitMs = 60_000) =>
    waitFor(async () => {
      const body = await evaluate("document.body.innerText");
      return values.some((value) => body.includes(value));
    }, description, waitMs);
  const clickButton = async (label) => {
    const clicked = await evaluate(`(() => {
      const button = [...document.querySelectorAll('button')].find((item) => item.textContent.includes(${js(label)}) && !item.disabled);
      if (!button) return false;
      button.click();
      return true;
    })()`);
    if (!clicked) throw new JourneyError(`Button ${label} is unavailable`);
  };
  const clickButtonInSection = async (sectionLabel, label) => {
    const clicked = await evaluate(`(() => {
      const section = document.querySelector('section[aria-label=${js(sectionLabel)}]');
      if (!section) return false;
      const button = [...section.querySelectorAll('button')].find((item) => item.textContent.includes(${js(label)}) && !item.disabled);
      if (!button) return false;
      button.click();
      return true;
    })()`);
    if (!clicked) throw new JourneyError(`Button ${label} is unavailable in ${sectionLabel}`);
  };
  const setSelect = async (label, value) => {
    await waitFor(
      () =>
        evaluate(`(() => {
          const select = document.querySelector('select[aria-label=${js(label)}]');
          return Boolean(select && [...select.options].some((option) => option.value === ${js(value)}));
        })()`),
      `${label} offers ${value}`,
    );
    const changed = await evaluate(`(() => {
      const select = document.querySelector('select[aria-label=${js(label)}]');
      if (!select) return false;
      const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
      setter.call(select, ${js(value)});
      select.dispatchEvent(new Event('change', {bubbles: true}));
      return true;
    })()`);
    if (!changed) throw new JourneyError(`Could not set ${label}`);
    await waitFor(
      async () => (await evaluate(`document.querySelector('select[aria-label=${js(label)}]')?.value`)) === value,
      `${label} is ${value}`,
      10_000,
    );
  };
  const selectValue = (label) => evaluate(`document.querySelector('select[aria-label=${js(label)}]')?.value`);
  const startDisabled = () =>
    evaluate(`(() => {
      const button = [...document.querySelectorAll('button')].find((item) => item.textContent.includes('Start implementation'));
      return button ? button.disabled : true;
    })()`);
  const capture = async (name, {mobile = false, selector = null} = {}) => {
    const [width, height] = mobile ? [390, 844] : [1440, 1000];
    await b.call("Emulation.setDeviceMetricsOverride", {width, height, deviceScaleFactor: 1, mobile});
    await evaluate(`(() => {
      scrollTo({top: 0, left: 0, behavior: 'instant'});
      document.querySelectorAll('nextjs-portal').forEach((element) => { element.style.display = 'none'; });
    })()`);
    await evaluate("new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))");
    let clip;
    if (selector) {
      clip = await evaluate(`(() => {
        const node = document.querySelector(${js(selector)});
        if (!node) return null;
        const rect = node.getBoundingClientRect();
        return {x: rect.x + scrollX, y: rect.y + scrollY, width: Math.min(rect.width, ${width}), height: Math.min(rect.height, ${height}), scale: 1};
      })()`);
    }
    const file = path.join(screenshotsDir, `${name}.png`);
    await b.screenshot(file, clip || undefined);
    screenshots.push(file);
    if (!mobile) await b.call("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
    return file;
  };

  const activeSession = () =>
    api.get(`/api/issue-workspace/sessions?repo=${encodeURIComponent(repo)}&number=${issueNumber}`);

  try {
    await mkdir(screenshotsDir, {recursive: true, mode: 0o700});
    b = await browser(browserPath);
    browserRecording = await onBrowser(b);
    await b.call("Network.enable");
    await b.call(
      "Network.setExtraHTTPHeaders",
      {headers: {Authorization: `Basic ${Buffer.from(`${auth.username}:${auth.password}`).toString("base64")}`}},
    );
    await b.call("Emulation.setDeviceMetricsOverride", {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});

    log("Refreshing the Issues snapshot through the browser");
    await b.call("Page.navigate", {url: `${baseUrl}/automations?repo=${encodeURIComponent(repo)}`});
    await waitFor(
      () =>
        evaluate(`(() => {
          const select = [...document.querySelectorAll('select')].find((item) => item.value === ${js(repo)});
          return Boolean(select);
        })()`),
      "the repository to be selected on the Issues page",
      120_000,
    );
    await waitFor(
      () => evaluate(`[...document.querySelectorAll('[role=tab]')].some((tab) => tab.textContent.includes('Dependencies'))`),
      "the Issues list to render",
      60_000,
    );
    const filterCleared = await evaluate(`(() => {
      const label = [...document.querySelectorAll('label')].find((item) => item.textContent.includes('Only ready-for-agent'));
      const input = label?.querySelector('input[type=checkbox]');
      if (!input) return false;
      if (input.checked) input.click();
      return true;
    })()`);
    if (!filterCleared) throw new JourneyError("The Only ready-for-agent filter is unavailable");
    await waitFor(
      () => evaluate(`[...document.querySelectorAll('button')].some((button) => button.textContent.includes('Refresh Issues') && !button.disabled)`),
      "Refresh Issues to become available",
      120_000,
    );
    await clickButton("Refresh Issues");
    await waitForText(issueTitle, "the refreshed Issues snapshot to show the new Issue", 180_000);
    await capture("issues-refreshed");

    const issuePath = `/automations/issues/${issueNumber}`;
    const opened = await evaluate(`(() => {
      const link = [...document.querySelectorAll('a')].find((item) => item.getAttribute('href')?.startsWith(${js(`${issuePath}?`)}));
      if (!link) return false;
      link.click();
      return true;
    })()`);
    if (!opened) throw new JourneyError("The Issue link was not found after Refresh Issues");
    await waitFor(() => pathIs(issuePath), "navigation to the Issue workspace", 120_000);
    await waitForText("Issue read:", "the Issue workspace to load", 120_000);
    const reviewForm = () => evaluate(`Boolean(document.querySelector('select[aria-label="Review Provider"]'))`);
    let issueRetries = 0;
    await waitFor(async () => {
      if (await reviewForm()) return true;
      // GitHub occasionally answers a read with 503; the page keeps a retry button, so use it
      // instead of failing the live journey on one transient upstream error.
      if (issueRetries < 2 && (await text("Issue unavailable"))) {
        issueRetries += 1;
        log(`The Issue read was unavailable; refreshing (${issueRetries}/2)`);
        await evaluate(`(() => {
          const button = [...document.querySelectorAll('button')].find((item) => item.getAttribute('aria-label') === 'Refresh issue' && !item.disabled);
          if (!button) return false;
          button.click();
          return true;
        })()`);
        await new Promise((resolve) => setTimeout(resolve, 2_000));
      }
      return false;
    }, "the Review issue form", 120_000);

    const existing = await activeSession().catch(() => null);
    if (existing && existing.run_id) {
      throw new JourneyError(
        `Issue #${issueNumber} already has implementation run ${existing.run_id}. Use a fresh Issue.`,
      );
    }
    const canReview = await evaluate(`[...document.querySelectorAll('button')].some((item) => item.textContent.trim() === 'Review issue' || item.textContent.trim() === 'Verify again')`);
    if (!canReview) throw new JourneyError("The Review issue action is unavailable for this Issue");

    log(`Starting Review issue with ${selection.model} · ${selection.thoughtLevel}`);
    await setSelect("Review Provider", "opencode");
    await setSelect("Review Sign-in", SIGN_IN);
    await setSelect("Review model", selection.model);
    await setSelect("Review reasoning", selection.thoughtLevel);
    reviewSelection.provider = await selectValue("Review Provider");
    reviewSelection.sign_in = await selectValue("Review Sign-in");
    reviewSelection.model = await selectValue("Review model");
    reviewSelection.reasoning = await selectValue("Review reasoning");
    await capture("review-form");
    const startedReview = await evaluate(`(() => {
      const button = [...document.querySelectorAll('button')].find((item) => ['Review issue', 'Verify again'].includes(item.textContent.trim()) && !item.disabled);
      if (!button) return false;
      button.click();
      return true;
    })()`);
    if (!startedReview) throw new JourneyError("The Review issue button could not be clicked");
    if (!(await text("Verifying")) && !(await text("Answers required"))) {
      await waitForAnyText(["Verifying", "Preparing", "Findings ready", "Answers required"], "the verification session to start");
    }

    let session = await waitFor(
      async () => {
        const current = await activeSession();
        return current && current.model?.model === selection.model && current.state !== "queued" ? current : null;
      },
      "the Review issue session to be recorded",
      120_000,
    );
    for (let round = 0; round < 8; round += 1) {
      if (session.state === "ready") break;
      if (REVIEW_TERMINAL.has(session.state) && session.state !== "ready") {
        throw new JourneyError(`Review issue ended in ${session.state}: ${session.error || "no error detail"}`);
      }
      if (session.state !== "awaiting_answers") {
        // A reasoning review can outlast a fixed step budget, so the wait uses the run's remaining time. The last
        // observed state is reported on timeout so the report says what the session was doing.
        let lastState = session.state;
        try {
          session = await waitFor(
            async () => {
              const current = await activeSession();
              if (current) lastState = current.state;
              return current && (current.state === "ready" || current.state === "awaiting_answers" || REVIEW_TERMINAL.has(current.state)) ? current : null;
            },
            "the verification session to settle",
            Math.max(1, remaining()),
          );
        } catch (error) {
          throw new JourneyError(`${error.message}; the verification session was last ${lastState}`);
        }
        continue;
      }
      const pending = session.rounds[session.rounds.length - 1];
      if (!pending) throw new JourneyError("The verification session is awaiting answers without a question round");
      await waitForText(`Round ${pending.index} questions`, "the verification questions to render", 120_000);
      for (const question of pending.questions) {
        const clicked = await evaluate(`(() => {
          const input = document.querySelector('input[name=${js(`answer-${question.id}`)}]');
          if (!input) return false;
          input.click();
          return true;
        })()`);
        if (!clicked) throw new JourneyError(`The Yes answer for question ${question.id} is unavailable`);
      }
      await capture(`review-round-${pending.index}`);
      await clickButtonInSection(`Question round ${pending.index} answers`, "Submit answers");
      log(`Submitted answers for verification round ${pending.index}`);
      session = await waitFor(
        async () => {
          const current = await activeSession();
          if (!current) return null;
          if (current.state === "awaiting_answers" && current.rounds.length > pending.index) return current;
          if (current.state === "ready" || REVIEW_TERMINAL.has(current.state)) return current;
          return null;
        },
        `verification round ${pending.index} to be accepted`,
        300_000,
      );
    }
    if (session.state !== "ready") throw new JourneyError(`Review issue ended in ${session.state}`);
    if (session.findings?.recommendation !== "valid") {
      throw new JourneyError(`Review issue recommended ${session.findings?.recommendation}, not valid`);
    }
    await waitForText("Findings ready", "Findings ready on the Issue page", 60_000);
    await capture("review-ready");

    log("Starting implementation with the same OpenCode model for both roles");
    await clickButton("Implement");
    await waitFor(
      () => evaluate(`Boolean(document.querySelector('[aria-label="Implementation setup"]'))`),
      "the Implementation setup form",
      120_000,
    );
    await setSelect("Orchestrator Provider", "opencode");
    await setSelect("Orchestrator Sign-in", SIGN_IN);
    await setSelect("Orchestrator model", selection.model);
    await setSelect("Orchestrator reasoning", selection.thoughtLevel);
    await setSelect("Subagent Provider", "opencode");
    await setSelect("Subagent Sign-in", SIGN_IN);
    await setSelect("Subagent model", selection.model);
    await setSelect("Subagent reasoning", selection.thoughtLevel);
    implementationSelection.orchestrator = {
      provider: await selectValue("Orchestrator Provider"),
      sign_in: await selectValue("Orchestrator Sign-in"),
      model: await selectValue("Orchestrator model"),
      reasoning: await selectValue("Orchestrator reasoning"),
    };
    implementationSelection.subagent = {
      provider: await selectValue("Subagent Provider"),
      sign_in: await selectValue("Subagent Sign-in"),
      model: await selectValue("Subagent model"),
      reasoning: await selectValue("Subagent reasoning"),
    };
    await waitFor(async () => !(await startDisabled()), "Start implementation to become available", 60_000);
    await capture("implementation-form");
    await clickButton("Start implementation");
    await waitForText("Implementation progress", "the Implementation progress panel", 120_000);
    await capture("implementation-running");

    session = await waitFor(
      async () => {
        const current = await activeSession();
        return current?.run_id ? current : null;
      },
      "the implementation run to be linked",
      120_000,
    );
    const runId = session.run_id;
    let implementation = await api.get(`/api/automation-runs/${encodeURIComponent(runId)}`);
    let answers = 0;
    while (!RUN_TERMINAL.has(implementation.status)) {
      if (implementation.status === "awaiting_input") {
        if (answers >= 8) throw new JourneyError("The implementation run requested input more than eight times");
        await waitFor(
          () => evaluate(`Boolean(document.querySelector('[aria-label="Implementation questions"]'))`),
          "implementation questions to render",
          120_000,
        );
        const answered = await evaluate(`(() => {
          const section = document.querySelector('[aria-label="Implementation questions"]');
          if (!section) return false;
          let count = 0;
          for (const form of section.querySelectorAll('form')) {
            const radio = form.querySelector('input[type=radio]');
            const area = form.querySelector('textarea');
            if (radio) radio.click();
            else if (area) {
              const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set;
              setter.call(area, 'Proceed with the reviewed fix.');
              area.dispatchEvent(new Event('input', {bubbles: true}));
            }
            count += 1;
          }
          return count;
        })()`);
        if (!answered) throw new JourneyError("Implementation questions were listed but no form was available");
        await evaluate(`(() => {
          const section = document.querySelector('[aria-label="Implementation questions"]');
          for (const form of section.querySelectorAll('form')) {
            const button = [...form.querySelectorAll('button')].find((item) => item.textContent.includes('Send answer') && !item.disabled);
            if (button) button.click();
          }
        })()`);
        answers += 1;
        log(`Answered implementation question round ${answers}`);
      }
      await new Promise((resolve) => setTimeout(resolve, 2_500));
      if (remaining() <= 0) throw new JourneyError("The implementation run exceeded the E2E deadline");
      implementation = await api.get(`/api/automation-runs/${encodeURIComponent(runId)}`);
    }
    if (implementation.status !== "completed") {
      const tail = (implementation.logs || []).slice(-5).join(" | ");
      throw new JourneyError(
        `Implementation ended in ${implementation.status}: ${implementation.error || "no error detail"}` +
          (tail ? ` (${tail})` : ""),
      );
    }
    await waitForText("Completion comment posted", "the completion comment receipt", 60_000);
    await capture("implementation-completed");

    log("Reloading the Issue page to confirm the publication survives a fresh read");
    await b.call("Page.reload", {ignoreCache: true});
    await waitFor(() => pathIs(issuePath), "the reloaded Issue path", 120_000);
    await waitForText("Implementation progress", "implementation progress after reload", 120_000);
    await waitForText("Completion comment posted", "the completion comment after reload", 120_000);
    const reload = await evaluate(`(() => ({
      completed: document.body.innerText.includes('Completion comment posted'),
      pullRequestLink: Boolean(document.querySelector('a[href=${js(implementation.pr_url)}]')),
      commentLink: Boolean(document.querySelector('a[href=${js(implementation.comment_url)}]')),
    }))()`);
    await capture("implementation-reloaded");
    await capture("issue-mobile", {mobile: true, selector: "main"});
    return {
      session: await activeSession(),
      implementation,
      screenshots,
      reviewSelection,
      implementationSelection,
      reload,
    };
  } finally {
    // Finalize the screencast while the CDP page still exists; stopping after b.close() fails
    // with "Browser closed" and loses a recording that has every frame.
    if (browserRecording && typeof browserRecording.stop === "function") {
      try {
        await browserRecording.stop();
      } catch (error) {
        log(`Could not finalize the browser recording: ${error.message}`);
      }
    }
    if (b) await b.close();
  }
}
