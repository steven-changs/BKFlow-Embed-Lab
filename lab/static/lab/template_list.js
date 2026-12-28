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
    editUrl: root.dataset.editUrl,
    createUrl: root.dataset.createUrl,
    copyUrl: root.dataset.copyUrl,
    taskUrl: root.dataset.taskUrl,
    updateUrl: root.dataset.updateUrl,
    deleteUrl: root.dataset.deleteUrl,
    usersUrl: root.dataset.usersUrl,
    grantsUrl: root.dataset.grantsUrl,
    grantUrl: root.dataset.grantUrl,
    revokeUrl: root.dataset.revokeUrl,
    capabilitiesUrl: root.dataset.capabilitiesUrl,
    capabilityUrl: root.dataset.capabilityUrl,
    capabilityRevokeUrl: root.dataset.capabilityRevokeUrl,
  };

  var body = document.getElementById("template-list-body");
  var statusNode = document.getElementById("template-list-status");
  var resultNode = document.getElementById("template-action-result");
  var createButton = document.getElementById("template-create");
  var form = document.getElementById("template-open-form");
  var templateInput = document.getElementById("template-open-id");
  var frame = document.getElementById("template-canvas-frame");
  var emptyNode = document.getElementById("template-canvas-empty");

  var renamePanel = document.getElementById("template-rename-panel");
  var renameTarget = document.getElementById("template-rename-target");
  var renameInput = document.getElementById("template-rename-name");
  var renameSave = document.getElementById("template-rename-save");
  var renameCancel = document.getElementById("template-rename-cancel");

  var grantPanel = document.getElementById("template-grant-panel");
  var grantTarget = document.getElementById("template-grant-target");
  var grantUserSelect = document.getElementById("template-grant-user");
  var grantPermissionSelect = document.getElementById("template-grant-permission");
  var grantAdd = document.getElementById("template-grant-add");
  var grantClose = document.getElementById("template-grant-close");
  var grantStatus = document.getElementById("template-grant-status");
  var grantList = document.getElementById("template-grant-list");

  var platformOpen = document.getElementById("platform-grant-open");
  var platformPanel = document.getElementById("platform-grant-panel");
  var platformUserSelect = document.getElementById("platform-user-select");
  var platformCapEdit = document.getElementById("platform-cap-edit");
  var platformCapTask = document.getElementById("platform-cap-task");
  var platformCapSave = document.getElementById("platform-cap-save");
  var platformGrantClose = document.getElementById("platform-grant-close");
  var platformGrantStatus = document.getElementById("platform-grant-status");
  var platformGrantList = document.getElementById("platform-grant-list");

  var pendingOpen = false;
  var canManage = false;
  var busy = false;
  var activeTemplateId = "";
  var renameTemplateId = "";
  var grantTemplateId = "";
  var platformUsers = [];
  var platformGrants = [];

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

  function setGrantStatus(text, isError) {
    if (!grantStatus) {
      return;
    }
    grantStatus.textContent = text;
    if (isError) {
      grantStatus.classList.add("notice-error");
    } else {
      grantStatus.classList.remove("notice-error");
    }
  }

  function setPlatformStatus(text, isError) {
    if (!platformGrantStatus) {
      return;
    }
    platformGrantStatus.textContent = text;
    if (isError) {
      platformGrantStatus.classList.add("notice-error");
    } else {
      platformGrantStatus.classList.remove("notice-error");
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

  function setBusyState(disabled) {
    if (createButton) {
      createButton.disabled = disabled;
    }
    if (renameSave) {
      renameSave.disabled = disabled;
    }
    if (grantAdd) {
      grantAdd.disabled = disabled;
    }
    if (platformCapSave) {
      platformCapSave.disabled = disabled;
    }
    document.querySelectorAll(".template-manage-btn").forEach(function (button) {
      if (!button.dataset.noVersion) {
        button.disabled = disabled;
      }
    });
    document.querySelectorAll(".grant-revoke-btn").forEach(function (button) {
      button.disabled = disabled;
    });
  }

  function errorText(data, response) {
    var category = data && data.category ? data.category : (response ? response.status : "network_error");
    var trace = data && data.trace_id ? " · 追踪号 " + data.trace_id : "";
    var message = data && data.message ? "（" + data.message + "）" : "";
    return category + message + trace;
  }

  async function requestJson(url, options) {
    var response = null;
    var data = null;
    try {
      response = await fetch(url, options);
      data = await response.json();
    } catch (err) {
      data = null;
    }
    return { response: response, data: data };
  }

  async function postJson(url, payload) {
    return requestJson(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-CSRFToken": csrfToken(),
      },
      body: JSON.stringify(payload || {}),
      credentials: "same-origin",
      cache: "no-store",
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
      create: "新流程已创建，正在进入流程编辑页面；请在 iframe 中继续编辑并发布。",
      copy: "副本流程已创建，正在进入流程编辑页面；请在 iframe 中继续编辑并发布。",
      task: "任务已创建但未启动；任务编号可用于 task_view 场景配置或后续查看。",
    };
    var hint = document.createElement("p");
    hint.className = "notice notice-warn";
    hint.textContent = hints[action] || "";
    resultNode.appendChild(hint);
  }

  function openTemplate(templateId, mode) {
    if (!form || !templateInput || !frame) {
      return;
    }
    form.action = mode === "edit" ? cfg.editUrl : cfg.openUrl;
    templateInput.value = templateId;
    activeTemplateId = templateId;
    frame.hidden = false;
    if (emptyNode) {
      emptyNode.hidden = true;
    }
    pendingOpen = true;
    setStatus(mode === "edit" ? "正在申请 EDIT Token 并加载流程编辑画布…" : "正在申请 Token 并加载流程画布…");
    form.submit();
  }

  function openRenamePanel(item) {
    if (!renamePanel || !renameInput) {
      return;
    }
    renameTemplateId = item.id;
    if (renameTarget) {
      renameTarget.textContent = "流程 " + item.id + " · 当前名称：" + item.name;
    }
    renameInput.value = item.name || "";
    renamePanel.hidden = false;
    renameInput.focus();
    renameInput.select();
  }

  function closeRenamePanel() {
    renameTemplateId = "";
    if (renamePanel) {
      renamePanel.hidden = true;
    }
  }

  async function submitRename() {
    if (busy || !renameTemplateId || !renameInput) {
      return;
    }
    var name = renameInput.value.trim();
    if (!name) {
      setStatus("重命名失败：流程名称不能为空", true);
      return;
    }
    var templateId = renameTemplateId;
    busy = true;
    setBusyState(true);
    setStatus("正在重命名流程…");
    var result = await postJson(cfg.updateUrl, { template_id: templateId, name: name });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        closeRenamePanel();
        await loadTemplates();
        setStatus("流程 " + templateId + " 已重命名为：" + result.data.updated.name);
      } else {
        setStatus("重命名失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  async function deleteTemplate(item) {
    if (busy) {
      return;
    }
    if (!window.confirm("确认删除流程 " + item.id + "（" + item.name + "）？该操作不可恢复。")) {
      return;
    }
    busy = true;
    setBusyState(true);
    setStatus("正在删除流程 " + item.id + " …");
    var result = await postJson(cfg.deleteUrl, { template_id: item.id });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        if (activeTemplateId === item.id && frame) {
          frame.src = "about:blank";
          frame.hidden = true;
          if (emptyNode) {
            emptyNode.hidden = false;
          }
          activeTemplateId = "";
        }
        if (renameTemplateId === item.id) {
          closeRenamePanel();
        }
        if (grantTemplateId === item.id) {
          closeGrantPanel();
        }
        await loadTemplates();
        setStatus("流程 " + item.id + " 已删除。");
      } else {
        setStatus("删除失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  function renderGrants(items) {
    if (!grantList) {
      return;
    }
    grantList.replaceChildren();
    if (!items.length) {
      var empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "暂无授权记录";
      grantList.appendChild(empty);
      return;
    }
    items.forEach(function (grant) {
      var li = document.createElement("li");
      li.className = "grant-item";
      var text = document.createElement("span");
      text.textContent = grant.username + " · " + (grant.permission === "edit" ? "编辑" : "查看");
      var button = document.createElement("button");
      button.type = "button";
      button.className = "btn grant-revoke-btn";
      button.textContent = "解除授权";
      button.addEventListener("click", function () {
        revokeGrant(grant.username);
      });
      li.appendChild(text);
      li.appendChild(button);
      grantList.appendChild(li);
    });
  }

  async function loadGrants() {
    if (!grantTemplateId) {
      return;
    }
    var result = await requestJson(
      cfg.grantsUrl + "?template_id=" + encodeURIComponent(grantTemplateId),
      {
        method: "GET",
        headers: { "Accept": "application/json" },
        credentials: "same-origin",
        cache: "no-store",
      }
    );
    if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
      renderGrants(Array.isArray(result.data.grants) ? result.data.grants : []);
    } else {
      setGrantStatus("授权列表加载失败：" + errorText(result.data, result.response), true);
    }
  }

  async function loadGrantUsers() {
    if (!grantUserSelect) {
      return;
    }
    grantUserSelect.replaceChildren();
    var result = await requestJson(cfg.usersUrl, {
      method: "GET",
      headers: { "Accept": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!result.response || result.response.status !== 200 || !result.data || result.data.ok !== true) {
      var failed = document.createElement("option");
      failed.value = "";
      failed.textContent = "用户列表加载失败";
      grantUserSelect.appendChild(failed);
      setGrantStatus("用户列表加载失败：" + errorText(result.data, result.response), true);
      if (grantAdd) {
        grantAdd.disabled = true;
      }
      return;
    }
    var users = Array.isArray(result.data.users) ? result.data.users : [];
    if (!users.length) {
      var empty = document.createElement("option");
      empty.value = "";
      empty.textContent = "当前租户暂无可授权的其他用户";
      grantUserSelect.appendChild(empty);
      if (grantAdd) {
        grantAdd.disabled = true;
      }
      return;
    }
    users.forEach(function (user) {
      var option = document.createElement("option");
      option.value = user.username;
      var roles = Array.isArray(user.roles) ? user.roles.join("/") : "";
      option.textContent = user.username + (roles ? "（" + roles + "）" : "");
      grantUserSelect.appendChild(option);
    });
    if (grantAdd) {
      grantAdd.disabled = false;
    }
  }

  async function openGrantPanel(item) {
    if (!grantPanel) {
      return;
    }
    grantTemplateId = item.id;
    if (grantTarget) {
      grantTarget.textContent = "流程 " + item.id + " · " + item.name;
    }
    grantPanel.hidden = false;
    setGrantStatus("正在加载同租户用户与授权记录…");
    if (grantList) {
      grantList.replaceChildren();
    }
    await Promise.all([loadGrantUsers(), loadGrants()]);
    if (!grantStatus.classList.contains("notice-error")) {
      setGrantStatus("请选择同租户用户与权限后添加授权。");
    }
  }

  function closeGrantPanel() {
    grantTemplateId = "";
    if (grantPanel) {
      grantPanel.hidden = true;
    }
    if (grantList) {
      grantList.replaceChildren();
    }
    setGrantStatus("");
  }

  async function addGrant() {
    if (busy || !grantTemplateId || !grantUserSelect || !grantPermissionSelect) {
      return;
    }
    var username = grantUserSelect.value;
    if (!username) {
      setGrantStatus("请选择有效的同租户用户", true);
      return;
    }
    var permission = grantPermissionSelect.value;
    busy = true;
    setBusyState(true);
    setGrantStatus("正在保存授权…");
    var result = await postJson(cfg.grantUrl, {
      template_id: grantTemplateId,
      username: username,
      permission: permission,
    });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        renderGrants(Array.isArray(result.data.grants) ? result.data.grants : []);
        await loadTemplates();
        setGrantStatus("已授权 " + username + "：" + (permission === "edit" ? "编辑" : "查看"));
      } else {
        setGrantStatus("授权失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  async function revokeGrant(username) {
    if (busy || !grantTemplateId) {
      return;
    }
    busy = true;
    setBusyState(true);
    setGrantStatus("正在解除授权…");
    var result = await postJson(cfg.revokeUrl, { template_id: grantTemplateId, username: username });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        renderGrants(Array.isArray(result.data.grants) ? result.data.grants : []);
        await loadTemplates();
        setGrantStatus(
          result.data.revoked ? "已解除 " + username + " 的授权" : "授权记录不存在或已解除"
        );
      } else {
        setGrantStatus("解除授权失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  function selectedPlatformUsername() {
    return platformUserSelect ? platformUserSelect.value : "";
  }

  function userPlatformCapabilities(username) {
    return platformGrants
      .filter(function (grant) {
        return grant.username === username;
      })
      .map(function (grant) {
        return grant.capability;
      });
  }

  function updatePlatformChecks() {
    var capabilities = userPlatformCapabilities(selectedPlatformUsername());
    if (platformCapEdit) {
      platformCapEdit.checked = capabilities.indexOf("edit") !== -1;
    }
    if (platformCapTask) {
      platformCapTask.checked = capabilities.indexOf("task") !== -1;
    }
  }

  function capabilityLabel(capability) {
    return capability === "edit" ? "编辑流程" : "任务操作";
  }

  function renderPlatformGrants() {
    if (!platformGrantList) {
      return;
    }
    platformGrantList.replaceChildren();
    if (!platformGrants.length) {
      var empty = document.createElement("li");
      empty.className = "muted";
      empty.textContent = "暂无平台授权";
      platformGrantList.appendChild(empty);
      return;
    }
    platformGrants.forEach(function (grant) {
      var li = document.createElement("li");
      li.className = "grant-item";
      var text = document.createElement("span");
      text.textContent =
        grant.username + "（" + grant.tenant_id + "）· " + capabilityLabel(grant.capability);
      var button = document.createElement("button");
      button.type = "button";
      button.className = "btn grant-revoke-btn";
      button.textContent = "解除";
      button.addEventListener("click", function () {
        revokePlatformCapability(grant.username, grant.capability);
      });
      li.appendChild(text);
      li.appendChild(button);
      platformGrantList.appendChild(li);
    });
  }

  function renderPlatformUsers() {
    if (!platformUserSelect) {
      return;
    }
    platformUserSelect.replaceChildren();
    if (!platformUsers.length) {
      var emptyOption = document.createElement("option");
      emptyOption.value = "";
      emptyOption.textContent = "当前没有可授权的其他用户";
      platformUserSelect.appendChild(emptyOption);
      if (platformCapSave) {
        platformCapSave.disabled = true;
      }
      return;
    }
    platformUsers.forEach(function (user) {
      var option = document.createElement("option");
      option.value = user.username;
      var roles = Array.isArray(user.roles) ? user.roles.join("/") : "";
      option.textContent = user.username + " · " + user.tenant_id + (roles ? "（" + roles + "）" : "");
      platformUserSelect.appendChild(option);
    });
    if (platformCapSave) {
      platformCapSave.disabled = false;
    }
    updatePlatformChecks();
  }

  async function loadPlatformData() {
    var result = await requestJson(cfg.capabilitiesUrl, {
      method: "GET",
      headers: { "Accept": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    if (!result.response || result.response.status !== 200 || !result.data || result.data.ok !== true) {
      setPlatformStatus("平台授权数据加载失败：" + errorText(result.data, result.response), true);
      return false;
    }
    platformUsers = Array.isArray(result.data.users) ? result.data.users : [];
    platformGrants = Array.isArray(result.data.grants) ? result.data.grants : [];
    renderPlatformUsers();
    renderPlatformGrants();
    return true;
  }

  async function openPlatformPanel() {
    if (!platformPanel) {
      return;
    }
    platformPanel.hidden = false;
    setPlatformStatus("正在加载用户与平台授权…");
    var ok = await loadPlatformData();
    if (ok) {
      setPlatformStatus("选择目标用户与能力后点击“保存授权”。");
    }
  }

  function closePlatformPanel() {
    if (platformPanel) {
      platformPanel.hidden = true;
    }
    setPlatformStatus("");
  }

  async function savePlatformCapability() {
    if (busy || !platformUserSelect) {
      return;
    }
    var username = selectedPlatformUsername();
    if (!username) {
      setPlatformStatus("请选择有效的目标用户", true);
      return;
    }
    var capabilities = [];
    if (platformCapEdit && platformCapEdit.checked) {
      capabilities.push("edit");
    }
    if (platformCapTask && platformCapTask.checked) {
      capabilities.push("task");
    }
    busy = true;
    setBusyState(true);
    setPlatformStatus("正在保存平台授权…");
    var result = await postJson(cfg.capabilityUrl, { username: username, capabilities: capabilities });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        platformGrants = Array.isArray(result.data.grants) ? result.data.grants : [];
        renderPlatformGrants();
        updatePlatformChecks();
        var text = capabilities.length
          ? capabilities.map(capabilityLabel).join("、")
          : "无额外能力";
        setPlatformStatus("已保存 " + username + " 的平台授权：" + text);
      } else {
        setPlatformStatus("保存平台授权失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  async function revokePlatformCapability(username, capability) {
    if (busy) {
      return;
    }
    busy = true;
    setBusyState(true);
    setPlatformStatus("正在解除平台授权…");
    var result = await postJson(cfg.capabilityRevokeUrl, { username: username, capability: capability });
    try {
      if (result.response && result.response.status === 200 && result.data && result.data.ok === true) {
        platformGrants = Array.isArray(result.data.grants) ? result.data.grants : [];
        renderPlatformGrants();
        updatePlatformChecks();
        setPlatformStatus(
          result.data.revoked
            ? "已解除 " + username + " 的" + capabilityLabel(capability) + "授权"
            : "平台授权记录不存在或已解除"
        );
      } else {
        setPlatformStatus("解除平台授权失败：" + errorText(result.data, result.response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  async function runManageAction(action, templateId) {
    if (busy) {
      return;
    }
    var url = action === "create" ? cfg.createUrl : action === "copy" ? cfg.copyUrl : cfg.taskUrl;
    var payload = action === "create" ? {} : { template_id: templateId };
    var labels = { create: "创建流程", copy: "复制流程", task: "创建任务" };
    busy = true;
    setBusyState(true);
    setStatus("正在" + (labels[action] || "执行操作") + "…");

    var result = await postJson(url, payload);
    var response = result.response;
    var data = result.data;
    try {
      if (response && response.status === 200 && data && data.ok === true) {
        renderActionResult(data.created, action);
        if (action === "task") {
          setStatus("任务创建成功，任务编号 " + data.created.resource_id + "。");
        } else {
          await loadTemplates();
          setStatus((labels[action] || "操作") + "成功，资源编号 " + data.created.resource_id + "，正在进入编辑页面。");
          openTemplate(data.created.resource_id, "edit");
        }
      } else {
        setStatus((labels[action] || "操作") + "失败：" + errorText(data, response), true);
      }
    } finally {
      busy = false;
      setBusyState(false);
    }
  }

  function makeActionButton(text, className, handler) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = text;
    if (handler) {
      button.addEventListener("click", handler);
    }
    return button;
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

      var statusText = item.is_enabled ? "已启用" : "已停用";
      if (item.grant_permission) {
        statusText += " · 已授权" + (item.grant_permission === "edit" ? "编辑" : "查看");
      }
      row.appendChild(cell(statusText));

      var actionCell = document.createElement("td");
      var actions = document.createElement("div");
      actions.className = "table-actions";

      actions.appendChild(
        makeActionButton("查看画布", "btn btn-primary", function () {
          openTemplate(item.id, "view");
        })
      );

      if (item.can_edit) {
        actions.appendChild(
          makeActionButton("编辑流程", "btn template-manage-btn", function () {
            openTemplate(item.id, "edit");
          })
        );
        actions.appendChild(
          makeActionButton("重命名", "btn template-manage-btn", function () {
            openRenamePanel(item);
          })
        );
      }

      if (canManage) {
        actions.appendChild(
          makeActionButton("复制流程", "btn template-manage-btn", function () {
            runManageAction("copy", item.id);
          })
        );
      }

      if (item.can_task) {
        var taskButton = makeActionButton("创建任务", "btn template-manage-btn", null);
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

      if (item.can_authorize) {
        var grantText = "授权" + (item.grant_count ? "（" + item.grant_count + "）" : "");
        actions.appendChild(
          makeActionButton(grantText, "btn template-manage-btn", function () {
            openGrantPanel(item);
          })
        );
      }

      if (item.can_delete) {
        actions.appendChild(
          makeActionButton("删除流程", "btn btn-danger template-manage-btn", function () {
            deleteTemplate(item);
          })
        );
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
    var result = await requestJson(cfg.listUrl, {
      method: "GET",
      headers: { "Accept": "application/json" },
      credentials: "same-origin",
      cache: "no-store",
    });
    var response = result.response;
    var data = result.data;
    if (!response || response.status !== 200 || !data || data.ok !== true) {
      setStatus("流程列表加载失败：" + errorText(data, response), true);
      return;
    }
    canManage = data.can_manage === true;
    if (createButton) {
      createButton.hidden = !canManage;
    }
    if (platformOpen) {
      platformOpen.hidden = data.can_platform_authorize !== true;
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
      setStatus("已提交并导航，请在 iframe 中核对流程内容；如果显示错误页请返回重试。");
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
  if (renameSave) {
    renameSave.addEventListener("click", submitRename);
  }
  if (renameCancel) {
    renameCancel.addEventListener("click", closeRenamePanel);
  }
  if (renameInput) {
    renameInput.addEventListener("keydown", function (event) {
      if (event.key === "Enter") {
        event.preventDefault();
        submitRename();
      }
    });
  }
  if (grantAdd) {
    grantAdd.addEventListener("click", addGrant);
  }
  if (grantClose) {
    grantClose.addEventListener("click", closeGrantPanel);
  }
  if (platformOpen) {
    platformOpen.addEventListener("click", openPlatformPanel);
  }
  if (platformGrantClose) {
    platformGrantClose.addEventListener("click", closePlatformPanel);
  }
  if (platformUserSelect) {
    platformUserSelect.addEventListener("change", updatePlatformChecks);
  }
  if (platformCapSave) {
    platformCapSave.addEventListener("click", savePlatformCapability);
  }

  loadTemplates();
})();
