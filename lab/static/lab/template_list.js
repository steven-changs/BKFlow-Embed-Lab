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
    createUrl: root.dataset.createUrl,
    copyUrl: root.dataset.copyUrl,
    taskUrl: root.dataset.taskUrl,
  };

  var body = document.getElementById("template-list-body");
  var statusNode = document.getElementById("template-list-status");
  var resultNode = document.getElementById("template-action-result");
  var createButton = document.getElementById("template-create");
  var form = document.getElementById("template-open-form");
  var templateInput = document.getElementById("template-open-id");
  var frame = document.getElementById("template-canvas-frame");
  var emptyNode = document.getElementById("template-canvas-empty");
  var pendingOpen = false;
  var canManage = false;
  var busy = false;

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

  function csrfToken() {
    if (!form) {
      return "";
    }
    var input = form.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  function cell(text) {
    var td = document.createElement("td");
    td.textContent = text === null || text === undefined || text === "" ? "-" : String(text);
    return td;
  }

  function setManageButtonsDisabled(disabled) {
    if (createButton) {
      createButton.disabled = disabled;
    }
    document.querySelectorAll(".template-manage-btn").forEach(function (button) {
      if (!button.dataset.noVersion) {
        button.disabled = disabled;
      }
    });
  }

  function renderActionResult(created, action) {
    if (!resultNode) {
      return;
    }
    resultNode.hidden = false;
    resultNode.replaceChildren();

    var titles = {
      create: "已创建流程",
      copy: "已复制流程",
      task: "已创建任务",
    };
    var title = document.createElement("h2");
    title.textContent = titles[action] || "操作成功";
    resultNode.appendChild(title);

    var dl = document.createElement("dl");
    dl.className = "kv";
    [
      ["资源类型", created.resource_type],
      ["资源编号", created.resource_id],
      ["所属空间", created.space_id],
      ["名称", created.name || "-"],
      ["租户", created.tenant],
    ].forEach(function (row) {
      var dt = document.createElement("dt");
      dt.textContent = row[0];
      var dd = document.createElement("dd");
      dd.textContent = row[1] === null || row[1] === undefined || row[1] === "" ? "-" : String(row[1]);
      dl.appendChild(dt);
      dl.appendChild(dd);
    });
    resultNode.appendChild(dl);

    var hints = {
      create: "新流程已创建并发布 1.0.0；列表已刷新，可直接打开画布或继续复制/创建任务。",
      copy: "副本流程已创建并发布 1.0.0；列表已刷新，可直接打开画布或继续创建任务。",
      task: "任务已创建但未启动；任务编号可用于 task_view 场景配置或后续查看。",
    };
    var hint = document.createElement("p");
    hint.className = "notice notice-warn";
    hint.textContent = hints[action] || "";
    resultNode.appendChild(hint);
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

  async function runManageAction(action, templateId) {
    if (busy) {
      return;
    }
    var url = action === "create" ? cfg.createUrl : action === "copy" ? cfg.copyUrl : cfg.taskUrl;
    var payload = action === "create" ? {} : { template_id: templateId };
    var labels = { create: "创建流程", copy: "复制流程", task: "创建任务" };
    busy = true;
    setManageButtonsDisabled(true);
    setStatus("正在" + (labels[action] || "执行操作") + "…");

    var response;
    var data = null;
    try {
      response = await fetch(url, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "Accept": "application/json",
          "X-CSRFToken": csrfToken(),
        },
        body: JSON.stringify(payload),
        credentials: "same-origin",
        cache: "no-store",
      });
      data = await response.json();
    } catch (err) {
      data = null;
    }

    try {
      if (response && response.status === 200 && data && data.ok === true) {
        renderActionResult(data.created, action);
        if (action === "task") {
          setStatus("任务创建成功，任务编号 " + data.created.resource_id + "。");
        } else {
          await loadTemplates();
          setStatus((labels[action] || "操作") + "成功，资源编号 " + data.created.resource_id + "。");
        }
      } else {
        var category = data && data.category ? data.category : (response ? response.status : "network_error");
        var trace = data && data.trace_id ? " · 追踪号 " + data.trace_id : "";
        setStatus((labels[action] || "操作") + "失败：" + category + trace, true);
      }
    } finally {
      busy = false;
      setManageButtonsDisabled(false);
    }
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
      var actions = document.createElement("div");
      actions.className = "table-actions";

      var openButton = document.createElement("button");
      openButton.type = "button";
      openButton.className = "btn btn-primary";
      openButton.textContent = "申请 Token 并加载画布";
      openButton.addEventListener("click", function () {
        openTemplate(item.id);
      });
      actions.appendChild(openButton);

      if (canManage) {
        var copyButton = document.createElement("button");
        copyButton.type = "button";
        copyButton.className = "btn template-manage-btn";
        copyButton.textContent = "复制流程";
        copyButton.addEventListener("click", function () {
          runManageAction("copy", item.id);
        });
        actions.appendChild(copyButton);

        var taskButton = document.createElement("button");
        taskButton.type = "button";
        taskButton.className = "btn template-manage-btn";
        taskButton.textContent = "创建任务";
        if (!item.version) {
          taskButton.disabled = true;
          taskButton.dataset.noVersion = "true";
          taskButton.title = "该流程没有正式发布版本，不能创建任务";
        } else {
          taskButton.addEventListener("click", function () {
            runManageAction("task", item.id);
          });
        }
        actions.appendChild(taskButton);
      }

      actionCell.appendChild(actions);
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
    canManage = data.can_manage === true;
    if (createButton) {
      createButton.hidden = !canManage;
    }
    var templates = Array.isArray(data.templates) ? data.templates : [];
    renderTemplates(templates);
    if (!busy) {
      setStatus("已加载 " + templates.length + " 个当前租户可见流程。");
    }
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
  if (createButton) {
    createButton.addEventListener("click", function () {
      runManageAction("create");
    });
  }

  loadTemplates();
})();
