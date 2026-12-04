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
