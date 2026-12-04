"use strict";

const portalOrigin = "https://project.damilab.cc";
const reader = document.createElement("iframe");
reader.hidden = true;
reader.title = "공개 Atlas 자료 연결";
reader.src = portalOrigin + "/arte-workspace-reader.html";
reader.referrerPolicy = "no-referrer";
let readerLoaded = false;
reader.addEventListener("load", () => {
  readerLoaded = true;
});
document.body.append(reader);

function atlasFetch(path) {
  return new Promise((resolve, reject) => {
    const channel = new MessageChannel();
    const timeout = setTimeout(
      () => finish(new Error("Atlas 연결이 지연됐습니다. 다시 시도하세요.")),
      60000,
    );
    function finish(error, buffer) {
      clearTimeout(timeout);
      reader.removeEventListener("load", send);
      channel.port1.close();
      if (error) reject(error);
      else resolve(new Response(buffer));
    }
    function send() {
      reader.contentWindow.postMessage({ atlasPath: path }, portalOrigin, [
        channel.port2,
      ]);
    }
    channel.port1.onmessage = (event) => {
      if (event.data.buffer instanceof ArrayBuffer)
        finish(null, event.data.buffer);
      else
        finish(
          new Error(event.data.error || "Atlas 자료를 불러오지 못했습니다."),
        );
    };
    if (readerLoaded) send();
    else reader.addEventListener("load", send, { once: true });
  });
}

const issueBase = "https://github.com/apple4ree/ARTE/issues";
const requestForm = document.querySelector("#request");
const runField = document.querySelector("#run");
const strategyField = document.querySelector("#strategy");
let draftKey = "";
let draftId;

function submitLookup(run, strategy = "") {
  const target = new URL(issueBase + "/new");
  const key = [run, strategy].filter(Boolean).join(" ");
  if (draftKey !== key) {
    draftKey = key;
    draftId = crypto.randomUUID();
  }
  target.searchParams.set("title", "[ARTE 조회] " + key);
  target.searchParams.set("labels", "arte-inbox");
  target.searchParams.set(
    "body",
    "/arte result " + key + "\n\n요청 ID " + draftId,
  );
  location.assign(target);
}

function updateWorkspaceActions(run, strategy) {
  const task = document.querySelector("#strategy-request");
  task.title = strategy + " 전략의 결과 조회 요청을 GitHub에서 작성";
  task.onclick = () => submitLookup(run, strategy);
  const runTask = document.querySelector("#run-request");
  runTask.onclick = () => submitLookup(run);
  const journal = new URL("mail.html", location.href);
  journal.searchParams.set("run", run);
  journal.hash = "journal";
  document.querySelector("#run-journal").href = journal;
  document.querySelector("#run-actions").hidden = false;
  task.hidden = false;
}

requestForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const validId = /^[A-Za-z0-9_-][A-Za-z0-9._-]*$/;
  for (const [input, valid] of [
    [runField, runField.value.split("/").every((id) => validId.test(id))],
    [strategyField, !strategyField.value || validId.test(strategyField.value)],
  ]) {
    if (!valid) {
      input.setCustomValidity("실행 또는 전략 ID 형식을 확인하세요.");
      input.reportValidity();
      input.setCustomValidity("");
      return;
    }
  }
  submitLookup(runField.value, strategyField.value);
});

function openRequestForm() {
  if (location.hash === "#request") {
    requestForm.closest("details").open = true;
    runField.focus();
  }
}
window.addEventListener("hashchange", openRequestForm);
openRequestForm();
