// Pass criteria for one live automation journey. Pure so the criteria can be tested.
import {CHECK_COMMAND, MODEL, REASONING, SIGN_IN} from "./config.mjs";

function text(value) {
  return typeof value === "string" ? value.trim() : "";
}

function selectionIsExpected(selection) {
  if (!selection || typeof selection !== "object") return false;
  return (
    selection.provider === "opencode" &&
    selection.sign_in_id === SIGN_IN &&
    selection.model === MODEL &&
    selection.options?.variant === REASONING
  );
}

function commentMarker() {
  return "software-factory-completion:";
}

export function evaluateEvidence({
  repo,
  issueNumber,
  mainShaBefore,
  mainShaAfter,
  session,
  run,
  pullRequests,
  pullRequest,
  pullRequestFiles,
  comments,
  subagentSelections,
  independent,
  reload,
  requiredCheck = CHECK_COMMAND,
}) {
  const failures = [];
  const require = (condition, message) => {
    if (!condition) failures.push(message);
  };

  require(session?.repo === repo, `The saved session belongs to ${session?.repo}, not ${repo}`);
  require(session?.number === issueNumber, `The saved session belongs to Issue #${session?.number}, not #${issueNumber}`);
  require(session?.findings?.recommendation === "valid", "Review issue did not recommend the fixture as valid");
  require(session?.state === "completed", `The session state is ${session?.state}, not completed`);
  require(Array.isArray(session?.findings?.evidence) && session.findings.evidence.length > 0, "Review issue recorded no code evidence");

  require(run?.id, "No implementation run was linked to the session");
  require(run?.status === "completed", `The implementation run is ${run?.status}, not completed`);
  require(run?.issue_authorized === true, "The implementation run is not marked as explicitly authorized");
  require(run?.source_session_id === session?.id, "The implementation run is not linked to the reviewed session");
  require(selectionIsExpected(run?.orchestrator), "The orchestrator selection is not OpenCode Go · DeepSeek V4.1 Flash · max");
  require(selectionIsExpected(run?.subagent), "The subagent selection is not OpenCode Go · DeepSeek V4.1 Flash · max");

  const checks = Array.isArray(run?.verification) ? run.verification : [];
  require(checks.length > 0, "The run recorded no required checks");
  require(checks.every((row) => row.exit_code === 0), "A required repository check did not exit 0");
  require(checks.every((row) => row.source === "repository"), "A required check was not sourced from repository settings");
  require(
    checks.some((row) => JSON.stringify(row.command) === JSON.stringify(requiredCheck)),
    `The repository check ${requiredCheck.join(" ")} is not in the run record`,
  );
  require(run?.comment_state === "commented", `The completion comment state is ${run?.comment_state}, not commented`);
  require(text(run?.pr_url).includes(`https://github.com/${repo}/pull/`), "The run has no confirmed pull request URL");
  require(text(run?.comment_url).includes(`https://github.com/${repo}/issues/${issueNumber}#issuecomment-`), "The run has no confirmed completion comment URL");

  const subtasks = Array.isArray(run?.orchestration?.subtasks) ? run.orchestration.subtasks : [];
  const completedChildren = subtasks.filter(
    (row) =>
      row.status === "done" &&
      row.provider === "opencode" &&
      row.model === MODEL &&
      text(row.thread_id),
  );
  require(completedChildren.length > 0, "No real T3 subagent completed with the selected model");
  require(
    Array.isArray(subagentSelections) && subagentSelections.length > 0,
    "T3 recorded no delegated child run attempts",
  );
  require(
    (subagentSelections || []).some(
      (row) =>
        row.providerInstanceId === "opencode" &&
        row.modelSelection?.model === MODEL &&
        (row.modelSelection?.options || []).some(
          (option) => option.id === "variant" && option.value === REASONING,
        ),
    ),
    "A delegated T3 child did not record OpenCode Go · DeepSeek V4.1 Flash · max in T3 state",
  );

  const branch = text(run?.branch);
  const matchingPulls = (pullRequests || []).filter(
    (row) => text(row.head?.ref) === branch && text(row.state).toLowerCase() === "open",
  );
  require(branch.startsWith("factory/automation-"), `The run branch ${branch || "(missing)"} is not an automation branch`);
  require(matchingPulls.length === 1, `Exactly one open pull request should use ${branch}; found ${matchingPulls.length}`);
  require(pullRequest?.state === "open", `The pull request state is ${pullRequest?.state}, not open`);
  require(text(pullRequest?.base?.ref) === "main", "The pull request does not target main");
  require(text(pullRequest?.head?.ref) === branch, "The pull request head does not match the run branch");

  const files = Array.isArray(pullRequestFiles) ? pullRequestFiles : [];
  const changed = files.map((row) => row.filename).sort();
  require(
    JSON.stringify(changed) === JSON.stringify(["calculator.py"]),
    `The pull request should change only calculator.py; changed ${changed.join(", ") || "(nothing)"}`,
  );
  require(
    files.some((row) =>
      String(row.patch || "")
        .split("\n")
        .some((line) => line.startsWith("+") && line.slice(1).includes("return left + right")),
    ),
    "The pull request does not change add() to return left + right",
  );
  require(!changed.some((file) => file.includes("__pycache__") || file.endsWith(".pyc")), "The pull request contains Python bytecode");
  require(text(independent?.headCalculator).includes("return left + right"), "The pull request branch does not contain the fixed calculator.py");

  require(independent?.baseExit !== 0, "The fixture main branch did not fail the independent unittest check");
  require(independent?.headExit === 0, "The pull request branch did not pass the independent unittest check");

  const marker = commentMarker();
  const runComments = (comments || []).filter(
    (row) => text(row.body).includes(marker) && text(row.body).includes(`run=${run?.id}`),
  );
  require(runComments.length === 1, `Exactly one completion comment should identify run ${run?.id}; found ${runComments.length}`);
  const completion = runComments[0]?.body || "";
  require(completion.includes(text(run?.pr_url)), "The completion comment does not link the pull request");
  require(completion.includes(`#${issueNumber}`), "The completion comment does not reference the Issue");
  require(completion.includes(requiredCheck.join(" ")), "The completion comment does not list the required check");
  require(/passed/i.test(completion), "The completion comment does not report the check as passed");

  require(mainShaBefore && mainShaAfter && mainShaBefore === mainShaAfter, "The fixture main branch changed during the run");
  require(reload?.pullRequestLink && reload?.commentLink && reload?.completed, "Reloading the Issue page did not restore the completed publication");

  return {ok: failures.length === 0, failures};
}
