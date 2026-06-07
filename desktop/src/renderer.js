const API_BASE = window.arcgisAI?.apiBaseUrl || "http://127.0.0.1:8765";

const chatMessages = document.getElementById("chatMessages");
const messageInput = document.getElementById("messageInput");
const sendBtn = document.getElementById("sendBtn");
const chatInputArea = document.getElementById("chatInputArea");
const phaseBadge = document.getElementById("phaseBadge");
const schemaEmpty = document.getElementById("schemaEmpty");
const schemaJson = document.getElementById("schemaJson");

let sessionId = null;
let isLoading = false;
let pendingQuestion = null;

const PHASE_LABELS = {
  chatting: "Sohbet",
  schema_review: "Şema İnceleme",
  publishing: "Yayınlanıyor",
  done: "Tamamlandı",
};

async function api(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || `HTTP ${res.status}`);
  }
  return data;
}

function setLoading(loading) {
  isLoading = loading;
  sendBtn.disabled = loading;
  messageInput.disabled = loading;
}

function updatePhase(phase) {
  phaseBadge.textContent = PHASE_LABELS[phase] || phase;
  phaseBadge.className = "phase-badge";
  if (phase === "schema_review") phaseBadge.classList.add("review");
  if (phase === "done") phaseBadge.classList.add("done");
  if (phase === "chatting") phaseBadge.classList.add("active");
}

function scrollToBottom() {
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function addMessage(role, text, extraClass = "") {
  const wrapper = document.createElement("div");
  wrapper.className = `message ${role} ${extraClass}`;

  const label = document.createElement("div");
  label.className = "message-label";
  label.textContent = role === "user" ? "Siz" : "Asistan";

  const bubble = document.createElement("div");
  bubble.className = "message-bubble";
  bubble.textContent = text;

  wrapper.appendChild(label);
  wrapper.appendChild(bubble);
  chatMessages.appendChild(wrapper);
  scrollToBottom();
  return bubble;
}

function addSystemMessage(text, type = "") {
  const el = document.createElement("div");
  el.className = `system-message ${type}`;
  el.textContent = text;
  chatMessages.appendChild(el);
  scrollToBottom();
}

function showSchema(schema) {
  if (!schema) {
    schemaEmpty.classList.remove("hidden");
    schemaJson.classList.add("hidden");
    return;
  }
  schemaEmpty.classList.add("hidden");
  schemaJson.classList.remove("hidden");
  schemaJson.textContent = JSON.stringify(schema, null, 2);
}

function renderQuestion(container, question, onSelect) {
  const block = document.createElement("div");
  block.className = "question-block";

  const qText = document.createElement("div");
  qText.className = "question-text";
  qText.textContent = question.text;
  block.appendChild(qText);

  const grid = document.createElement("div");
  grid.className = "options-grid";

  question.options.forEach((opt) => {
    const btn = document.createElement("button");
    btn.className = "option-btn";
    btn.textContent = opt.label;
    btn.dataset.id = opt.id;
    btn.addEventListener("click", () => {
      grid.querySelectorAll(".option-btn").forEach((b) => (b.disabled = true));
      btn.classList.add("selected");
      onSelect(opt.id);
    });
    grid.appendChild(btn);
  });

  block.appendChild(grid);
  container.appendChild(block);
}

function handleAssistantResponse(data) {
  updatePhase(data.phase);

  const messageText = data.message || "";
  const bubble = addMessage("assistant", messageText);

  if (data.type === "question" && data.question) {
    pendingQuestion = data.question;
    renderQuestion(bubble, data.question, (selectedId) => {
      handleQuestionAnswer(data.question.id, [selectedId]);
    });
  }

  if (data.type === "schema_proposal" && data.schema) {
    showSchema(data.schema);
  }

  if (data.confirmation && data.confirmation.question) {
    pendingQuestion = data.confirmation.question;
    renderQuestion(bubble, data.confirmation.question, (selectedId) => {
      handleConfirmation(selectedId);
    });
  }

  if (data.type === "ready_to_publish") {
    publishSchema(data.publish_mode);
  }

  if (data.type === "cancelled") {
    addSystemMessage(data.message, "error");
    chatInputArea.classList.remove("hidden");
  }
}

async function handleQuestionAnswer(questionId, selectedIds) {
  if (isLoading || !sessionId) return;
  setLoading(true);

  const labels = selectedIds.join(", ");
  addMessage("user", `Seçim: ${labels}`);

  try {
    const data = await api(`/api/sessions/${sessionId}/answer`, {
      method: "POST",
      body: JSON.stringify({ question_id: questionId, selected_ids: selectedIds }),
    });
    pendingQuestion = null;
    handleAssistantResponse(data);
  } catch (err) {
    addSystemMessage(`Hata: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

async function handleConfirmation(selectedId) {
  if (isLoading || !sessionId) return;
  setLoading(true);

  addMessage("user", `Seçim: ${selectedId}`);

  try {
    if (selectedId === "cancel") {
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "cancel" }),
      });
      handleAssistantResponse(data);
      return;
    }

    if (selectedId === "revise") {
      chatInputArea.classList.remove("hidden");
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "revise", revision_note: "Şemayı düzeltmek istiyorum." }),
      });
      showSchema(null);
      handleAssistantResponse(data);
      return;
    }

    if (selectedId === "arcgis" || selectedId === "postgis") {
      const data = await api(`/api/sessions/${sessionId}/confirm`, {
        method: "POST",
        body: JSON.stringify({ action: "approve", publish_mode: selectedId }),
      });
      handleAssistantResponse(data);
      return;
    }
  } catch (err) {
    addSystemMessage(`Hata: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

async function publishSchema(publishMode) {
  setLoading(true);
  addSystemMessage("Katman yayınlanıyor, lütfen bekleyin...");

  try {
    const data = await api(`/api/sessions/${sessionId}/publish`, {
      method: "POST",
      body: JSON.stringify({ publish_mode: publishMode }),
    });

    updatePhase(data.phase);
    addSystemMessage("Katman başarıyla yayınlandı!", "success");

    const urlEl = document.createElement("div");
    urlEl.className = "service-url";
    urlEl.innerHTML = `Servis URL: <a href="${data.service_url}" target="_blank">${data.service_url}</a>`;
    chatMessages.appendChild(urlEl);
    scrollToBottom();
  } catch (err) {
    addSystemMessage(`Yayınlama hatası: ${err.message}`, "error");
    chatInputArea.classList.remove("hidden");
  } finally {
    setLoading(false);
  }
}

async function sendMessage() {
  const text = messageInput.value.trim();
  if (!text || isLoading || !sessionId) return;

  setLoading(true);
  messageInput.value = "";
  addMessage("user", text);

  const loadingBubble = addMessage("assistant", "Düşünüyor");
  loadingBubble.classList.add("loading-dots");

  try {
    const data = await api(`/api/sessions/${sessionId}/message`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });

    loadingBubble.parentElement.remove();
    handleAssistantResponse(data);
  } catch (err) {
    loadingBubble.parentElement.remove();
    addSystemMessage(`Hata: ${err.message}`, "error");
  } finally {
    setLoading(false);
  }
}

async function initSession() {
  setLoading(true);
  try {
    const data = await api("/api/sessions", { method: "POST" });
    sessionId = data.session_id;
    updatePhase(data.phase);
    addMessage("assistant", data.message);
  } catch (err) {
    addSystemMessage(
      `API bağlantısı kurulamadı: ${err.message}. Python backend çalışıyor mu?`,
      "error"
    );
  } finally {
    setLoading(false);
  }
}

sendBtn.addEventListener("click", sendMessage);

messageInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMessage();
  }
});

initSession();
