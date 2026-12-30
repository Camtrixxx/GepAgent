import { $, esc, icon, message } from "./ui.js";

// Only browser File objects live here. History keeps names and replies.
export function chatFiles(onChange) {
  const picker = $("#chat-files"),
    form = $("#question"),
    attach = $("#attach");
  let files = [],
    batch = null;
  function replace(next) {
    files = next;
    batch = files.length
      ? crypto.getRandomValues(new Uint32Array(4)).join("-")
      : null;
    picker.value = "";
    $("#remote input").checked = false;
    $("#consent").hidden = true;
    $("#attachments").hidden = !files.length;
    $("#file-chips").innerHTML = files
      .map(
        (f, i) =>
          `<div class="file-chip">${icon("file-text")}<span title="${esc(f.name)}">${esc(f.name)}</span><small>${f.size < 1024 * 1024 ? Math.ceil(f.size / 1024) + " KB" : (f.size / 1024 / 1024).toFixed(1) + " MB"}</small>
      <button type="button" data-unlink="${i}" aria-label="移除 ${esc(f.name)}">${icon("x")}</button></div>`,
      )
      .join("");
    onChange();
  }
  function add(list) {
    if (attach.disabled || !list.length) return;
    const next = [...files];
    for (const f of list) {
      if (
        !picker.accept
          .split(",")
          .includes("." + f.name.split(".").pop().toLowerCase())
      )
        return message("支持 PDF、DOCX、XLSX、PPTX、CSV、TXT、MD 和 JSON 文件");
      if (!f.size) return message(f.name + " 是空文件");
      if (next.some((old) => old.name === f.name))
        return message("已添加同名文件，请先移除或重命名");
      next.push(f);
    }
    if (
      next.length > 3 ||
      next.reduce((s, f) => s + f.size, 0) > 10 * 1024 * 1024
    )
      return message("最多添加 3 个文件，合计不超过 10 MB");
    replace(next);
    $("#question textarea").focus();
  }
  attach.onclick = () => picker.click();
  picker.onchange = () => {
    add([...picker.files]);
    picker.value = "";
  };
  $("#file-chips").onclick = (e) => {
    const b = e.target.closest("[data-unlink]");
    if (b && !attach.disabled)
      replace(files.filter((_, i) => i !== +b.dataset.unlink));
  };
  form.ondragover = (e) => {
    if (!e.dataTransfer.types.includes("Files")) return;
    e.preventDefault();
    form.classList.add("dragging");
  };
  form.ondragleave = (e) => {
    if (!form.contains(e.relatedTarget)) form.classList.remove("dragging");
  };
  form.ondrop = (e) => {
    form.classList.remove("dragging");
    if (e.dataTransfer.files.length) {
      e.preventDefault();
      add(e.dataTransfer.files);
    }
  };
  return {
    get batch() {
      return batch;
    },
    get names() {
      return files.map((f) => f.name);
    },
    clear() {
      if (files.length) replace([]);
    },
    lock(busy) {
      attach.disabled = busy;
      for (const b of form.querySelectorAll("[data-unlink]")) b.disabled = busy;
    },
    request(query) {
      const body = new FormData();
      body.append("query", JSON.stringify(query));
      for (const f of files) body.append("files", f);
      return { method: "POST", body };
    },
  };
}

export function userMessage(turn) {
  return `<div class="mine">${(turn.filenames || []).map((name) => `<div class="sent-file">${icon("paperclip")}${esc(name)}</div>`).join("")}${esc(turn.question)}</div>`;
}
