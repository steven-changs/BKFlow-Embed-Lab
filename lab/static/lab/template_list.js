(function () {
  "use strict";

  var root = document.getElementById("template-list-app");
  if (!root) {
    return;
  }

  var cfg = {
    mock: root.dataset.mock === "true",
    listUrl: root.dataset.listUrl,
    openUrl: root.dataset.openUrl,
  };

  var body = document.getElementById("template-list-body");
  var statusNode = document.getElementById("template-list-status");
  var form = document.getElementById("template-open-form");
  var templateInput = document.getElementById("template-open-id");
  var frame = document.getElementById("template-canvas-frame");
  var emptyNode = document.getElementById("template-canvas-empty");
  var pendingOpen = false;

  function setStatus(text, isError) {
    if (!statusNode) {
      return;
    }
    statusNode.textContent = text;
    if (isError) {
      statusNode.classList.add("notice-error");
    } else {
      statusNode.classList.remove("notice-error");
    }
  }

  function cell(text) {
    var td = document.createElement("td");
    td.textContent = text === null || text === undefined || text === "" ? "-" : String(text);
    return td;
  }

  function openTemplate(templateId) {
    if (!form || !templateInput || !frame) {
      return;
    }
    templateInput.value = templateId;
    frame.hidden = false;
    if (emptyNode) {
      emptyNode.hidden = true;
    }
    pendingOpen = true;
    setStatus("正在申请 Token 并加载模板 " + templateId + " …");
    form.submit();
  }

  function renderTemplates(items) {
    if (!body) {
      return;
    }
    body.replaceChildren();
    if (!items.length) {
      var emptyRow = document.createElement("tr");
      var emptyCell = document.createElement("td");
      emptyCell.colSpan = 6;
      emptyCell.textContent = "当前租户暂无可查看的流程";
      emptyRow.appendChild(emptyCell);
      body.appendChild(emptyRow);
      return;
    }
    items.forEach(function (item) {
      var row = document.createElement("tr");
      row.appendChild(cell(item.id));
      row.appendChild(cell(item.name));
      row.appendChild(cell(item.tenant + (item.shared ? "（共享）" : "")));
      row.appendChild(cell(item.version || "草稿/无正式版本"));
      row.appendChild(cell(item.is_enabled ? "已启用" : "已停用"));

      var actionCell = document.createElement("td");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "btn btn-primary";
      button.textContent = "申请 Token 并加载画布";
      button.addEventListener("click", function () {
        openTemplate(item.id);
      });
      actionCell.appendChild(button);
      row.appendChild(actionCell);
      body.appendChild(row);
    });
  }

  async function loadTemplates() {
    setStatus("正在加载流程列表…");
    if (body) {
      body.replaceChildren();
    }
    var response;
    try {
      response = await fetch(cfg.listUrl, {
        method: "GET",
        headers: { "Accept": "application/json" },
        credentials: "same-origin",
        cache: "no-store",
      });
    } catch (err) {
      setStatus("流程列表加载失败：network_error", true);
      return;
    }
    var data = null;
    try {
      data = await response.json();
    } catch (err) {
      data = null;
    }
    if (response.status !== 200 || !data || data.ok !== true) {
      var category = data && data.category ? data.category : response.status;
      var trace = data && data.trace_id ? " · 追踪号 " + data.trace_id : "";
      setStatus("流程列表加载失败：" + category + trace, true);
      return;
    }
    var templates = Array.isArray(data.templates) ? data.templates : [];
    renderTemplates(templates);
    setStatus("已加载 " + templates.length + " 个当前租户可见流程。");
  }

  if (frame) {
    frame.addEventListener("load", function () {
      if (!pendingOpen) {
        return;
      }
      pendingOpen = false;
      setStatus("已提交并导航，请在 iframe 中核对模板版本与内容；如果显示错误页请返回重试。");
    });
  }

  var refreshButton = document.getElementById("template-list-refresh");
  if (refreshButton) {
    refreshButton.addEventListener("click", loadTemplates);
  }

  loadTemplates();
})();
