// 凭据仅从密码框提交给本机服务，绝不写入聊天、URL 或浏览器存储。
const modelPicker = (() => {
  const byId = id => document.getElementById(id);
  const panel = byId("modelSettings");
  const button = byId("modelButton");
  const input = byId("apiKey");
  const choice = byId("modelChoice");
  const feedback = byId("settingsFeedback");
  const demo = byId("demoPanel");
  let available = [];
  const ready = () => button.dataset.configured === "true";

  async function post(url, body) {
    let response, result;
    try {
      response = await fetch(url, {method:"POST", headers:{"Content-Type":"application/json"},
                                   body: JSON.stringify(body)});
      result = await response.json();
    } catch {
      throw new Error("无法连接本机服务，请检查启动窗口。");
    }
    if (!response.ok) throw new Error(result.error || "请求未完成，请重试。");
    return result;
  }

  function status(data) {
    button.dataset.configured = String(data.configured);
    button.dataset.temporary = String(data.temporary);
    button.querySelector("i").classList.toggle("ready", data.configured);
    button.querySelector("span").textContent = data.configured ? data.model : "连接模型 · 免 Key 体验";
    const line = byId("connectionStatus");
    line.dataset.state = data.configured ? "ready" : "";
    line.textContent = data.configured
      ? (data.temporary ? "本次选择 · " : "本地配置 · ") + data.model
      : "填写自己的 Key，或直接体验本地演示。";
    input.placeholder = data.configured ? "留空沿用当前 Key" : "粘贴你的 DeepSeek API Key";
    byId("resetModel").hidden = !data.temporary;
    if (data.models) available = data.models;
  }

  function message(text, error = false) {
    feedback.textContent = text;
    feedback.dataset.state = error ? "error" : "";
  }

  function clearChoices() {
    choice.replaceChildren(new Option("请先验证 Key", ""));
    choice.disabled = byId("applyModel").disabled = true;
    message("");
  }

  function choices(names) {
    choice.replaceChildren(...names.map(name => new Option(name, name)));
    const current = button.querySelector("span").textContent;
    if (names.includes(current)) choice.value = current;
    choice.disabled = byId("applyModel").disabled = false;
  }

  function open() {
    clearChoices();
    status({configured:ready(), temporary:button.dataset.temporary === "true",
            model:button.querySelector("span").textContent});
    if (ready() && available.length) choices(available);
    panel.showModal();
    if (ready()) (choice.disabled ? byId("verifyKey") : choice).focus();
  }

  async function submit(action) {
    const key = input.value.trim();
    if (action !== "reset" && !key && !ready()) {
      message("请填写 DeepSeek API Key，或选择免 Key 体验。", true);
      input.focus();
      return;
    }
    const lock = [input, byId("verifyKey"), byId("resetModel"), byId("applyModel"), byId("offlineDemo"), choice];
    for (const control of lock) control.disabled = true;
    message(action === "verify" ? "正在连接 DeepSeek 并读取模型列表…" : "正在更新模型设置…");
    try {
      const result = await post("/api/model", action === "reset" ? {action} : {action, key, model:choice.value});
      if (action === "verify") {
        if (!panel.open) return;
        choices(result.models);
        message("验证通过。请选择模型，再点击「使用此模型」。");
      } else {
        status(result);
        input.value = "";
        clearChoices();
        if (action === "apply") {
          panel.close();
          byId("notice").textContent = "已切换到 " + result.model + "，下一次提问生效。";
        } else {
          message(result.configured ? "已清除临时配置，恢复本地配置。" : "已清除临时配置。");
        }
      }
    } catch (error) {
      clearChoices();
      message(error.message, true);
    } finally {
      for (const control of lock) control.disabled = false;
      choice.disabled = byId("applyModel").disabled = !choice.value;
    }
  }

  async function showDemo(scene) {
    const tabs = demo.querySelectorAll(".demo-tabs button");
    for (const tab of tabs) {
      tab.setAttribute("aria-pressed", String(tab.value === scene));
      tab.disabled = true;
    }
    try {
      const result = await post("/api/demo", {scene});
      byId("demoQuestion").textContent = result.question;
      byId("demoAnswer").textContent = result.answer;
      byId("demoTrace").textContent = result.trace.join("\n");
    } catch (error) {
      byId("demoQuestion").textContent = "";
      byId("demoAnswer").textContent = error.message;
      byId("demoTrace").textContent = "";
    } finally {
      for (const tab of tabs) tab.disabled = false;
    }
  }

  input.oninput = () => {
    clearChoices();
    if (!input.value && available.length) choices(available);
  };
  input.onkeydown = e => { if (e.key === "Enter") byId("verifyKey").click(); };
  button.onclick = open;
  byId("closeSettings").onclick = () => panel.close();
  panel.onclose = () => { input.value = ""; clearChoices(); };
  byId("verifyKey").onclick = () => submit("verify");
  byId("applyModel").onclick = () => submit("apply");
  byId("resetModel").onclick = () => submit("reset");
  byId("offlineDemo").onclick = () => {
    panel.close();
    demo.showModal();
    showDemo(document.body.dataset.scene);
  };
  for (const tab of demo.querySelectorAll(".demo-tabs button")) tab.onclick = () => showDemo(tab.value);
  byId("closeDemo").onclick = () => demo.close();
  byId("demoConnect").onclick = () => { demo.close(); open(); };
  window.addEventListener("focus", async () => {
    if (!panel.open) {
      try { status(await post("/api/model", {action:"status"})); } catch { /* 服务停止时保留草稿。 */ }
    }
  });
  return {ready, open};
})();
