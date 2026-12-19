(() => {
  "use strict";

  const sidebar = document.getElementById("sidebar");
  const sidebarOpenBtn = document.getElementById("sidebar-open-btn");
  const sidebarCloseBtn = document.getElementById("sidebar-close-btn");
  const newChatBtn = document.getElementById("new-chat-btn");
  const themeToggleBtn = document.getElementById("theme-toggle-btn");
  const welcomeState = document.getElementById("welcome-state");
  const messagesList = document.getElementById("messages-list");
  const chatViewport = document.getElementById("chat-viewport");
  const composerForm = document.getElementById("composer-form");
  const promptInput = document.getElementById("prompt-input");
  const sendBtn = document.getElementById("send-btn");

  const statusDot = document.getElementById("status-dot");
  const infoDisplayName = document.getElementById("info-display-name");
  const infoModel = document.getElementById("info-model");
  const infoArticles = document.getElementById("info-articles");
  const infoStoreName = document.getElementById("info-store-name");
  const topbarModelPill = document.getElementById("topbar-model-pill");

  let isSending = false;

  const SPARKLE_SVG = `
    <svg width="18" height="18" viewBox="0 0 28 28" fill="none" aria-hidden="true">
      <path
        d="M14 2C14.8 9.2 18.8 13.2 26 14C18.8 14.8 14.8 18.8 14 26C13.2 18.8 9.2 14.8 2 14C9.2 13.2 13.2 9.2 14 2Z"
        fill="url(#geminiGrad)"
      />
    </svg>
  `;

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function sanitizeUrl(rawUrl) {
    try {
      const parsed = new URL(rawUrl);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return parsed.href;
      }
    } catch (_) {
      return null;
    }
    return null;
  }

  function formatInlineMarkdown(rawText) {
    let text = escapeHtml(rawText);

    // Inline code
    text = text.replace(/`([^`]+)`/g, "<code>$1</code>");

    // Markdown links [label](url)
    text = text.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, label, url) => {
      const safe = sanitizeUrl(url);
      if (!safe) return label;
      return `<a href="${safe}" target="_blank" rel="noopener noreferrer">${label}</a>`;
    });

    // Bare URLs not already inside an href or tag
    text = text.replace(/(^|[\s(>])(https?:\/\/[^\s<)\]]+)/g, (match, prefix, url) => {
      const trimmedUrl = url.replace(/[.,;]+$/, "");
      const trailing = url.slice(trimmedUrl.length);
      const safe = sanitizeUrl(trimmedUrl);
      if (!safe) return match;
      return `${prefix}<a href="${safe}" target="_blank" rel="noopener noreferrer">${trimmedUrl}</a>${trailing}`;
    });

    // Bold & italic
    text = text.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    text = text.replace(/\*([^*]+)\*/g, "<em>$1</em>");

    return text;
  }

  function renderMarkdown(markdown) {
    const lines = String(markdown || "").replace(/\r\n/g, "\n").split("\n");
    const html = [];
    let inList = false;
    let inCode = false;
    let codeLines = [];

    const closeList = () => {
      if (inList) {
        html.push("</ul>");
        inList = false;
      }
    };

    for (const line of lines) {
      const trimmed = line.trim();

      if (trimmed.startsWith("```")) {
        closeList();
        if (inCode) {
          html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
          codeLines = [];
          inCode = false;
        } else {
          inCode = true;
        }
        continue;
      }

      if (inCode) {
        codeLines.push(line);
        continue;
      }

      if (!trimmed) {
        closeList();
        continue;
      }

      const headingMatch = trimmed.match(/^(#{1,3})\s+(.+)$/);
      if (headingMatch) {
        closeList();
        const level = headingMatch[1].length;
        html.push(`<h${level}>${formatInlineMarkdown(headingMatch[2])}</h${level}>`);
        continue;
      }

      const bulletMatch = trimmed.match(/^[-*•]\s+(.+)$/);
      if (bulletMatch) {
        if (!inList) {
          html.push("<ul>");
          inList = true;
        }
        html.push(`<li>${formatInlineMarkdown(bulletMatch[1])}</li>`);
        continue;
      }

      closeList();
      html.push(`<p>${formatInlineMarkdown(trimmed)}</p>`);
    }

    if (inCode && codeLines.length) {
      html.push(`<pre><code>${escapeHtml(codeLines.join("\n"))}</code></pre>`);
    }
    closeList();
    return html.join("\n");
  }

  function extractCitations(text) {
    const urls = [];
    const seen = new Set();
    const regex = /https?:\/\/[^\s)\]]+/g;
    let match;

    while ((match = regex.exec(String(text || ""))) !== null) {
      const cleanUrl = match[0].replace(/[.,;]+$/, "");
      const safe = sanitizeUrl(cleanUrl);
      if (safe && !seen.has(safe)) {
        seen.add(safe);
        urls.push(safe);
        if (urls.length >= 3) break;
      }
    }
    return urls;
  }

  function shortenArticleLabel(url) {
    try {
      const parsed = new URL(url);
      const parts = parsed.pathname.split("/").filter(Boolean);
      const last = parts[parts.length - 1] || parsed.hostname;
      return last.replace(/^\d+-/, "").replace(/-/g, " ");
    } catch (_) {
      return url;
    }
  }

  function scrollToBottom() {
    chatViewport.scrollTop = chatViewport.scrollHeight;
  }

  function autoResizeInput() {
    promptInput.style.height = "auto";
    promptInput.style.height = `${Math.min(promptInput.scrollHeight, 160)}px`;
  }

  function appendUserMessage(text) {
    welcomeState.style.display = "none";
    const row = document.createElement("div");
    row.className = "message-row user";
    const bubble = document.createElement("div");
    bubble.className = "user-bubble";
    bubble.textContent = text;
    row.appendChild(bubble);
    messagesList.appendChild(row);
    scrollToBottom();
  }

  function appendThinkingRow() {
    const row = document.createElement("div");
    row.className = "message-row assistant";
    row.innerHTML = `
      <div class="assistant-avatar">${SPARKLE_SVG}</div>
      <div class="assistant-content">
        <div class="thinking-row">
          <div class="thinking-dots"><span></span><span></span><span></span></div>
          <span>Searching knowledge base...</span>
        </div>
      </div>
    `;
    messagesList.appendChild(row);
    scrollToBottom();
    return row;
  }

  function fillAssistantRow(row, data) {
    const content = row.querySelector(".assistant-content");
    const citations = extractCitations(data.answer);

    const citationsHtml = citations.length
      ? `<div class="citations-bar">${citations
          .map(
            (url) => `
          <a class="citation-chip" href="${url}" target="_blank" rel="noopener noreferrer" title="${url}">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
              <path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>
              <path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>
            </svg>
            <span>${escapeHtml(shortenArticleLabel(url))}</span>
          </a>`
          )
          .join("")}</div>`
      : "";

    content.innerHTML = `
      <div class="assistant-body">${renderMarkdown(data.answer)}</div>
      ${citationsHtml}
      <div class="message-meta">
        <span>${escapeHtml(data.model || "gemini-2.5-flash")} · ${data.elapsed_seconds}s</span>
        <button type="button" class="copy-btn">
          <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
            <rect x="9" y="9" width="13" height="13" rx="2" ry="2"/>
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>
          </svg>
          <span>Copy</span>
        </button>
      </div>
    `;

    const copyBtn = content.querySelector(".copy-btn");
    copyBtn.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(data.answer);
        copyBtn.querySelector("span").textContent = "Copied";
        setTimeout(() => {
          copyBtn.querySelector("span").textContent = "Copy";
        }, 1600);
      } catch (_) {
        copyBtn.querySelector("span").textContent = "Failed";
      }
    });
    scrollToBottom();
  }

  function fillErrorRow(row, errorMessage) {
    const content = row.querySelector(".assistant-content");
    content.innerHTML = `<div class="error-banner">${escapeHtml(errorMessage)}</div>`;
    scrollToBottom();
  }

  async function sendMessage(rawText) {
    const message = rawText.trim();
    if (!message || isSending) return;

    isSending = true;
    sendBtn.disabled = true;
    promptInput.value = "";
    autoResizeInput();
    sidebar.classList.remove("open");

    appendUserMessage(message);
    const thinkingRow = appendThinkingRow();

    try {
      const response = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message }),
      });
      const payload = await response.json();
      if (!response.ok) {
        fillErrorRow(thinkingRow, payload.error || "Request failed.");
      } else {
        fillAssistantRow(thinkingRow, payload);
      }
    } catch (err) {
      fillErrorRow(thinkingRow, `Network error: ${err.message}`);
    } finally {
      isSending = false;
      sendBtn.disabled = false;
      promptInput.focus();
    }
  }

  async function loadStoreInfo() {
    try {
      const response = await fetch("/api/info");
      if (!response.ok) throw new Error("Failed to load info");
      const info = await response.json();

      statusDot.classList.add("connected");
      infoDisplayName.textContent = info.display_name || "support-kb-store";
      infoModel.textContent = info.model || "gemini-2.5-flash";
      infoArticles.textContent = info.article_count > 0 ? `${info.article_count} indexed` : "Remote store";
      infoStoreName.textContent = info.store_name || "";
      topbarModelPill.textContent = info.model || "gemini-2.5-flash";
    } catch (_) {
      statusDot.classList.add("error");
      infoDisplayName.textContent = "Disconnected";
      infoStoreName.textContent = "Could not load store metadata";
    }
  }

  function resetChat() {
    messagesList.innerHTML = "";
    welcomeState.style.display = "";
    promptInput.value = "";
    autoResizeInput();
    promptInput.focus();
    sidebar.classList.remove("open");
  }

  function toggleTheme() {
    const html = document.documentElement;
    const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
    html.setAttribute("data-theme", next);
    localStorage.setItem("optibot-theme", next);
  }

  // Restore saved theme
  const savedTheme = localStorage.getItem("optibot-theme");
  if (savedTheme === "light" || savedTheme === "dark") {
    document.documentElement.setAttribute("data-theme", savedTheme);
  }

  // Event listeners
  composerForm.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(promptInput.value);
  });

  promptInput.addEventListener("input", autoResizeInput);

  promptInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage(promptInput.value);
    }
  });

  newChatBtn.addEventListener("click", resetChat);
  themeToggleBtn.addEventListener("click", toggleTheme);

  sidebarOpenBtn.addEventListener("click", () => {
    if (window.innerWidth <= 820) {
      sidebar.classList.toggle("open");
    } else {
      sidebar.classList.toggle("collapsed");
    }
  });

  sidebarCloseBtn.addEventListener("click", () => {
    sidebar.classList.remove("open");
  });

  document.querySelectorAll("[data-prompt]").forEach((btn) => {
    btn.addEventListener("click", () => {
      sendMessage(btn.getAttribute("data-prompt") || "");
    });
  });

  loadStoreInfo();
  promptInput.focus();
})();
