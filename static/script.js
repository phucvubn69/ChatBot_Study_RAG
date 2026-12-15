(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const MAX_QUESTION_LEN = 2000;
  const MAX_UPLOAD_MB = Number(document.body.dataset.maxMb) || 50;

  /* ---------- Inline SVG Icon Library (consistent 1.75px stroke) ---------- */
  const ICONS = {
    book: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M8 7h8"/><path d="M8 11h6"/></svg>`,
    spark: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/></svg>`,
    edit: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>`,
    trash: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/></svg>`,
    check: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`,
    alert: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`,
    info: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`,
    bookmark: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
    chevronDown: `<svg class="chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="6 9 12 15 18 9"/></svg>`,
    clock: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>`,
    zap: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`,
    copy: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    arrowRight: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>`,
    close: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`,
    chat: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg>`,
  };

  /* ---------- Application State ---------- */
  const state = {
    user: null,
    health: {
      gemini_configured: document.body.dataset.geminiConfigured === "true",
      model: "",
      embedding_model: "",
    },
    currentView: "dashboard", // "dashboard" | "chat" | "documents"
    documents: [],
    docSearch: "",
    docFilter: "all", // "all" | "pdf" | "docx"
    conversations: [],
    activeConversationId: null,
    activeConversationTitle: "Cuộc trò chuyện mới",
    messages: [],
    selectedDocIds: new Set(),
    chatBusy: false,
    uploadBusy: false,
    renamingConvId: null,
  };

  /* ---------- DOM References ---------- */
  const dom = {
    bootLoader: $("#bootLoader"),
    authView: $("#authView"),
    appShell: $("#appShell"),

    // Auth
    tabLogin: $("#tabLogin"),
    tabRegister: $("#tabRegister"),
    authAlert: $("#authAlert"),
    loginForm: $("#loginForm"),
    registerForm: $("#registerForm"),
    loginIdentifier: $("#loginIdentifier"),
    loginPassword: $("#loginPassword"),
    loginSubmitBtn: $("#loginSubmitBtn"),
    regFullName: $("#regFullName"),
    regUsername: $("#regUsername"),
    regEmail: $("#regEmail"),
    regPassword: $("#regPassword"),
    regPasswordConfirm: $("#regPasswordConfirm"),
    registerSubmitBtn: $("#registerSubmitBtn"),

    // Sidebar & Mobile
    sidebar: $("#sidebar"),
    sidebarBackdrop: $("#sidebarBackdrop"),
    sidebarToggleBtn: $("#sidebarToggleBtn"),
    sidebarCloseBtn: $("#sidebarCloseBtn"),
    mobileViewTitle: $("#mobileViewTitle"),
    mobileNewChatBtn: $("#mobileNewChatBtn"),
    newChatBtn: $("#newChatBtn"),
    navDocBadge: $("#navDocBadge"),
    convCountBadge: $("#convCountBadge"),
    convList: $("#convList"),
    userAvatar: $("#userAvatar"),
    userDisplayName: $("#userDisplayName"),
    userEmail: $("#userEmail"),
    logoutBtn: $("#logoutBtn"),

    // Global banner
    keyBanner: $("#keyBanner"),

    // Views
    viewDashboard: $("#viewDashboard"),
    viewDocuments: $("#viewDocuments"),
    viewChat: $("#viewChat"),

    // Dashboard
    dashboardGreeting: $("#dashboardGreeting"),
    quickUploadBtn: $("#quickUploadBtn"),
    quickChatBtn: $("#quickChatBtn"),
    dashNewChatLink: $("#dashNewChatLink"),
    statDocs: $("#statDocs"),
    statDocsSub: $("#statDocsSub"),
    statChunks: $("#statChunks"),
    statStorageSub: $("#statStorageSub"),
    statConvs: $("#statConvs"),
    statMsgsSub: $("#statMsgsSub"),
    statGeminiStatus: $("#statGeminiStatus"),
    statModelSub: $("#statModelSub"),
    recentDocsList: $("#recentDocsList"),
    recentConvsList: $("#recentConvsList"),

    // Documents (preserving required IDs)
    docsSummary: $("#docsSummary"),
    resetBtn: $("#resetBtn"),
    dropzone: $("#dropzone"),
    fileInput: $("#fileInput"),
    uploadStatus: $("#uploadStatus"),
    docSearchInput: $("#docSearchInput"),
    docList: $("#docList"),

    // Chat (preserving required IDs)
    chatTitle: $("#chatTitle"),
    renameActiveConvBtn: $("#renameActiveConvBtn"),
    docCount: $("#docCount"),
    scopeToggleBtn: $("#scopeToggleBtn"),
    scopeBtnLabel: $("#scopeBtnLabel"),
    scopePopover: $("#scopePopover"),
    scopeClearBtn: $("#scopeClearBtn"),
    scopeList: $("#scopeList"),
    clearChat: $("#clearChat"),
    messages: $("#messages"),
    activeScopeBar: $("#activeScopeBar"),
    input: $("#input"),
    sendBtn: $("#sendBtn"),
    charCounter: $("#charCounter"),

    // Confirm Dialog & Toasts
    confirmDialog: $("#confirmDialog"),
    confirmTitle: $("#confirmTitle"),
    confirmDesc: $("#confirmDesc"),
    confirmCancelBtn: $("#confirmCancelBtn"),
    confirmOkBtn: $("#confirmOkBtn"),
    toastContainer: $("#toastContainer"),
  };

  /* ---------- Utilities ---------- */
  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    })[ch]);
  }

  function formatBytes(bytes) {
    const n = Number(bytes) || 0;
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  }

  function formatDate(isoStr) {
    if (!isoStr) return "—";
    const normalized = isoStr.includes("T") ? isoStr : isoStr.replace(" ", "T") + "Z";
    const date = new Date(normalized);
    if (Number.isNaN(date.getTime())) return isoStr;
    return new Intl.DateTimeFormat("vi-VN", {
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    }).format(date);
  }

  function formatRelativeTime(isoStr) {
    if (!isoStr) return "";
    const normalized = isoStr.includes("T") ? isoStr : isoStr.replace(" ", "T") + "Z";
    const date = new Date(normalized);
    if (Number.isNaN(date.getTime())) return "";
    const diffSec = Math.floor((Date.now() - date.getTime()) / 1000);
    if (diffSec < 60) return "Vừa xong";
    const diffMin = Math.floor(diffSec / 60);
    if (diffMin < 60) return `${diffMin} phút trước`;
    const diffHr = Math.floor(diffMin / 60);
    if (diffHr < 24) return `${diffHr} giờ trước`;
    const diffDay = Math.floor(diffHr / 24);
    if (diffDay < 7) return `${diffDay} ngày trước`;
    return new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit" }).format(date);
  }

  function getUserInitials(user) {
    if (!user) return "U";
    const label = (user.full_name || user.username || "U").trim();
    const parts = label.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) {
      return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
    }
    return label.slice(0, 2).toUpperCase();
  }

  // XSS-safe Markdown renderer (always escapes raw HTML first)
  function renderMarkdown(rawText) {
    const escaped = esc(rawText || "");
    const codeBlocks = [];

    // Preserve fenced code blocks safely before inline parsing
    let text = escaped.replace(/```(?:[a-zA-Z0-9_+-]+)?\n?([\s\S]*?)```/g, (_, code) => {
      const idx = codeBlocks.length;
      codeBlocks.push(`<pre><code>${code.replace(/\n$/, "")}</code></pre>`);
      return `@@CODEBLOCK_${idx}@@`;
    });

    const formatInline = (line) => {
      let s = line;
      s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
      s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
      s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
      s = s.replace(/\[Nguồn\s+(\d+)\]/g, `<span class="cite-pill">Nguồn $1</span>`);
      return s;
    };
const htmlBlocks = [];
 // Chuyển bảng Markdown (| col1 | col2 |) thành thẻ <table> an toàn (đã escape HTML)
 text = text.replace(
   /(^|\n)([ \t]*\|[^\n]+\|[ \t]*\n[ \t]*\|[ \t:|\-]+\|[ \t]*(?:\n[ \t]*\|[^\n]+\|[ \t]*)+)/g,
   (match, prefix, tableBlock) => {
     const rawRows = tableBlock.trim().split("\n");
     if (rawRows.length < 3 || !rawRows[1].includes("-")) return match;
     const parseRow = (line) =>
       line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
     const headers = parseRow(rawRows[0])
       .map((c) => `<th>${formatInline(c)}</th>`)
       .join("");
     const bodyRows = rawRows
       .slice(2)
       .map(
         (r) =>
           `<tr>${parseRow(r)
             .map((c) => `<td>${formatInline(c)}</td>`)
             .join("")}</tr>`
       )
       .join("");
     const idx = htmlBlocks.length;
     htmlBlocks.push(
       `<div class="md-table-wrap"><table class="md-table"><thead><tr>${headers}</tr></thead><tbody>${bodyRows}</tbody></table></div>`
     );
     return `${prefix}@@HTMLBLOCK_${idx}@@`;
   }
 );
    const lines = text.split("\n");
    const out = [];
    let listTag = null;

    const closeList = () => {
      if (listTag) {
        out.push(`</${listTag}>`);
        listTag = null;
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();
      const codeMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
      if (codeMatch) {
        closeList();
        out.push(codeBlocks[Number(codeMatch[1])]);
        continue;
      }
const htmlMatch = trimmed.match(/^@@HTMLBLOCK_(\d+)@@$/);
   if (htmlMatch) {
     closeList();
     out.push(htmlBlocks[Number(htmlMatch[1])]);
     continue;
   }
   if (/^[-*_]{3,}$/.test(trimmed)) {
     closeList();
     out.push("<hr class=\"md-hr\">");
     continue;
   }
      const headingMatch = line.match(/^#{1,4}\s+(.+)$/);
      if (headingMatch) {
        closeList();
        out.push(`<h4>${formatInline(headingMatch[1])}</h4>`);
        continue;
      }

      const ulMatch = line.match(/^\s*[-*•]\s+(.*)$/);
      if (ulMatch) {
        if (listTag !== "ul") {
          closeList();
          out.push("<ul>");
          listTag = "ul";
        }
        out.push(`<li>${formatInline(ulMatch[1])}</li>`);
        continue;
      }

      const olMatch = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (olMatch) {
        if (listTag !== "ol") {
          closeList();
          out.push("<ol>");
          listTag = "ol";
        }
        out.push(`<li>${formatInline(olMatch[1])}</li>`);
        continue;
      }

      closeList();
      if (trimmed !== "") {
        out.push(`<p>${formatInline(line)}</p>`);
      }
    }

    closeList();
    let html = out.join("");
    html = html.replace(/@@CODEBLOCK_(\d+)@@/g, (_, idx) => codeBlocks[Number(idx)] || "");
    return html || "<p></p>";
  }

  /* ---------- Toast & Confirm Dialog ---------- */
  function showToast(message, type = "info") {
    const toast = document.createElement("div");
    toast.className = `toast is-${type}`;
    const icon = type === "success" ? ICONS.check : type === "error" ? ICONS.alert : ICONS.info;
    toast.innerHTML = `${icon}<span>${esc(message)}</span>`;
    dom.toastContainer.appendChild(toast);
    window.setTimeout(() => {
      toast.remove();
    }, 4200);
  }

  let confirmResolver = null;
  function openConfirm({ title, description, confirmLabel = "Xác nhận xoá" }) {
    dom.confirmTitle.textContent = title;
    dom.confirmDesc.textContent = description;
    dom.confirmOkBtn.textContent = confirmLabel;
    if (typeof dom.confirmDialog.showModal === "function") {
      dom.confirmDialog.showModal();
    } else {
      dom.confirmDialog.setAttribute("open", "");
    }
    return new Promise((resolve) => {
      confirmResolver = resolve;
    });
  }

  function closeConfirm(result) {
    if (dom.confirmDialog.open) {
      dom.confirmDialog.close();
    }
    if (confirmResolver) {
      const fn = confirmResolver;
      confirmResolver = null;
      fn(result);
    }
  }

  dom.confirmCancelBtn.addEventListener("click", () => closeConfirm(false));
  dom.confirmOkBtn.addEventListener("click", () => closeConfirm(true));
  dom.confirmDialog.addEventListener("cancel", (e) => {
    e.preventDefault();
    closeConfirm(false);
  });

  /* ---------- API Helper ---------- */
  async function apiFetch(url, options = {}) {
    const headers = Object.assign({}, options.headers || {});
    if (options.body && !(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }

    const res = await fetch(url, {
      credentials: "same-origin",
      ...options,
      headers,
    });

    let data = {};
    const contentType = res.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      try {
        data = await res.json();
      } catch {
        data = {};
      }
    }

    if (res.status === 401 && !options.ignoreUnauthorized) {
      handleUnauthorized();
    }

    return { ok: res.ok, status: res.status, data };
  }

  function handleUnauthorized() {
    if (!state.user) return;
    resetAppState();
    showAuthView("login");
    showToast("Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.", "error");
  }

  function resetAppState() {
    state.user = null;
    state.documents = [];
    state.conversations = [];
    state.activeConversationId = null;
    state.activeConversationTitle = "Cuộc trò chuyện mới";
    state.messages = [];
    state.selectedDocIds.clear();
    state.docSearch = "";
    state.docFilter = "all";
    dom.uploadStatus.innerHTML = "";
    dom.docSearchInput.value = "";
  }

  /* ---------- Health Check ---------- */
  async function checkHealth() {
    try {
      const res = await apiFetch("/api/health", { ignoreUnauthorized: true });
      if (res.ok && res.data) {
        state.health = {
          gemini_configured: Boolean(res.data.gemini_configured),
          model: res.data.model || "",
          embedding_model: res.data.embedding_model || "",
        };
        dom.keyBanner.hidden = state.health.gemini_configured;
      }
    } catch {
      // Giữ nguyên trạng thái mặc định từ server template
    }
  }

  /* ---------- Auth View & Validation ---------- */
  function clearAuthErrors() {
    dom.authAlert.hidden = true;
    dom.authAlert.innerHTML = "";
    $$(".field-error", dom.authView).forEach((el) => {
      el.textContent = "";
    });
    $$("input.is-invalid", dom.authView).forEach((el) => {
      el.classList.remove("is-invalid");
    });
  }

  function setFieldError(inputId, errId, msg) {
    const input = $(`#${inputId}`);
    const err = $(`#${errId}`);
    if (input) input.classList.toggle("is-invalid", Boolean(msg));
    if (err) err.textContent = msg || "";
  }

  function showAuthAlert(msg) {
    dom.authAlert.innerHTML = `${ICONS.alert}<span>${esc(msg)}</span>`;
    dom.authAlert.hidden = false;
  }

  function switchAuthTab(mode) {
    clearAuthErrors();
    const isLogin = mode === "login";
    dom.tabLogin.classList.toggle("is-active", isLogin);
    dom.tabLogin.setAttribute("aria-selected", String(isLogin));
    dom.tabRegister.classList.toggle("is-active", !isLogin);
    dom.tabRegister.setAttribute("aria-selected", String(!isLogin));
    dom.loginForm.hidden = !isLogin;
    dom.registerForm.hidden = isLogin;
    if (isLogin) {
      dom.loginIdentifier.focus();
    } else {
      dom.regUsername.focus();
    }
  }

  function showAuthView(tab = "login") {
    dom.bootLoader.hidden = true;
    dom.appShell.hidden = true;
    dom.authView.hidden = false;
    switchAuthTab(tab);
  }

  function showWorkspace() {
    dom.bootLoader.hidden = true;
    dom.authView.hidden = true;
    dom.appShell.hidden = false;
    renderUserCard();
  }

  dom.tabLogin.addEventListener("click", () => switchAuthTab("login"));
  dom.tabRegister.addEventListener("click", () => switchAuthTab("register"));

  $$("[data-toggle-pw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = $(`#${btn.dataset.togglePw}`);
      if (!target) return;
      target.type = target.type === "password" ? "text" : "password";
      target.focus();
    });
  });

  dom.loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAuthErrors();

    const identifier = dom.loginIdentifier.value.trim();
    const password = dom.loginPassword.value;

    let valid = true;
    if (!identifier) {
      setFieldError("loginIdentifier", "loginIdentifierErr", "Vui lòng nhập tên đăng nhập hoặc email.");
      valid = false;
    }
    if (!password) {
      setFieldError("loginPassword", "loginPasswordErr", "Vui lòng nhập mật khẩu.");
      valid = false;
    }
    if (!valid) return;

    dom.loginSubmitBtn.disabled = true;
    dom.loginSubmitBtn.querySelector("span").textContent = "Đang đăng nhập…";

    try {
      const res = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ identifier, password }),
        ignoreUnauthorized: true,
      });

      if (!res.ok) {
        showAuthAlert(res.data.error || "Tên đăng nhập hoặc mật khẩu không chính xác.");
      } else {
        dom.loginForm.reset();
        await onAuthenticated(res.data.user);
      }
    } catch {
      showAuthAlert("Không thể kết nối tới máy chủ. Vui lòng thử lại.");
    } finally {
      dom.loginSubmitBtn.disabled = false;
      dom.loginSubmitBtn.querySelector("span").textContent = "Đăng nhập";
    }
  });

  dom.registerForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAuthErrors();

    const fullName = dom.regFullName.value.trim();
    const username = dom.regUsername.value.trim();
    const email = dom.regEmail.value.trim();
    const password = dom.regPassword.value;
    const confirmPw = dom.regPasswordConfirm.value;

    let valid = true;
    if (!/^[a-zA-Z0-9_.-]{3,40}$/.test(username)) {
      setFieldError(
        "regUsername",
        "regUsernameErr",
        "Tên đăng nhập gồm 3–40 ký tự (chữ không dấu, số, _, ., -)."
      );
      valid = false;
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setFieldError("regEmail", "regEmailErr", "Địa chỉ email không hợp lệ.");
      valid = false;
    }
    if (password.length < 6) {
      setFieldError("regPassword", "regPasswordErr", "Mật khẩu cần tối thiểu 6 ký tự.");
      valid = false;
    }
    if (confirmPw !== password) {
      setFieldError("regPasswordConfirm", "regPasswordConfirmErr", "Mật khẩu xác nhận không khớp.");
      valid = false;
    }
    if (!valid) return;

    dom.registerSubmitBtn.disabled = true;
    dom.registerSubmitBtn.querySelector("span").textContent = "Đang tạo tài khoản…";

    try {
      const res = await apiFetch("/api/auth/register", {
        method: "POST",
        body: JSON.stringify({
          username,
          email,
          password,
          full_name: fullName,
        }),
        ignoreUnauthorized: true,
      });

      if (!res.ok) {
        showAuthAlert(res.data.error || "Không thể đăng ký tài khoản. Vui lòng kiểm tra lại.");
      } else {
        dom.registerForm.reset();
        showToast("Đăng ký tài khoản thành công.", "success");
        await onAuthenticated(res.data.user);
      }
    } catch {
      showAuthAlert("Không thể kết nối tới máy chủ. Vui lòng thử lại.");
    } finally {
      dom.registerSubmitBtn.disabled = false;
      dom.registerSubmitBtn.querySelector("span").textContent = "Tạo tài khoản";
    }
  });

  dom.logoutBtn.addEventListener("click", async () => {
    try {
      await apiFetch("/api/auth/logout", { method: "POST", ignoreUnauthorized: true });
    } catch {
      // Vẫn đăng xuất giao diện cục bộ
    }
    resetAppState();
    closeMobileSidebar();
    showAuthView("login");
    showToast("Bạn đã đăng xuất khỏi hệ thống.", "info");
  });

  function renderUserCard() {
    if (!state.user) return;
    const displayName = state.user.full_name || state.user.username;
    dom.userAvatar.textContent = getUserInitials(state.user);
    dom.userDisplayName.textContent = displayName;
    dom.userEmail.textContent = state.user.email || `@${state.user.username}`;
    dom.dashboardGreeting.textContent = `Xin chào ${displayName}. Theo dõi kho tài liệu và các phiên hỏi đáp gần đây của bạn.`;
  }

  async function onAuthenticated(user) {
    state.user = user;
    showWorkspace();
    switchView("dashboard");
    await Promise.all([loadDashboard(), loadDocuments(), loadConversations()]);
    renderWelcomeMessages();
  }

  /* ---------- Navigation & Mobile Drawer ---------- */
  function openMobileSidebar() {
    dom.sidebar.classList.add("is-open");
    dom.sidebarBackdrop.hidden = false;
    dom.sidebarToggleBtn.setAttribute("aria-expanded", "true");
  }

  function closeMobileSidebar() {
    dom.sidebar.classList.remove("is-open");
    dom.sidebarBackdrop.hidden = true;
    dom.sidebarToggleBtn.setAttribute("aria-expanded", "false");
  }

  dom.sidebarToggleBtn.addEventListener("click", () => {
    if (dom.sidebar.classList.contains("is-open")) {
      closeMobileSidebar();
    } else {
      openMobileSidebar();
    }
  });
  dom.sidebarCloseBtn.addEventListener("click", closeMobileSidebar);
  dom.sidebarBackdrop.addEventListener("click", closeMobileSidebar);

  const VIEW_TITLES = {
    dashboard: "Tổng quan",
    chat: "Trợ lý AI",
    documents: "Tài liệu",
  };

  function switchView(viewName) {
    state.currentView = viewName;
    dom.viewDashboard.hidden = viewName !== "dashboard";
    dom.viewDocuments.hidden = viewName !== "documents";
    dom.viewChat.hidden = viewName !== "chat";

    $$(".nav-item[data-view]").forEach((btn) => {
      const active = btn.dataset.view === viewName;
      btn.classList.toggle("is-active", active);
      if (active) {
        btn.setAttribute("aria-current", "page");
      } else {
        btn.removeAttribute("aria-current");
      }
    });

    dom.mobileViewTitle.textContent = VIEW_TITLES[viewName] || "RAG Study Bot";
    closeMobileSidebar();

    if (viewName === "dashboard") {
      loadDashboard();
    } else if (viewName === "documents") {
      loadDocuments();
    } else if (viewName === "chat") {
      if (!state.activeConversationId && state.messages.length === 0) {
        renderWelcomeMessages();
      }
      dom.input.focus();
    }
  }

  $$(".nav-item[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });

  $$("[data-go-view]").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.goView));
  });

  dom.quickUploadBtn.addEventListener("click", () => switchView("documents"));
  dom.quickChatBtn.addEventListener("click", () => startNewChat());
  dom.dashNewChatLink.addEventListener("click", () => startNewChat());

  /* ---------- Dashboard Stats ---------- */
  async function loadDashboard() {
    if (!state.user) return;
    try {
      let res = await apiFetch("/api/dashboard/stats");
      if (res.status === 404) {
        res = await apiFetch("/api/stats");
      }
      if (!res.ok) return;
      renderDashboard(res.data);
    } catch {
      // Bỏ qua lỗi mạng thoáng qua
    }
  }

  function renderDashboard(stats) {
    const totalDocs = Number(stats.total_documents) || 0;
    const pdfCount = Number(stats.pdf_count) || 0;
    const docxCount = Number(stats.docx_count) || 0;
    const totalChunks = Number(stats.total_chunks) || 0;
    const storageBytes = Number(stats.total_storage_bytes) || 0;
    const totalConvs = Number(stats.total_conversations) || 0;
    const totalMsgs = Number(stats.total_messages) || 0;
    const geminiOk = Boolean(stats.gemini_configured);
    const modelName = stats.model || state.health.model || "gemini-2.5-flash";

    dom.statDocs.textContent = totalDocs.toLocaleString("vi-VN");
    dom.statDocsSub.textContent = `${pdfCount} PDF · ${docxCount} DOCX`;
    dom.statChunks.textContent = totalChunks.toLocaleString("vi-VN");
    dom.statStorageSub.textContent = `${formatBytes(storageBytes)} lưu trữ`;
    dom.statConvs.textContent = totalConvs.toLocaleString("vi-VN");
    dom.statMsgsSub.textContent = `${totalMsgs.toLocaleString("vi-VN")} tin nhắn đã lưu`;

    dom.statGeminiStatus.className = `metric-status ${geminiOk ? "is-ready" : "is-warn"}`;
    dom.statGeminiStatus.innerHTML = `<span class="status-dot" aria-hidden="true"></span><span>${geminiOk ? "Sẵn sàng" : "Chưa có API Key"}</span>`;
    dom.statModelSub.textContent = modelName;
    dom.keyBanner.hidden = geminiOk;

    // Recent Documents
    const recentDocs = Array.isArray(stats.recent_documents) ? stats.recent_documents : [];
    if (!recentDocs.length) {
      dom.recentDocsList.innerHTML = `
        <div class="empty-state">
          <p>Bạn chưa tải lên tài liệu học tập nào.</p>
          <button type="button" class="btn btn-secondary btn-sm" id="dashEmptyUploadBtn">Tải tài liệu đầu tiên</button>
        </div>`;
      $("#dashEmptyUploadBtn")?.addEventListener("click", () => switchView("documents"));
    } else {
      dom.recentDocsList.innerHTML = recentDocs.map((doc) => {
        const typeCls = doc.file_type === "pdf" ? "is-pdf" : "is-docx";
        return `
          <div class="list-row">
            <div class="row-main">
              <span class="type-badge ${typeCls}">${esc(doc.file_type)}</span>
              <div class="row-text">
                <span class="row-title" title="${esc(doc.original_name)}">${esc(doc.original_name)}</span>
                <span class="row-meta">${Number(doc.page_count) || 0} trang · ${Number(doc.chunk_count) || 0} đoạn · ${esc(formatRelativeTime(doc.created_at))}</span>
              </div>
            </div>
            <button type="button" class="btn btn-secondary btn-sm" data-ask-doc="${doc.id}">Hỏi đáp</button>
          </div>`;
      }).join("");

      $$("[data-ask-doc]", dom.recentDocsList).forEach((btn) => {
        btn.addEventListener("click", () => {
          const docId = Number(btn.dataset.askDoc);
          askSingleDocument(docId);
        });
      });
    }

    // Recent Conversations
    const recentConvs = Array.isArray(stats.recent_conversations) ? stats.recent_conversations : [];
    if (!recentConvs.length) {
      dom.recentConvsList.innerHTML = `
        <div class="empty-state">
          <p>Chưa có cuộc hội thoại nào được lưu.</p>
          <button type="button" class="btn btn-secondary btn-sm" id="dashEmptyChatBtn">Bắt đầu hỏi đáp</button>
        </div>`;
      $("#dashEmptyChatBtn")?.addEventListener("click", () => startNewChat());
    } else {
      dom.recentConvsList.innerHTML = recentConvs.map((conv) => `
        <button type="button" class="list-row-btn" data-open-conv="${conv.id}">
          <div class="row-main">
            <div class="row-text">
              <span class="row-title" title="${esc(conv.title)}">${esc(conv.title)}</span>
              <span class="row-meta">${Number(conv.message_count) || 0} tin nhắn · ${esc(formatRelativeTime(conv.updated_at))}</span>
            </div>
          </div>
          ${ICONS.arrowRight}
        </button>`).join("");

      $$("[data-open-conv]", dom.recentConvsList).forEach((btn) => {
        btn.addEventListener("click", () => openConversation(Number(btn.dataset.openConv)));
      });
    }
  }

  /* ---------- Document Management & Upload ---------- */
  async function loadDocuments() {
    if (!state.user) return;
    try {
      const res = await apiFetch("/api/documents");
      if (!res.ok) return;
      state.documents = Array.isArray(res.data.documents) ? res.data.documents : [];
      // Remove any scoped IDs that no longer exist
      const validIds = new Set(state.documents.map((d) => d.id));
      for (const id of Array.from(state.selectedDocIds)) {
        if (!validIds.has(id)) state.selectedDocIds.delete(id);
      }
      renderDocuments();
      renderScopeControls();
    } catch {
      // Keep current view
    }
  }

  function renderDocuments() {
    const docs = state.documents;
    const totalChunks = docs.reduce((sum, d) => sum + (Number(d.chunk_count) || 0), 0);
    const totalBytes = docs.reduce((sum, d) => sum + (Number(d.file_size) || 0), 0);

    dom.navDocBadge.textContent = String(docs.length);
    dom.resetBtn.disabled = docs.length === 0;

    if (!docs.length) {
      dom.docsSummary.textContent = "Chưa có tài liệu nào được lập chỉ mục.";
    } else {
      dom.docsSummary.textContent = `${docs.length} tài liệu · ${totalChunks.toLocaleString("vi-VN")} đoạn đã lập chỉ mục · ${formatBytes(totalBytes)}`;
    }

    updateChatDocCount();

    const search = state.docSearch.trim().toLowerCase();
    const filtered = docs.filter((d) => {
      const matchType = state.docFilter === "all" || d.file_type === state.docFilter;
      const matchText = !search || d.original_name.toLowerCase().includes(search);
      return matchType && matchText;
    });

    if (!docs.length) {
      dom.docList.innerHTML = `
        <li class="empty-state">
          <p>Kho tài liệu đang trống. Hãy kéo thả tệp PDF hoặc DOCX vào khung phía trên để bắt đầu.</p>
        </li>`;
      return;
    }

    if (!filtered.length) {
      dom.docList.innerHTML = `
        <li class="empty-state">
          <p>Không tìm thấy tài liệu nào khớp với bộ lọc hiện tại.</p>
        </li>`;
      return;
    }

    dom.docList.innerHTML = filtered.map((d) => {
      const typeCls = d.file_type === "pdf" ? "is-pdf" : "is-docx";
      const statusLabel = d.status === "ready" ? "Sẵn sàng" : d.status === "processing" ? "Đang xử lý" : "Lỗi";
      const statusCls = d.status === "ready" ? "is-ready" : d.status === "processing" ? "is-processing" : "is-error";
      return `
        <li class="doc-row">
          <div class="doc-name-cell">
            <span class="type-badge ${typeCls}">${esc(d.file_type)}</span>
            <div class="doc-name-text">
              <span class="doc-filename" title="${esc(d.original_name)}">${esc(d.original_name)}</span>
              <span class="status-badge ${statusCls}">${statusLabel}</span>
            </div>
          </div>
          <div class="doc-cell-meta">${Number(d.page_count) || 0} trang · ${Number(d.chunk_count) || 0} đoạn</div>
          <div class="doc-cell-meta">${esc(formatBytes(d.file_size))}</div>
          <div class="doc-cell-meta">${esc(formatDate(d.created_at))}</div>
          <div class="doc-row-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-doc-ask="${d.id}" title="Hỏi đáp trên tài liệu này">
              ${ICONS.chat}
              <span>Hỏi</span>
            </button>
            <button type="button" class="icon-btn" data-doc-del="${d.id}" data-doc-name="${esc(d.original_name)}" title="Xoá tài liệu" aria-label="Xoá tài liệu ${esc(d.original_name)}">
              ${ICONS.trash}
            </button>
          </div>
        </li>`;
    }).join("");

    $$("[data-doc-ask]", dom.docList).forEach((btn) => {
      btn.addEventListener("click", () => askSingleDocument(Number(btn.dataset.docAsk)));
    });

    $$("[data-doc-del]", dom.docList).forEach((btn) => {
      btn.addEventListener("click", () => {
        deleteDocument(Number(btn.dataset.docDel), btn.dataset.docName || "");
      });
    });
  }

  dom.docSearchInput.addEventListener("input", () => {
    state.docSearch = dom.docSearchInput.value;
    renderDocuments();
  });

  $$("[data-doc-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.docFilter = btn.dataset.docFilter;
      $$("[data-doc-filter]").forEach((el) => {
        const active = el.dataset.docFilter === state.docFilter;
        el.classList.toggle("is-active", active);
        el.setAttribute("aria-pressed", String(active));
      });
      renderDocuments();
    });
  });

  function uploadFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length || state.uploadBusy) return;

    const validFiles = [];
    const clientErrors = [];
    const maxBytes = MAX_UPLOAD_MB * 1024 * 1024;

    for (const file of files) {
      const ext = file.name.split(".").pop().toLowerCase();
      if (ext !== "pdf" && ext !== "docx") {
        clientErrors.push({ ok: false, name: file.name, error: "Chỉ hỗ trợ định dạng PDF hoặc DOCX." });
      } else if (file.size > maxBytes) {
        clientErrors.push({ ok: false, name: file.name, error: `Vượt quá giới hạn ${MAX_UPLOAD_MB} MB.` });
      } else {
        validFiles.push(file);
      }
    }

    if (!validFiles.length) {
      renderUploadResults(clientErrors);
      dom.fileInput.value = "";
      return;
    }

    state.uploadBusy = true;
    const fd = new FormData();
    validFiles.forEach((f) => fd.append("files", f));

    dom.uploadStatus.innerHTML = `
      <div class="upload-progress-box">
        <div class="upload-progress-head">
          <span id="uploadPhaseLabel">Đang tải lên ${validFiles.length} tệp…</span>
          <span id="uploadPercentLabel" class="mono-text">0%</span>
        </div>
        <div class="progress-track"><div id="uploadProgressFill" class="progress-fill" style="width: 0%"></div></div>
      </div>`;

    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/documents/upload", true);
    xhr.withCredentials = true;

    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable) return;
      const pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
      const fill = $("#uploadProgressFill");
      const pctLabel = $("#uploadPercentLabel");
      const phaseLabel = $("#uploadPhaseLabel");
      if (fill) fill.style.width = `${pct}%`;
      if (pctLabel) pctLabel.textContent = `${pct}%`;
      if (pct >= 100 && phaseLabel) {
        phaseLabel.textContent = "Đang trích xuất văn bản, chia đoạn và lập chỉ mục vector…";
      }
    };

    xhr.onload = () => {
      state.uploadBusy = false;
      dom.fileInput.value = "";

      if (xhr.status === 401) {
        handleUnauthorized();
        return;
      }

      let payload = {};
      try {
        payload = JSON.parse(xhr.responseText || "{}");
      } catch {
        payload = {};
      }

      if (xhr.status < 200 || xhr.status >= 300) {
        const errMsg = payload.error || "Tải tài liệu thất bại.";
        renderUploadResults([...clientErrors, { ok: false, name: "Tải lên", error: errMsg }]);
        showToast(errMsg, "error");
        return;
      }

      const combined = [...clientErrors, ...(Array.isArray(payload.results) ? payload.results : [])];
      renderUploadResults(combined);

      if (Array.isArray(payload.documents)) {
        state.documents = payload.documents;
        renderDocuments();
        renderScopeControls();
      } else {
        loadDocuments();
      }
      loadDashboard();

      const okCount = combined.filter((r) => r.ok).length;
      if (okCount > 0) {
        showToast(`Đã nạp thành công ${okCount} tài liệu vào kho tri thức.`, "success");
      }
      if (!state.activeConversationId && state.messages.length === 0 && state.currentView === "chat") {
        renderWelcomeMessages();
      }
    };

    xhr.onerror = () => {
      state.uploadBusy = false;
      dom.fileInput.value = "";
      const errMsg = "Không thể kết nối máy chủ khi tải tệp.";
      renderUploadResults([...clientErrors, { ok: false, name: "Kết nối", error: errMsg }]);
      showToast(errMsg, "error");
    };

    xhr.send(fd);
  }

  function renderUploadResults(results) {
    if (!results.length) {
      dom.uploadStatus.innerHTML = "";
      return;
    }

    dom.uploadStatus.innerHTML = results.map((item) => {
      if (item.ok) {
        const doc = item.document || {};
        const chunks = doc.chunk_count ?? item.chunks ?? 0;
        const pages = doc.page_count ?? 0;
        return `
          <div class="upload-result is-ok">
            <div class="upload-result-main">
              ${ICONS.check}
              <span><strong>${esc(item.name)}</strong> — ${pages} trang, ${chunks} đoạn đã lập chỉ mục</span>
            </div>
          </div>`;
      }
      return `
        <div class="upload-result is-err">
          <div class="upload-result-main">
            ${ICONS.alert}
            <span><strong>${esc(item.name)}</strong>: ${esc(item.error || "Không xử lý được tệp.")}</span>
          </div>
        </div>`;
    }).join("");
  }

  dom.fileInput.addEventListener("change", () => uploadFiles(dom.fileInput.files));
  dom.dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      dom.fileInput.click();
    }
  });
  ["dragenter", "dragover"].forEach((evt) => {
    dom.dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dom.dropzone.classList.add("is-drag");
    });
  });
  ["dragleave", "drop"].forEach((evt) => {
    dom.dropzone.addEventListener(evt, (e) => {
      e.preventDefault();
      dom.dropzone.classList.remove("is-drag");
    });
  });
  dom.dropzone.addEventListener("drop", (e) => {
    uploadFiles(e.dataTransfer?.files);
  });

  async function deleteDocument(docId, docName) {
    const confirmed = await openConfirm({
      title: "Xoá tài liệu khỏi kho tri thức?",
      description: `Tài liệu "${docName}" cùng toàn bộ các đoạn vector đã lập chỉ mục sẽ bị xoá vĩnh viễn.`,
      confirmLabel: "Xoá tài liệu",
    });
    if (!confirmed) return;

    try {
      const res = await apiFetch(`/api/documents/${docId}`, { method: "DELETE" });
      if (!res.ok) {
        showToast(res.data.error || "Không thể xoá tài liệu.", "error");
        return;
      }
      state.selectedDocIds.delete(docId);
      state.documents = Array.isArray(res.data.documents) ? res.data.documents : state.documents.filter((d) => d.id !== docId);
      renderDocuments();
      renderScopeControls();
      loadDashboard();
      showToast(`Đã xoá "${docName}".`, "success");
    } catch {
      showToast("Lỗi kết nối khi xoá tài liệu.", "error");
    }
  }

  dom.resetBtn.addEventListener("click", async () => {
    if (!state.documents.length) return;
    const confirmed = await openConfirm({
      title: "Xoá toàn bộ tài liệu?",
      description: `Thao tác này sẽ xoá tất cả ${state.documents.length} tài liệu và làm trống chỉ mục tìm kiếm của tài khoản bạn.`,
      confirmLabel: "Xoá tất cả",
    });
    if (!confirmed) return;

    try {
      const res = await apiFetch("/api/documents/reset", { method: "POST" });
      if (!res.ok) {
        showToast(res.data.error || "Không thể xoá toàn bộ tài liệu.", "error");
        return;
      }
      state.documents = [];
      state.selectedDocIds.clear();
      dom.uploadStatus.innerHTML = "";
      renderDocuments();
      renderScopeControls();
      loadDashboard();
      showToast("Đã xoá toàn bộ tài liệu của bạn.", "success");
    } catch {
      showToast("Lỗi kết nối khi xoá tài liệu.", "error");
    }
  });

  /* ---------- Document Scope Filter in Chat ---------- */
  function updateChatDocCount() {
    const total = state.documents.length;
    const totalChunks = state.documents.reduce((sum, d) => sum + (Number(d.chunk_count) || 0), 0);
    const scoped = state.selectedDocIds.size;

    if (!total) {
      dom.docCount.textContent = "Chưa có tài liệu nào được nạp";
    } else if (scoped > 0) {
      dom.docCount.textContent = `Đang tra cứu trong ${scoped}/${total} tài liệu được chọn`;
    } else {
      dom.docCount.textContent = `Toàn bộ ${total} tài liệu · ${totalChunks.toLocaleString("vi-VN")} đoạn đã lập chỉ mục`;
    }
  }

  function renderScopeControls() {
    updateChatDocCount();
    const scopedCount = state.selectedDocIds.size;
    dom.scopeBtnLabel.textContent = scopedCount > 0 ? `Phạm vi (${scopedCount})` : "Phạm vi tài liệu";

    if (!state.documents.length) {
      dom.scopeList.innerHTML = `<div class="conv-empty">Chưa có tài liệu để lọc.</div>`;
    } else {
      dom.scopeList.innerHTML = state.documents.map((doc) => {
        const checked = state.selectedDocIds.has(doc.id) ? "checked" : "";
        return `
          <label class="scope-option">
            <input type="checkbox" value="${doc.id}" ${checked}>
            <span class="type-badge ${doc.file_type === "pdf" ? "is-pdf" : "is-docx"}">${esc(doc.file_type)}</span>
            <span class="scope-option-name" title="${esc(doc.original_name)}">${esc(doc.original_name)}</span>
          </label>`;
      }).join("");

      $$('input[type="checkbox"]', dom.scopeList).forEach((checkbox) => {
        checkbox.addEventListener("change", () => {
          const id = Number(checkbox.value);
          if (checkbox.checked) {
            state.selectedDocIds.add(id);
          } else {
            state.selectedDocIds.delete(id);
          }
          renderScopeControls();
        });
      });
    }

    // Active scope chips above composer
    if (!scopedCount) {
      dom.activeScopeBar.hidden = true;
      dom.activeScopeBar.innerHTML = "";
    } else {
      const selectedDocs = state.documents.filter((d) => state.selectedDocIds.has(d.id));
      dom.activeScopeBar.hidden = false;
      dom.activeScopeBar.innerHTML = `<span>Phạm vi:</span>` + selectedDocs.map((d) => `
        <span class="scope-chip">
          <span>${esc(d.original_name)}</span>
          <button type="button" data-remove-scope="${d.id}" aria-label="Bỏ lọc ${esc(d.original_name)}">${ICONS.close}</button>
        </span>`).join("");

      $$("[data-remove-scope]", dom.activeScopeBar).forEach((btn) => {
        btn.addEventListener("click", () => {
          state.selectedDocIds.delete(Number(btn.dataset.removeScope));
          renderScopeControls();
        });
      });
    }
  }

  function toggleScopePopover(forceOpen) {
    const open = forceOpen !== undefined ? forceOpen : dom.scopePopover.hidden;
    dom.scopePopover.hidden = !open;
    dom.scopeToggleBtn.setAttribute("aria-expanded", String(open));
  }

  dom.scopeToggleBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleScopePopover();
  });

  dom.scopeClearBtn.addEventListener("click", () => {
    state.selectedDocIds.clear();
    renderScopeControls();
  });

  document.addEventListener("click", (e) => {
    if (!dom.scopePopover.hidden && !dom.scopePopover.contains(e.target) && !dom.scopeToggleBtn.contains(e.target)) {
      toggleScopePopover(false);
    }
  });

  function askSingleDocument(docId) {
    state.selectedDocIds.clear();
    state.selectedDocIds.add(docId);
    renderScopeControls();
    switchView("chat");
    dom.input.focus();
  }

  /* ---------- Conversation History ---------- */
  async function loadConversations() {
    if (!state.user) return;
    try {
      const res = await apiFetch("/api/conversations");
      if (!res.ok) return;
      state.conversations = Array.isArray(res.data.conversations) ? res.data.conversations : [];
      renderConversationList();
    } catch {
      // Giữ nguyên danh sách hiện tại
    }
  }

  function renderConversationList() {
    dom.convCountBadge.textContent = String(state.conversations.length);

    if (!state.conversations.length) {
      dom.convList.innerHTML = `<li class="conv-empty">Chưa có lịch sử hội thoại</li>`;
      return;
    }

    dom.convList.innerHTML = state.conversations.map((conv) => {
      const isActive = conv.id === state.activeConversationId;
      if (state.renamingConvId === conv.id) {
        return `
          <li class="conv-item is-active">
            <form class="conv-rename-form" data-rename-form="${conv.id}">
              <input type="text" class="conv-rename-input" value="${esc(conv.title)}" maxlength="120" aria-label="Tên cuộc trò chuyện mới" required>
              <button type="submit" class="conv-action-btn" title="Lưu tên" aria-label="Lưu tên">${ICONS.check}</button>
              <button type="button" class="conv-action-btn" data-rename-cancel title="Huỷ" aria-label="Huỷ đổi tên">${ICONS.close}</button>
            </form>
          </li>`;
      }

      return `
        <li class="conv-item ${isActive ? "is-active" : ""}">
          <button type="button" class="conv-select" data-conv-id="${conv.id}" title="${esc(conv.title)}">
            <span class="conv-title">${esc(conv.title)}</span>
            <span class="conv-meta">${Number(conv.message_count) || 0} tin · ${esc(formatRelativeTime(conv.updated_at))}</span>
          </button>
          <div class="conv-actions">
            <button type="button" class="conv-action-btn" data-conv-rename="${conv.id}" title="Đổi tên" aria-label="Đổi tên hội thoại ${esc(conv.title)}">${ICONS.edit}</button>
            <button type="button" class="conv-action-btn is-danger" data-conv-delete="${conv.id}" data-conv-title="${esc(conv.title)}" title="Xoá" aria-label="Xoá hội thoại ${esc(conv.title)}">${ICONS.trash}</button>
          </div>
        </li>`;
    }).join("");

    // Bind active rename form if open
    const renameForm = $("[data-rename-form]", dom.convList);
    if (renameForm) {
      const input = $(".conv-rename-input", renameForm);
      input.focus();
      input.select();
      input.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
          state.renamingConvId = null;
          renderConversationList();
        }
      });
      renameForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        await submitConversationRename(Number(renameForm.dataset.renameForm), input.value);
      });
      $("[data-rename-cancel]", renameForm)?.addEventListener("click", () => {
        state.renamingConvId = null;
        renderConversationList();
      });
    }

    $$("[data-conv-id]", dom.convList).forEach((btn) => {
      btn.addEventListener("click", () => openConversation(Number(btn.dataset.convId)));
    });

    $$("[data-conv-rename]", dom.convList).forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        state.renamingConvId = Number(btn.dataset.convRename);
        renderConversationList();
      });
    });

    $$("[data-conv-delete]", dom.convList).forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        deleteConversation(Number(btn.dataset.convDelete), btn.dataset.convTitle || "");
      });
    });
  }

  async function submitConversationRename(convId, rawTitle) {
    const title = (rawTitle || "").trim();
    if (!title) {
      showToast("Tiêu đề hội thoại không được để trống.", "error");
      return;
    }

    try {
      const res = await apiFetch(`/api/conversations/${convId}`, {
        method: "PATCH",
        body: JSON.stringify({ title }),
      });
      if (!res.ok) {
        showToast(res.data.error || "Không thể đổi tên hội thoại.", "error");
        return;
      }
      const updated = res.data.conversation;
      state.renamingConvId = null;
      state.conversations = state.conversations.map((c) => (c.id === convId ? { ...c, title: updated.title } : c));
      if (state.activeConversationId === convId) {
        state.activeConversationTitle = updated.title;
        dom.chatTitle.textContent = updated.title;
      }
      renderConversationList();
      loadDashboard();
      showToast("Đã cập nhật tên hội thoại.", "success");
    } catch {
      showToast("Lỗi kết nối khi đổi tên hội thoại.", "error");
    }
  }

  async function deleteConversation(convId, title) {
    const confirmed = await openConfirm({
      title: "Xoá cuộc trò chuyện này?",
      description: `Toàn bộ tin nhắn trong "${title}" sẽ bị xoá vĩnh viễn và không thể khôi phục.`,
      confirmLabel: "Xoá hội thoại",
    });
    if (!confirmed) return;

    try {
      const res = await apiFetch(`/api/conversations/${convId}`, { method: "DELETE" });
      if (!res.ok) {
        showToast(res.data.error || "Không thể xoá hội thoại.", "error");
        return;
      }
      state.conversations = state.conversations.filter((c) => c.id !== convId);
      if (state.activeConversationId === convId) {
        state.activeConversationId = null;
        state.activeConversationTitle = "Cuộc trò chuyện mới";
        state.messages = [];
        updateChatHeader();
        renderWelcomeMessages();
      }
      renderConversationList();
      loadDashboard();
      showToast("Đã xoá cuộc trò chuyện.", "success");
    } catch {
      showToast("Lỗi kết nối khi xoá hội thoại.", "error");
    }
  }

  async function openConversation(convId) {
    switchView("chat");
    try {
      const res = await apiFetch(`/api/conversations/${convId}`);
      if (!res.ok) {
        showToast(res.data.error || "Không tải được nội dung hội thoại.", "error");
        return;
      }
      const conv = res.data.conversation;
      state.activeConversationId = conv.id;
      state.activeConversationTitle = conv.title;
      state.messages = Array.isArray(res.data.messages) ? res.data.messages : [];
      updateChatHeader();
      renderConversationList();
      renderMessagesList();
    } catch {
      showToast("Lỗi kết nối khi mở hội thoại.", "error");
    }
  }

  function startNewChat() {
    state.activeConversationId = null;
    state.activeConversationTitle = "Cuộc trò chuyện mới";
    state.messages = [];
    updateChatHeader();
    renderConversationList();
    switchView("chat");
    renderWelcomeMessages();
    dom.input.focus();
  }

  function updateChatHeader() {
    dom.chatTitle.textContent = state.activeConversationTitle;
    dom.renameActiveConvBtn.hidden = !state.activeConversationId;
    updateChatDocCount();
  }

  dom.newChatBtn.addEventListener("click", startNewChat);
  dom.mobileNewChatBtn.addEventListener("click", startNewChat);
  dom.clearChat.addEventListener("click", startNewChat);

  dom.renameActiveConvBtn.addEventListener("click", () => {
    if (!state.activeConversationId) return;
    state.renamingConvId = state.activeConversationId;
    renderConversationList();
    if (window.innerWidth <= 860) {
      openMobileSidebar();
    }
  });

  /* ---------- Chat Rendering & Messaging ---------- */
  const STARTER_PROMPTS = [
    "Tóm tắt những nội dung cốt lõi nhất trong tài liệu đã tải lên",
    "Liệt kê các khái niệm và định nghĩa quan trọng cần ghi nhớ kèm nguồn trích dẫn",
    "Phân tích các bước hoặc quy trình chính được trình bày trong tài liệu",
  ];

  function renderWelcomeMessages() {
    const noDocsNotice = state.documents.length === 0
      ? `<div class="welcome-notice">
           ${ICONS.info}
           <span>Bạn chưa nạp tài liệu nào.</span>
           <button type="button" class="text-btn" id="welcomeUploadLink">Tải lên ngay</button>
         </div>`
      : "";

    const starters = STARTER_PROMPTS.map((prompt) => `
      <button type="button" class="starter-btn" data-starter="${esc(prompt)}">
        <span>${esc(prompt)}</span>
        ${ICONS.arrowRight}
      </button>`).join("");

    dom.messages.innerHTML = `
      <div class="welcome" id="welcome">
        <div class="welcome-mark">${ICONS.book}</div>
        <h3>Hỏi đáp dựa trên tài liệu học tập</h3>
        <p>Đặt câu hỏi bằng tiếng Việt hoặc tiếng Anh. Trợ lý chỉ tổng hợp từ các đoạn văn được truy xuất trong tài liệu của bạn và đính kèm trích dẫn trang nguồn.</p>
        ${noDocsNotice}
        <div class="starter-list">${starters}</div>
      </div>`;

    $("#welcomeUploadLink")?.addEventListener("click", () => switchView("documents"));
    $$("[data-starter]", dom.messages).forEach((btn) => {
      btn.addEventListener("click", () => {
        dom.input.value = btn.dataset.starter || "";
        autoGrowComposer();
        updateCharCounter();
        sendQuestion();
      });
    });
  }

  function renderMessagesList() {
    if (!state.messages.length) {
      renderWelcomeMessages();
      return;
    }
    dom.messages.innerHTML = "";
    for (const msg of state.messages) {
      appendMessageElement({
        role: msg.role,
        content: msg.content,
        sources: msg.sources || [],
        abstained: Boolean(msg.abstained),
        timing: msg.timing || {},
        cached: Boolean(msg.cached),
      });
    }
    scrollMessagesToBottom();
  }

  function buildSourcesHtml(sources) {
    if (!Array.isArray(sources) || !sources.length) return "";
    const rows = sources.map((src) => {
      const scorePct = ((Number(src.score) || 0) * 100).toFixed(1);
      const isHigh = Number(src.score) >= 0.85;
      const sectionLabel = src.section && !/^Trang\s+\d+$/i.test(src.section) ? ` · ${esc(src.section)}` : "";
      const pageLabel = src.page ? ` · Trang ${esc(src.page)}` : "";
      return `
        <div class="src-row">
          <div class="src-head">
            <span class="src-title">
              <span class="cite-pill">Nguồn ${esc(src.index)}</span>
              <span>${esc(src.source)}${sectionLabel}${pageLabel}</span>
            </span>
            <span class="src-score ${isHigh ? "is-high" : ""}">${scorePct}% tương đồng</span>
          </div>
          <div class="src-text">${esc(src.text)}</div>
        </div>`;
    }).join("");

    return `
      <details class="sources">
        <summary>
          ${ICONS.bookmark}
          <span>Xem ${sources.length} nguồn trích dẫn</span>
          ${ICONS.chevronDown}
        </summary>
        <div class="sources-list">${rows}</div>
      </details>`;
  }

  function buildMetaHtml(timing, cached, rawContent) {
    let timingText = "";
    if (cached) {
      timingText = `<span class="timing-info">${ICONS.zap}<span>Trả lời từ bộ nhớ đệm</span></span>`;
    } else if (timing && timing.retrieval_ms !== undefined) {
      const genPart = timing.generation_ms ? ` · sinh ${(timing.generation_ms / 1000).toFixed(1)} s` : "";
      timingText = `<span class="timing-info">${ICONS.clock}<span>Truy xuất ${timing.retrieval_ms} ms${genPart}</span></span>`;
    } else {
      timingText = `<span></span>`;
    }

    return `
      <div class="msg-meta">
        ${timingText}
        <button type="button" class="copy-btn" data-copy-text="${esc(rawContent || "")}" aria-label="Sao chép câu trả lời">
          ${ICONS.copy}
          <span>Sao chép</span>
        </button>
      </div>`;
  }

  function appendMessageElement({ role, content, sources = [], abstained = false, timing = {}, cached = false, isError = false }) {
    $("#welcome", dom.messages)?.remove();

    const isUser = role === "user";
    const row = document.createElement("div");
    row.className = `msg ${isUser ? "is-user" : "is-assistant"} ${isError ? "is-error" : ""}`;

    const avatarHtml = isUser
      ? `<div class="msg-avatar" aria-hidden="true">${esc(getUserInitials(state.user))}</div>`
      : `<div class="msg-avatar" aria-hidden="true">${ICONS.spark}</div>`;

    let innerHtml = "";
    if (isUser) {
      innerHtml = `<div class="bubble-content"><p>${esc(content).replace(/\n/g, "<br>")}</p></div>`;
    } else if (isError) {
      innerHtml = `<div class="bubble-content"><p>${esc(content)}</p></div>`;
    } else {
      const abstainBanner = abstained
        ? `<div class="abstain-notice">${ICONS.info}<span>Tài liệu hiện tại không đủ thông tin để khẳng định câu trả lời.</span></div>`
        : "";
      innerHtml = `
        ${abstainBanner}
        <div class="bubble-content">${renderMarkdown(content)}</div>
        ${buildSourcesHtml(sources)}
        ${buildMetaHtml(timing, cached, content)}`;
    }

    row.innerHTML = `${avatarHtml}<div class="msg-body"><div class="bubble">${innerHtml}</div></div>`;

    const copyBtn = $(".copy-btn", row);
    if (copyBtn) {
      copyBtn.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(content || "");
          const label = $("span", copyBtn);
          if (label) {
            label.textContent = "Đã chép";
            window.setTimeout(() => {
              label.textContent = "Sao chép";
            }, 1800);
          }
        } catch {
          showToast("Không thể sao chép vào khay nhớ tạm.", "error");
        }
      });
    }

    dom.messages.appendChild(row);
    scrollMessagesToBottom();
    return row;
  }

  function appendLoadingBubble() {
    $("#welcome", dom.messages)?.remove();
    const row = document.createElement("div");
    row.className = "msg is-assistant";
    row.innerHTML = `
      <div class="msg-avatar" aria-hidden="true">${ICONS.spark}</div>
      <div class="msg-body">
        <div class="bubble">
          <div class="typing-wrap" role="status" aria-live="polite">
            <span class="inline-spinner" aria-hidden="true"></span>
            <span>Đang truy xuất tài liệu và tạo câu trả lời…</span>
          </div>
        </div>
      </div>`;
    dom.messages.appendChild(row);
    scrollMessagesToBottom();
    return row;
  }

  function scrollMessagesToBottom() {
    dom.messages.scrollTop = dom.messages.scrollHeight;
  }

  async function sendQuestion() {
    const question = dom.input.value.trim();
    if (!question || state.chatBusy) return;
    if (question.length > MAX_QUESTION_LEN) {
      showToast(`Câu hỏi tối đa ${MAX_QUESTION_LEN} ký tự.`, "error");
      return;
    }

    state.chatBusy = true;
    dom.sendBtn.disabled = true;
    dom.input.value = "";
    autoGrowComposer();
    updateCharCounter();

    appendMessageElement({ role: "user", content: question });
    const loadingEl = appendLoadingBubble();

    const payload = {
      question,
      conversation_id: state.activeConversationId,
    };
    if (state.selectedDocIds.size > 0) {
      payload.document_ids = Array.from(state.selectedDocIds);
    }

    try {
      const res = await apiFetch("/api/chat", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      loadingEl.remove();

      if (!res.ok) {
        const errMsg = res.data.error || "Không thể xử lý câu hỏi lúc này. Vui lòng thử lại.";
        appendMessageElement({ role: "assistant", content: errMsg, isError: true });
        showToast(errMsg, "error");
      } else {
        const data = res.data;
        state.activeConversationId = data.conversation_id;
        state.activeConversationTitle = data.conversation_title || state.activeConversationTitle;
        updateChatHeader();

        const assistantMsg = {
          role: "assistant",
          content: data.answer,
          sources: data.sources || [],
          abstained: Boolean(data.abstained),
          timing: data.timing || {},
          cached: Boolean(data.cached),
        };
        state.messages.push({ role: "user", content: question }, assistantMsg);
        appendMessageElement(assistantMsg);

        loadConversations();
        loadDashboard();
      }
    } catch {
      loadingEl.remove();
      const netErr = "Không kết nối được tới máy chủ. Vui lòng kiểm tra mạng và thử lại.";
      appendMessageElement({ role: "assistant", content: netErr, isError: true });
      showToast(netErr, "error");
    } finally {
      state.chatBusy = false;
      updateSendButtonState();
      dom.input.focus();
    }
  }

  function autoGrowComposer() {
    dom.input.style.height = "auto";
    dom.input.style.height = `${Math.min(dom.input.scrollHeight, 160)}px`;
  }

  function updateCharCounter() {
    const len = dom.input.value.length;
    dom.charCounter.textContent = `${len} / ${MAX_QUESTION_LEN}`;
    dom.charCounter.classList.toggle("is-warn", len >= 1800 && len < MAX_QUESTION_LEN);
    dom.charCounter.classList.toggle("is-limit", len >= MAX_QUESTION_LEN);
    updateSendButtonState();
  }

  function updateSendButtonState() {
    dom.sendBtn.disabled = state.chatBusy || dom.input.value.trim().length === 0;
  }

  dom.input.addEventListener("input", () => {
    autoGrowComposer();
    updateCharCounter();
  });

  dom.input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuestion();
    }
  });

  dom.sendBtn.addEventListener("click", sendQuestion);

  /* ---------- Global Keyboard Shortcuts ---------- */
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!dom.scopePopover.hidden) {
        toggleScopePopover(false);
        dom.scopeToggleBtn.focus();
      }
      if (dom.sidebar.classList.contains("is-open")) {
        closeMobileSidebar();
        dom.sidebarToggleBtn.focus();
      }
    }
  });

  /* ---------- Application Boot ---------- */
  async function boot() {
    updateCharCounter();
    await checkHealth();

    try {
      const res = await apiFetch("/api/auth/me", { ignoreUnauthorized: true });
      if (res.ok && res.data && res.data.authenticated && res.data.user) {
        await onAuthenticated(res.data.user);
        return;
      }
    } catch {
      // Fall through to Auth screen
    }

    showAuthView("login");
  }

  boot();
})();
