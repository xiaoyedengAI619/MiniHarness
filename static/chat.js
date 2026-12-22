const $ = id => document.getElementById(id);
const main = document.querySelector("main");
const storageKey = "mini-harness.chats." + document.documentElement.dataset.sidebar;
const chats = JSON.parse(localStorage.getItem(storageKey) || "[]");
const makeChat = scene => ({window: crypto.randomUUID(), scene, title: "新对话"});
let chat = chats[0] || makeChat("device");
let busy = false;
let active = false;
const names = {search:"查询", calculator:"计算", todo:"待办", weather:"天气", current_time:"时间", simulate_sms:"短信预览"};
const scenes = {
  device: {intro:"查设备、算续航，或记下接下来的任务。", label:"设备续航", prompt:"查询设备 A 并计算它的理论续航"},
  shop: {intro:"查订单、算金额，或记下需要跟进的事。", label:"订单查询", prompt:"查询订单 123456 的状态和总金额"},
  support: {intro:"查订单、问退货规则，或模拟登录短信。请勿输入手机号或验证码。", label:"短信预览", prompt:"模拟给骑手发送验证码"}
};

function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text !== undefined) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}

function icon(id) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS(svg.namespaceURI, "use");
  use.setAttribute("href", "#" + id);
  svg.append(use);
  return svg;
}

function menu(show) {
  document.querySelector("aside").classList.toggle("open", show);
  $("shade").hidden = !show;
}

function navigation() {
  $("history").replaceChildren();
  for (const item of chats.includes(chat) ? chats : [chat, ...chats]) {
    const button = element("button", undefined, item === chat ? "active" : "");
    button.append(icon("bubble"), element("span", item.title));
    button.title = item.title;
    button.onclick = () => select(item);
    $("history").append(button);
  }
  $("scene").value = chat.scene;
  const scene = scenes[chat.scene];
  $("intro").textContent = scene.intro;
  $("example").querySelector("span").textContent = scene.label;
  $("example").dataset.prompt = scene.prompt;
}

function message(mine, text, steps = []) {
  const row = element("div", undefined, mine ? "row mine" : "row");
  const body = element("div");
  if (!mine) row.append(icon("mark"));
  body.append(element("div", text, "message"));
  if (steps.length) {
    const details = element("details");
    details.append(element("summary", "工具调用 · " + steps.length));
    for (const step of steps) {
      details.append(element("div", (names[step.name] || step.name) + (step.ok ? " · 成功" : " · 未完成")));
    }
    body.append(details);
  }
  row.append(body);
  $("feed").append(row);
}

function layout() {
  const empty = !$("feed").childElementCount;
  main.classList.toggle("empty", empty);
  $("welcome").hidden = !empty;
  $("scroll").scrollTop = $("scroll").scrollHeight;
}

function render(data) {
  $("feed").replaceChildren();
  for (const turn of data.messages) {
    message(true, turn.question);
    message(false, turn.answer, turn.steps);
  }
  active = data.active !== null;
  if (active) message(true, data.active);
  $("recover").hidden = !active;
  $("notice").textContent = data.error || "";
  $("count").textContent = data.todos.filter(t => t.status === "pending").length;
  $("list").replaceChildren();
  if (!data.todos.length) $("list").append(element("div", "暂时没有待办，在对话中说“添加待办”即可创建。"));
  for (const t of data.todos) {
    const item = element("div", t.content);
    item.append(element("small", "#" + t.id + " · " + ({pending:"待处理", done:"已完成", cancelled:"已取消"})[t.status]));
    $("list").append(item);
  }
  layout();
}

function controls() {
  for (const button of document.querySelectorAll("button:not(#close),select")) button.disabled = busy;
  $("send").disabled = busy || active || !$("question").value.trim();
  $("question").disabled = busy || active;
}

function remember(text) {
  const index = chats.indexOf(chat);
  if (index < 0) chat.title = text.slice(0, 32);
  else chats.splice(index, 1);
  chats.unshift(chat);
  localStorage.setItem(storageKey, JSON.stringify(chats));
}

async function request(action, text) {
  if (busy) return;
  busy = true;
  controls();
  $("notice").textContent = "";
  if (action === "send") {
    // 打开长请求前保存窗口编号，刷新后仍可找回中断任务。
    remember(text);
    message(true, text);
    $("question").value = "";
    $("question").style.height = "";
  }
  if (action === "send" || action === "resume") message(false, "正在处理…");
  layout();
  try {
    const response = await fetch("/api", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({window:chat.window, scene:chat.scene, action, text})});
    if (!response.ok) throw Error("request");
    const data = await response.json();
    if (data.error && !data.active && text) $("question").value = text;
    navigation();
    render(data);
  } catch {
    $("notice").textContent = "请确认本地服务已启动、浏览器允许 Cookie，然后刷新页面核实任务状态。";
    if (text) $("question").value = text;
    if (action === "send" || action === "resume") $("feed").lastElementChild?.remove();
    layout();
  } finally {
    busy = false;
    controls();
    if (action !== "load" && !active) $("question").focus();
  }
}

function select(item) {
  if (busy) return;
  chat = item;
  menu(false);
  $("question").value = "";
  navigation();
  render({messages:[], todos:[], active:null});
  request("load");
}
$("new").onclick = () => select(makeChat(chat.scene));
$("scene").onchange = e => select(makeChat(e.target.value));
$("tasks").onclick = () => $("drawer").showModal();
$("close").onclick = () => $("drawer").close();
$("memoryClose").onclick = () => $("memory").close();
$("clearMemory").onclick = () => {
  $("nickname").value = "";
  $("style").value = "";
};

async function editMemory(action) {
  const saving = action === "save";
  const data = {action};
  if (saving) {
    data.nickname = $("nickname").value;
    data.style = $("style").value;
  }
  $("memoryError").textContent = "";
  $("saveMemory").disabled = true;
  $("memoryForm").hidden = !saving;
  try {
    const response = await fetch("/api/memory", {method:"POST",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "无法读取记忆");
    $("nickname").value = result.profile.nickname || "";
    $("style").value = result.profile.style || "";
    if (saving) {
      $("memory").close();
      $("notice").textContent = Object.keys(result.profile).length ? "记忆已更新" : "跨对话记忆已清空";
    }
  } catch (error) {
    if (saving) $("memoryError").textContent = error.message;
    else {
      $("memory").close();
      $("notice").textContent = "无法读取记忆，请允许本地 Cookie 后刷新。";
    }
  } finally {
    $("memoryForm").hidden = false;
    $("saveMemory").disabled = false;
  }
}
$("memoryButton").onclick = () => {
  $("memory").showModal();
  editMemory("load");
};
$("memoryForm").onsubmit = e => {
  e.preventDefault();
  editMemory("save");
};
$("menuButton").onclick = () => menu(true);
$("shade").onclick = () => menu(false);
$("resume").onclick = () => request("resume");
$("stop").onclick = () => request("stop");
$("composer").onsubmit = e => {
  e.preventDefault();
  if (!$("send").disabled) request("send", $("question").value.trim());
};
$("question").oninput = function () {
  this.style.height = "auto";
  this.style.height = this.scrollHeight + "px";
  controls();
};
$("question").onkeydown = e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
};
for (const b of document.querySelectorAll("[data-prompt]")) {
  b.onclick = () => {
    $("question").value = b.dataset.prompt;
    controls();
    $("question").focus();
  };
}
select(chat);
