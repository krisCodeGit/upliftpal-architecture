const fetchJSON = async (endpoint, options = {}) => {
  const mergedHeaders = { "X-Requested-With": "XMLHttpRequest", ...(options.headers || {}) };
  const res = await fetch(endpoint, {
    credentials: "same-origin",
    ...options,
    headers: mergedHeaders,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  return res.json();
};

const normalizeText = (value) => (value === null || value === undefined ? "" : String(value));

const sanitizeAiText = (value = "") => {
  const raw = normalizeText(value);
  if (!raw) return "";
  return raw.replace(/\b(sonar|perplexity|openai)\b/gi, "").replace(/\s{2,}/g, " ").trim();
};

const escapeHTML = (value = "") =>
  normalizeText(value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

const applyInlineFormatting = (text) => text.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");

const cleanText = (value = "") => applyInlineFormatting(escapeHTML(value));

const formatMealCopy = (raw = "") => {
  const lines = raw.split(/\r?\n/);
  const html = [];
  let listItems = [];
  const flushList = () => {
    if (!listItems.length) return;
    const items = listItems.map((item) => `<li>${cleanText(item)}</li>`).join("");
    html.push(`<ul class="meal-list">${items}</ul>`);
    listItems = [];
  };
  lines.forEach((line) => {
    const trimmed = line.trim();
    if (!trimmed) {
      flushList();
      return;
    }
    if (/^[-•]\s+/.test(trimmed)) {
      listItems.push(trimmed.replace(/^[-•]\s+/, ""));
      return;
    }
    flushList();
    if (/^#{2,}\s+/i.test(trimmed)) {
      const label = trimmed.replace(/^#+\s+/, "");
      html.push(`<p class="meal-label">${cleanText(label)}</p>`);
      return;
    }
    html.push(`<p>${cleanText(trimmed)}</p>`);
  });
  flushList();
  return html.join("");
};

const formatMealTable = (block = "") => {
  const rows = block
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.startsWith("|") && line.endsWith("|"))
    .map((line) =>
      line
        .slice(1, -1)
        .split("|")
        .map((cell) => cleanText(cell.trim()))
    )
    .filter((cells) => cells.some((cell) => cell.replace(/[-\s]/g, "")));
  if (!rows.length) return "";
  const isSeparator = (cells) => cells.every((cell) => /^:?-+:?$/.test(cell.replace(/\s+/g, "")));
  let header = rows[0];
  let bodyRows = rows.slice(1).filter((row) => !isSeparator(row));
  const quantityIndex = header.findIndex((cell) => /quantity/i.test(cell));
  if (quantityIndex !== -1 && header.length > 1) {
    const columnOrder = header.map((_, idx) => idx).filter((idx) => idx !== quantityIndex);
    columnOrder.push(quantityIndex);
    const reorder = (row) => columnOrder.map((idx) => row[idx] ?? "");
    header = reorder(header);
    bodyRows = bodyRows.map(reorder);
  }
  const hasMeaningfulItemRow = bodyRows.some((row) => {
    const firstCell = normalizeText(row[0]).trim().toLowerCase();
    return firstCell && firstCell !== "total";
  });
  if (!hasMeaningfulItemRow) return "";
  const colCount = Math.max(header.length, ...bodyRows.map((row) => row.length));
  const normalize = (row) => {
    const copy = [...row];
    while (copy.length < colCount) {
      copy.push("");
    }
    return copy;
  };
  const thead = `<thead><tr>${normalize(header)
    .map((cell) => `<th>${cell || "&nbsp;"}</th>`)
    .join("")}</tr></thead>`;
  const tbody = bodyRows
    .map((row) => {
      const cells = normalize(row)
        .map((cell) => `<td>${cell || "&nbsp;"}</td>`)
        .join("");
      return `<tr>${cells}</tr>`;
    })
    .join("");
  return `<div class="meal-table-wrapper"><table class="meal-table">${thead}<tbody>${tbody}</tbody></table></div>`;
};

const parseMealScoreLine = (line = "") => {
  const match = line.match(
    /^Pal Nutrition Score:\s*([0-9]+(?:\.[0-9]+)?)\s*\/\s*10(?:\s*[-–—:]\s*(.+))?$/i
  );
  if (!match) return null;
  const score = Number.parseFloat(match[1]);
  if (!Number.isFinite(score)) return null;
  return {
    score,
    scoreLabel: `${match[1]}/10`,
    reason: (match[2] || "").trim(),
  };
};

const renderMealStars = (score) => {
  const filled = Math.max(1, Math.min(5, Math.round((Number(score) || 0) / 2)));
  return Array.from({ length: 5 }, (_, index) => {
    const active = index < filled;
    return `<span class="meal-score-star${active ? " is-on" : ""}" aria-hidden="true">${active ? "★" : "☆"}</span>`;
  }).join("");
};

const renderMealHero = (scoreMeta, encouragement = "") => {
  if (!scoreMeta) return "";
  const reasonHtml = scoreMeta.reason ? `<p class="meal-hero-reason mb-0">${cleanText(scoreMeta.reason)}</p>` : "";
  const encouragementHtml = encouragement
    ? `<p class="meal-hero-encouragement mb-0">${cleanText(encouragement)}</p>`
    : "";
  return `
    <section class="meal-hero">
      <div class="meal-hero-row">
        <div class="meal-hero-brand">
          <span class="refresh-logo meal-pal-icon" aria-hidden="true"></span>
          <span class="meal-hero-label">Pal Nutrition Score</span>
        </div>
        <div class="meal-hero-rating">
          <span class="meal-hero-score">${cleanText(scoreMeta.scoreLabel)}</span>
          <span class="meal-hero-stars">${renderMealStars(scoreMeta.score)}</span>
        </div>
      </div>
      ${(encouragementHtml || reasonHtml) ? `<div class="meal-hero-copy">${encouragementHtml}${reasonHtml}</div>` : ""}
    </section>
  `;
};

const renderMealAction = (text = "") => {
  if (!text) return "";
  const compact = text.replace(/^(note|easy upgrade|next best move)\s*:\s*/i, "").trim();
  if (!compact) return "";
  return `
    <div class="meal-next-move">
      <span class="meal-next-move-label">Easy upgrade</span>
      <p class="mb-0">${cleanText(compact)}</p>
    </div>
  `;
};

const parseStructuredMealScore = (score = "", reason = "") => {
  const raw = normalizeText(score).trim();
  if (!raw) return null;
  const fractionMatch = raw.match(/^([0-9]+(?:\.[0-9]+)?)\s*\/\s*10$/i);
  const numericMatch = raw.match(/^([0-9]+(?:\.[0-9]+)?)$/);
  const numericText = fractionMatch ? fractionMatch[1] : numericMatch ? numericMatch[1] : "";
  const numericScore = Number.parseFloat(numericText);
  if (!Number.isFinite(numericScore)) return null;
  return {
    score: numericScore,
    scoreLabel: fractionMatch ? raw : `${numericText}/10`,
    reason: normalizeText(reason).trim(),
  };
};

const renderStructuredMealTable = (items = []) => {
  const rows = Array.isArray(items)
    ? items
        .filter((item) => item && typeof item === "object")
        .map((item) => ({
          item: normalizeText(item.item || item.name).trim(),
          calories: item.calories,
          protein: item.protein,
          carbs: item.carbs,
          fat: item.fat,
        }))
        .filter((item) => item.item)
    : [];
  if (!rows.length) return "";
  const lines = [
    "| Item | Calories | Protein | Carbs | Fat |",
    "| --- | ---: | ---: | ---: | ---: |",
  ];
  let totalCalories = 0;
  let totalProtein = 0;
  let totalCarbs = 0;
  let totalFat = 0;
  let hasNumeric = false;
  rows.forEach((row) => {
    const calories = Number.parseFloat(row.calories);
    const protein = Number.parseFloat(row.protein);
    const carbs = Number.parseFloat(row.carbs);
    const fat = Number.parseFloat(row.fat);
    if ([calories, protein, carbs, fat].some((value) => Number.isFinite(value))) {
      hasNumeric = true;
    }
    totalCalories += Number.isFinite(calories) ? calories : 0;
    totalProtein += Number.isFinite(protein) ? protein : 0;
    totalCarbs += Number.isFinite(carbs) ? carbs : 0;
    totalFat += Number.isFinite(fat) ? fat : 0;
    lines.push(
      `| ${row.item} | ${normalizeText(row.calories).trim() || "?"} | ${normalizeText(row.protein).trim() || "?"} g | ${normalizeText(row.carbs).trim() || "?"} g | ${normalizeText(row.fat).trim() || "?"} g |`
    );
  });
  if (hasNumeric) {
    lines.push(
      `| Total | ${Number.isInteger(totalCalories) ? totalCalories : totalCalories.toFixed(1).replace(/\.0$/, "")} | ${Number.isInteger(totalProtein) ? totalProtein : totalProtein.toFixed(1).replace(/\.0$/, "")} g | ${Number.isInteger(totalCarbs) ? totalCarbs : totalCarbs.toFixed(1).replace(/\.0$/, "")} g | ${Number.isInteger(totalFat) ? totalFat : totalFat.toFixed(1).replace(/\.0$/, "")} g |`
    );
  }
  return formatMealTable(lines.join("\n"));
};

const formatStructuredMealPayload = (payload = {}) => {
  const mealDetected = normalizeText(payload.meal_detected).trim().toLowerCase();
  if (mealDetected === "no") {
    const note = sanitizeAiText(payload.note || payload.analysis || "").trim();
    const message = note || "Please share a real food photo or a quick text description.";
    return `<p class="microcopy text-warning mb-0">${cleanText(message)}</p>`;
  }
  const scoreMeta = parseStructuredMealScore(payload.score, payload.score_reason);
  const tableHTML = renderStructuredMealTable(payload.items);
  const encouragement = sanitizeAiText(payload.encouragement || "").trim();
  const note = sanitizeAiText(payload.note || "").trim();
  if (!scoreMeta || !tableHTML) {
    return "";
  }
  const hero = renderMealHero(scoreMeta, encouragement);
  const actionHTML = note ? renderMealAction(`Easy upgrade: ${note}`) : "";
  const settingsNudge = renderHealthSettingsNudge("meal");
  return [hero, tableHTML, actionHTML, settingsNudge].filter(Boolean).join("");
};

const renderPalMessageBlock = ({ eyebrow = "", headline = "", support = "", bridge = "" } = {}) => {
  const parts = [];
  if (eyebrow) {
    parts.push(`<p class="pal-message-eyebrow mb-2">${cleanText(eyebrow)}</p>`);
  }
  if (headline) {
    parts.push(`<p class="pal-message-headline mb-2">${cleanText(headline)}</p>`);
  }
  if (support) {
    parts.push(`<p class="pal-message-support mb-2">${cleanText(support)}</p>`);
  }
  if (bridge) {
    parts.push(`<p class="pal-message-bridge mb-0">${cleanText(bridge)}</p>`);
  }
  if (!parts.length) return "";
  return `<div class="pal-message-block">${parts.join("")}</div>`;
};

const getHealthSettingsContext = () => {
  const pane = document.getElementById("guidance-pane");
  if (!pane) return null;
  const memberName = normalizeText(pane.dataset.memberName).trim();
  const goalLabel = normalizeText(pane.dataset.goalLabel).trim();
  const targetWeight = normalizeText(pane.dataset.targetWeight).trim();
  const settingsUrl = normalizeText(pane.dataset.settingsUrl).trim();
  return {
    memberName: memberName || "friend",
    goalLabel: goalLabel || "Lean & Strong",
    targetWeight,
    settingsUrl: settingsUrl || "/settings",
  };
};

const renderHealthSettingsNudge = (contextKey = "general") => {
  const ctx = getHealthSettingsContext();
  if (!ctx) return "";
  const weightText = ctx.targetWeight ? `${ctx.targetWeight} target` : "";
  let message = `Using: ${ctx.goalLabel}.`;
  if (contextKey === "vision") {
    message = `Using: ${ctx.goalLabel}${weightText ? ` • ${weightText}` : ""}.`;
  } else if (contextKey === "meal") {
    message = `Scored for: ${ctx.goalLabel}.`;
  } else if (contextKey === "workout") {
    message = `Tuned for: ${ctx.goalLabel}${weightText ? ` • ${weightText}` : ""}.`;
  }
  return `
    <p class="settings-nudge microcopy mb-0">
      ${cleanText(message)}
      <a href="${escapeHTML(ctx.settingsUrl)}" class="settings-nudge-link">Update it in Settings</a>
      if needed.
    </p>
  `;
};

const compactMinutesLabel = (value = "") => normalizeText(value).replace("minutes", "min").replace("minute", "min").trim();

const getMindHeaderCopy = (effect, totalTime) => {
  const timeLabel = compactMinutesLabel(totalTime || "2 minutes");
  const title = `⚡ ${timeLabel} Mind Reset`;
  if (effect === "FOCUSED") {
    return { title, subtitle: "Clear your head for better decisions" };
  }
  if (effect === "ENERGIZED") {
    return { title, subtitle: "Lift your energy without the crash" };
  }
  return { title, subtitle: "Ease stress and reset your focus" };
};

const extractNonMealMessage = (text = "") => {
  const raw = normalizeText(text).trim();
  if (!raw) return "";
  const directMatch = raw.match(/(?:^|\n)\s*NOT_MEAL:\s*([^\n]+)/i);
  if (directMatch) return directMatch[1].trim();
  return "";
};

const getSafeMealPlainFallback = (text = "") => {
  const stripped = normalizeText(text)
    .replace(/^\s*NOT_MEAL:\s*/gim, "")
    .replace(/^\s*Pal Nutrition Score:.*$/gim, "")
    .replace(/^\s*(Easy upgrade|Note|Next best move)\s*:.*$/gim, "")
    .replace(/(?:^|\n)(?:\|.*\|\n?)+/gm, "\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  const cleaned = sanitizeAiText(stripped);
  if (!cleaned) return "";
  const unsafePattern =
    /(^|\b)(traceback|exception|stack trace|http\s*\d{3}|invalid json|syntaxerror|referenceerror|typeerror|error:)\b/i;
  const looksLikeMarkup = /[`{}[\]|]{4,}|^-{4,}$/m.test(cleaned);
  if (unsafePattern.test(cleaned) || looksLikeMarkup) return "";
  const sentences = cleaned
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
    .filter((line) => /[a-z]/i.test(line));
  if (!sentences.length) return "";
  return sentences.join("\n\n");
};

const formatMealAnalysis = (text = "") => {
  if (!text.trim()) return "";
  const nonMealMessage = extractNonMealMessage(text);
  if (nonMealMessage) {
    return `<p class="microcopy text-warning mb-0">${cleanText(nonMealMessage)}</p>`;
  }
  const tableMatch = text.match(/((?:^\|.*\n?)+)/m);
  let before = text;
  let after = "";
  let tableHTML = "";
  if (tableMatch) {
    before = text.slice(0, tableMatch.index);
    after = text.slice(tableMatch.index + tableMatch[0].length);
    tableHTML = formatMealTable(tableMatch[0]);
  }
  const beforeSections = before
    .split(/\n\s*\n/)
    .map((section) => section.trim())
    .filter(Boolean);
  const afterSections = after
    .split(/\n\s*\n/)
    .map((section) => section.trim())
    .filter(Boolean);
  let scoreMeta = null;
  let encouragement = "";
  if (beforeSections.length) {
    const firstSectionLines = beforeSections[0]
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);
    if (firstSectionLines.length) {
      scoreMeta = parseMealScoreLine(firstSectionLines[0]);
      if (scoreMeta) {
        firstSectionLines.shift();
        encouragement = firstSectionLines.shift() || "";
        if (firstSectionLines.length) {
          beforeSections[0] = firstSectionLines.join("\n");
        } else {
          beforeSections.shift();
        }
      } else {
        encouragement = beforeSections.length ? beforeSections.shift() : "";
      }
    }
  }
  if (!scoreMeta && !encouragement && beforeSections.length) {
    encouragement = beforeSections.shift() || "";
  }
  if (!scoreMeta || !tableHTML) {
    const plainText = getSafeMealPlainFallback(text);
    if (plainText) {
      return formatMealCopy(plainText);
    }
    return `<p class="microcopy text-warning mb-0">Please share a real food photo or a quick text description.</p>`;
  }
  const actionIndex = afterSections.findIndex((section) => /^(note|easy upgrade|next best move)\s*:/i.test(section));
  let actionHTML = "";
  if (actionIndex !== -1) {
    actionHTML = renderMealAction(afterSections[actionIndex]);
    afterSections.splice(actionIndex, 1);
  }
  const intro = beforeSections.length ? formatMealCopy(beforeSections.join("\n\n")) : "";
  const outro = afterSections.length ? formatMealCopy(afterSections.join("\n\n")) : "";
  const hero = renderMealHero(scoreMeta, encouragement);
  const settingsNudge = renderHealthSettingsNudge("meal");
  const assembled = [hero, intro, tableHTML, actionHTML, outro, settingsNudge].filter(Boolean).join("");
  if (assembled) return assembled;
  return `<p>${cleanText(text)}</p>`;
};

const initMealTableScrollHints = (root = document) => {
  const wrappers = root.querySelectorAll(".meal-table-wrapper");
  wrappers.forEach((wrapper) => {
    if (!wrapper || wrapper.dataset.scrollInit === "true") return;
    wrapper.dataset.scrollInit = "true";
    const updateHint = () => {
      const overflow = wrapper.scrollWidth > wrapper.clientWidth + 2;
      if (!overflow) {
        delete wrapper.dataset.scrollable;
        delete wrapper.dataset.scrollEnd;
        return;
      }
      wrapper.dataset.scrollable = "true";
      const atEnd = wrapper.scrollLeft + wrapper.clientWidth >= wrapper.scrollWidth - 4;
      if (atEnd) {
        wrapper.dataset.scrollEnd = "true";
      } else {
        delete wrapper.dataset.scrollEnd;
      }
    };
    updateHint();
    wrapper.addEventListener("scroll", updateHint);
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(updateHint);
      observer.observe(wrapper);
    } else {
      window.addEventListener("resize", updateHint);
    }
  });
};

const renderMacroResult = (container, data) => {
  if (!container) return;
  const stats = data.macros || data;
  const entries = [
    { label: "Calories", value: `${stats.calories} kcal` },
    { label: "Protein", value: `${stats.protein_g} g` },
    { label: "Carbs", value: `${stats.carbs_g} g` },
    { label: "Fats", value: `${stats.fats_g} g` },
  ];
  container.innerHTML = `
    <div class="metric-grid">
      ${entries
        .map(
          (item) => `
        <div class="metric-chip">
          <span>${item.label}</span>
          <strong>${item.value}</strong>
        </div>`
        )
        .join("")}
    </div>
  `;
};

const renderMealResult = (container, payloadOrText, imageUrl) => {
  if (!container) return;
  const structured =
    payloadOrText && typeof payloadOrText === "object" && !Array.isArray(payloadOrText)
      ? formatStructuredMealPayload(payloadOrText)
      : "";
  const text =
    payloadOrText && typeof payloadOrText === "object" && !Array.isArray(payloadOrText)
      ? payloadOrText.analysis || ""
      : payloadOrText || "";
  const formatted = structured || formatMealAnalysis(text || "");
  let html = `<div class="ai-output ai-text reading-panel">${formatted || "<p>No analysis available.</p>"}</div>`;
  if (imageUrl) {
    html += `<div class="ai-image"><img src="data:image/png;base64,${imageUrl}" alt="Meal render"></div>`;
  }
  container.innerHTML = html;
  initMealTableScrollHints(container);
};

const queueScrollIntoView = (element, offset = 12) => {
  if (!element || typeof window === "undefined") return;
  const behavior =
    typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth";
  const scroll = () => {
    const nav = document.querySelector(".navbar");
    const navHeight = nav ? nav.getBoundingClientRect().height : 0;
    const top = Math.max(window.scrollY + element.getBoundingClientRect().top - navHeight - offset, 0);
    window.scrollTo({ top, behavior });
  };
  window.requestAnimationFrame(() => window.requestAnimationFrame(scroll));
};

const shouldScrollExpandTarget = (element, offset = 12) => {
  if (!element || typeof window === "undefined") return false;
  const nav = document.querySelector(".navbar");
  const navHeight = nav ? nav.getBoundingClientRect().height : 0;
  const adjustedTop = element.getBoundingClientRect().top - navHeight - offset;
  return adjustedTop > 48 || adjustedTop < -24;
};

const attachForms = () => {
  const macroForm = document.querySelector('[data-role="macro-form"]');
  const macroTarget = document.getElementById("macroResult");
  const macroResultsAnchor = document.querySelector('[data-role="macro-results-anchor"]');
  if (macroForm) {
    macroForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const submitBtn = macroForm.querySelector(".refresh-button");
      if (submitBtn) submitBtn.classList.add("is-loading");
      const fd = new FormData(macroForm);
      const res = await fetch(macroForm.action, { method: "POST", body: fd });
      let data = {};
      try {
        data = await res.json();
      } catch (error) {
        data = {};
      }
      if (!res.ok) {
        if (macroTarget) {
          macroTarget.innerHTML = `<span class="microcopy text-warning">${data.error || "Unable to refresh macros right now."}</span>`;
        }
        if (submitBtn) submitBtn.classList.remove("is-loading");
        return;
      }
      renderMacroResult(macroTarget, data);
      const estimateNote = document.querySelector("[data-role='macro-estimate-note']");
      if (estimateNote) {
        const noteText = typeof data.estimate_note === "string" ? data.estimate_note.trim() : "";
        estimateNote.textContent = noteText;
        estimateNote.hidden = !noteText;
      }
      const guidance = document.querySelector("[data-role='macro-guidance']");
      if (guidance && typeof data.guidance_html === "string") {
        guidance.innerHTML = data.guidance_html;
      }
      const insight = document.getElementById("physiqueInsight");
      if (insight) {
        insight.textContent = data.insight || "";
      }
      queueScrollIntoView(macroResultsAnchor || macroTarget, 20);
      if (submitBtn) submitBtn.classList.remove("is-loading");
    });
  }

  const mealForm = document.querySelector('[data-role="meal-form"]');
  const mealTarget = document.getElementById("mealResult");
  const mealPreviewWrapper = document.querySelector("[data-role='meal-upload-preview']");
  const mealPreviewImg = mealPreviewWrapper ? mealPreviewWrapper.querySelector("img") : null;
  const mealInput = mealForm ? mealForm.querySelector("#mealImage") : null;
  const mealDescriptionInput = mealForm ? mealForm.querySelector("#mealDescription") : null;
  const mealClearBtn = mealForm ? mealForm.querySelector("[data-role='meal-clear-photo']") : null;
  const mealStatus = mealForm ? mealForm.querySelector("[data-role='meal-status']") : null;
  const renderMealStatus = (html) => {
    if (!mealStatus) return;
    mealStatus.innerHTML = html;
    mealStatus.hidden = !html;
  };
  const clearMealPhotoSelection = () => {
    if (!mealInput) return;
    mealInput.value = "";
    if (mealPreviewWrapper) {
      mealPreviewWrapper.hidden = true;
    }
    if (mealPreviewImg) {
      mealPreviewImg.removeAttribute("src");
    }
    delete mealForm.dataset.mealRejectedPhoto;
  };
  if (mealStatus) {
    renderMealStatus("");
  }
  const clearMealRefinement = () => {
    if (!mealForm) return;
    delete mealForm.dataset.mealRefinementPending;
    delete mealForm.dataset.mealRefined;
  };
  const runMealAnalysis = async () => {
    if (!mealForm) return;
    if (mealForm.dataset.mealBusy === "true") return;
    mealForm.dataset.mealBusy = "true";
    const spinnerMarkup = `
      <div class="pal-chat-spinner is-loading" role="status">
        <span class="refresh-logo" aria-hidden="true"></span>
        <span>Pal is sizing up your meal...</span>
      </div>
    `;
    renderMealStatus("");
    if (mealTarget) {
      mealTarget.innerHTML = spinnerMarkup;
    }
    const fd = new FormData(mealForm);
    const descriptionText = mealDescriptionInput ? normalizeText(mealDescriptionInput.value).trim() : "";
    const shouldPreferTextOnly =
      mealForm.dataset.mealRejectedPhoto === "true" &&
      descriptionText.length > 0;
    if (shouldPreferTextOnly) {
      fd.delete("meal_image");
      renderMealStatus(
        `<span class="microcopy text-muted">Using your text description and ignoring the previous photo.</span>`
      );
    }
    try {
      const res = await fetch(mealForm.action, { method: "POST", body: fd });
      const raw = await res.text();
      let data = {};
      try {
        data = raw ? JSON.parse(raw) : {};
      } catch (error) {
        throw new Error("Pal hit a response formatting issue");
      }
      if (!res.ok) {
        const message = data.error || "Pal is unable to reach an external service at this time.";
        renderMealStatus(
          `<span class="microcopy text-warning">${message}. Try the text box below and tap Analyze meal instead.</span>`
        );
        if (mealTarget) {
          mealTarget.innerHTML = `<p class="microcopy text-warning">Pal hit a delay reading this meal photo. Add a quick meal note below and tap Analyze meal.</p>`;
        }
        clearMealRefinement();
        return;
      }
      renderMealStatus("");
      renderMealResult(mealTarget, data, data.image);
      if (normalizeText(data.meal_detected).trim().toLowerCase() === "no" && mealInput && mealInput.files && mealInput.files.length) {
        mealForm.dataset.mealRejectedPhoto = "true";
        renderMealStatus(
          `<span class="microcopy text-warning">That photo does not look like a meal. Add a description below or remove the photo, then tap Analyze meal.</span>`
        );
      } else {
        delete mealForm.dataset.mealRejectedPhoto;
      }
      queueScrollIntoView(mealTarget, 20);
      clearMealRefinement();
    } catch (error) {
      renderMealStatus(
        `<span class="microcopy text-warning">Pal hit a delay reading this meal photo. Try the text box below and tap Analyze meal.</span>`
      );
      if (mealTarget) {
        mealTarget.innerHTML = `<p class="microcopy text-warning">Pal still has your photo preview. Add a quick note below and tap Analyze meal for a clean estimate.</p>`;
      }
      clearMealRefinement();
    } finally {
      mealForm.dataset.mealBusy = "false";
    }
  };
  if (mealInput && mealPreviewWrapper && mealPreviewImg) {
    mealInput.addEventListener("change", (event) => {
      const file = event.target.files && event.target.files[0];
      if (!file) {
        mealPreviewWrapper.hidden = true;
        mealPreviewImg.removeAttribute("src");
        renderMealStatus("");
        clearMealRefinement();
        return;
      }
      const reader = new FileReader();
      reader.onload = (ev) => {
        mealPreviewImg.src = ev.target.result;
        mealPreviewWrapper.hidden = false;
      };
      reader.readAsDataURL(file);
      delete mealForm.dataset.mealRejectedPhoto;
      runMealAnalysis();
    });
  }
  if (mealDescriptionInput) {
    mealDescriptionInput.addEventListener("input", () => {
      const text = normalizeText(mealDescriptionInput.value).trim();
      if (mealForm.dataset.mealRejectedPhoto === "true" && text) {
        renderMealStatus(
          `<span class="microcopy text-muted">Your next analysis will use the text description unless you choose a new photo.</span>`
        );
      }
    });
  }
  if (mealClearBtn) {
    mealClearBtn.addEventListener("click", () => {
      clearMealPhotoSelection();
      renderMealStatus(
        `<span class="microcopy text-muted">Photo removed. Pal will use your text description on the next analysis.</span>`
      );
    });
  }
  if (mealForm) {
    mealForm.addEventListener("submit", (event) => {
      event.preventDefault();
      runMealAnalysis();
    });
  }
};

const hydrateIdeasBoard = async (board) => {
  if (!board || board.dataset.hydrating === "true") return;
  const endpoint = board.dataset.endpoint;
  if (!endpoint) return;
  board.dataset.hydrating = "true";
  if (!board.children.length) {
    board.innerHTML = `<div class="idea-card"><p class="microcopy">Priming Pal desk...</p></div>`;
  }
  try {
    const data = await fetchJSON(endpoint);
    const blocks = data.blocks || [];
    if (!blocks.length) {
      board.innerHTML = `<div class="idea-card"><p>${data.raw || "[Pal is resting]"}</p></div>`;
      return;
    }
    board.innerHTML = "";
    blocks.forEach((block) => {
      const card = document.createElement("div");
      card.className = "idea-card";
      card.innerHTML = `
        <div class="d-flex justify-content-between align-items-center mb-2">
          <strong>${block.ticker || block.title || "Ticker"}</strong>
          <span class="badge text-bg-dark">${(block.bias || "").toUpperCase()}</span>
        </div>
        <p class="microcopy mb-1">Levels: ${(block.levels || []).join(" • ")}</p>
        <p class="microcopy mb-1">Momentum: ${block.momentum || ""}</p>
        <p class="microcopy mb-0">Risk: ${block.risk || ""}</p>
      `;
      board.appendChild(card);
    });
  } catch (error) {
    board.innerHTML = `<div class="idea-card"><p class="microcopy">Pal is unable to reach an external service at this time.</p></div>`;
  } finally {
    delete board.dataset.hydrating;
  }
};

const initIdeasBoard = () => {
  const boards = document.querySelectorAll('[data-role="ideas-board"]');
  if (!boards.length) return;
  boards.forEach((board) => {
    if (board.dataset.ideasInit === "true") return;
    board.dataset.ideasInit = "true";
    let hydrated = false;
    const hydrateOnce = () => {
      if (hydrated) return;
      hydrated = true;
      hydrateIdeasBoard(board);
    };
    const sectionBody = board.closest(".section-body");
    if (!sectionBody || !sectionBody.classList.contains("collapsed")) {
      hydrateOnce();
      return;
    }
    const sectionId = sectionBody.id ? `#${sectionBody.id}` : null;
    if (!sectionId) return;
    const toggle = document.querySelector(`[data-role='section-toggle'][data-target='${sectionId}']`);
    if (!toggle) return;
    toggle.addEventListener("click", () => {
      if (!sectionBody.classList.contains("collapsed")) {
        hydrateOnce();
      }
    });
  });
};

const setToggleButtonVisual = (btn, collapsed, defaults = {}) => {
  if (!btn) return;
  const collapsedLabel = btn.dataset.collapsedLabel || defaults.collapsedText || "Show";
  const expandedLabel = btn.dataset.expandedLabel || defaults.expandedText || "Hide";
  const collapsedIcon = btn.dataset.collapsedIcon;
  const expandedIcon = btn.dataset.expandedIcon;
  const label = collapsed ? collapsedLabel : expandedLabel;
  const icon = collapsed ? collapsedIcon : expandedIcon;
  btn.setAttribute("aria-label", label);
  if (icon) {
    btn.innerHTML = `<span class="visually-hidden">${label}</span><span aria-hidden="true">${icon}</span>`;
  } else {
    btn.textContent = label;
  }
};

const bindPanelToggle = (btn, panel, collapsedText = "Show", expandedText = "Hide", options = {}) => {
  if (!btn || !panel) return;
  const shouldScrollOnExpand = options.scrollOnExpand !== false;
  const updateLabel = () => {
    const collapsed = panel.classList.contains("collapsed");
    setToggleButtonVisual(btn, collapsed, { collapsedText, expandedText });
  };
  btn.addEventListener("click", () => {
    panel.classList.toggle("collapsed");
    updateLabel();
    if (!panel.classList.contains("collapsed") && shouldScrollOnExpand) {
      const focusTarget =
        btn.closest(".section-block") ||
        btn.closest(".card") ||
        panel.closest(".section-block") ||
        panel.closest(".card") ||
        panel;
      if (shouldScrollExpandTarget(focusTarget, 16)) {
        queueScrollIntoView(focusTarget, 16);
      }
    }
  });
  updateLabel();
};

const initSentimentToggle = (root = document) => {
  const buttons = root.querySelectorAll('[data-role="sentiment-toggle"]');
  buttons.forEach((btn) => {
    if (btn.dataset.sentimentInit === "true") return;
    const card = btn.closest(".card") || root;
    const panel = card.querySelector('[data-role="sentiment-stream"]') || root.querySelector('[data-role="sentiment-stream"]');
    if (!panel) return;
    btn.dataset.sentimentInit = "true";
    btn.addEventListener("click", () => panel.classList.toggle("collapsed"));
  });
};

const initIdeasToggle = (root = document) => {
  const buttons = root.querySelectorAll('[data-role="ideas-toggle"]');
  buttons.forEach((btn) => {
    if (btn.dataset.ideasToggleInit === "true") return;
    const scope = btn.closest(".card") || root;
    const panel = scope.querySelector('[data-role="ideas-board"]');
    if (!panel) return;
    btn.dataset.ideasToggleInit = "true";
    bindPanelToggle(btn, panel);
  });
};

const initSizingToggle = (root = document) => {
  const buttons = root.querySelectorAll('[data-role="sizing-toggle"]');
  buttons.forEach((btn) => {
    if (btn.dataset.sizingToggleInit === "true") return;
    const scope = btn.closest(".card") || root;
    const panel = scope.querySelector('[data-role="sizing-grid"]') || root.querySelector('[data-role="sizing-grid"]');
    if (!panel) return;
    btn.dataset.sizingToggleInit = "true";
    bindPanelToggle(btn, panel);
  });
};

const initInlineCtas = (root = document) => {
  const ctas = root.querySelectorAll('[data-role="inline-cta"]');
  if (!ctas.length) return;
  ctas.forEach((cta) => {
    if (cta.dataset.ctaInit === "true") return;
    cta.dataset.ctaInit = "true";
    const key = cta.dataset.ctaKey || "";
    const days = parseInt(cta.dataset.ctaCooldownDays || "7", 10);
    const storageKey = key ? `cta:dismissed:${key}` : "";
    if (storageKey && window.localStorage) {
      const stored = window.localStorage.getItem(storageKey);
      if (stored) {
        const ts = parseInt(stored, 10);
        const ageDays = (Date.now() - ts) / (1000 * 60 * 60 * 24);
        if (!Number.isNaN(ageDays) && ageDays < days) {
          cta.style.display = "none";
          return;
        }
      }
    }
    const dismiss = cta.querySelector('[data-role="cta-dismiss"]');
    if (!dismiss) return;
    dismiss.addEventListener("click", () => {
      if (storageKey && window.localStorage) {
        window.localStorage.setItem(storageKey, String(Date.now()));
      }
      cta.style.display = "none";
    });
  });
};

// Mark table wrappers that overflow so CSS can show a right-edge fade hint
const markScrollableWrappers = (root = document) => {
  root.querySelectorAll(".table-responsive, .swing-watchlist-scroll").forEach((el) => {
    const check = () => {
      el.classList.toggle("is-scrollable", el.scrollWidth > el.clientWidth + 2);
    };
    check();
    // Re-check when user scrolls to the end — remove fade once fully scrolled
    el.addEventListener("scroll", () => {
      const atEnd = el.scrollLeft + el.clientWidth >= el.scrollWidth - 4;
      el.classList.toggle("is-scrollable", !atEnd && el.scrollWidth > el.clientWidth + 2);
    }, { passive: true });
  });
};

const initWealthControls = (root = document) => {
  initSentimentToggle(root);
  initIdeasToggle(root);
  initSizingToggle(root);
  initInlineCtas(root);
  initWatchlistRefresh(root);
  initOptionsDeskRefresh(root);
  initWatchlistForms(root);
  initMomentumToggle(root);
  initLevelsToggle(root);
  markScrollableWrappers(root);
};

const initHowItWorksVideo = () => {
  const section = document.getElementById("how-it-works");
  if (!section) return;
  const videoContainer = section.querySelector(".howitworks-video-card") || section;
  const videos = Array.from(videoContainer.querySelectorAll(".howitworks-video"));
  const overlay = section.querySelector("[data-role='howitworks-overlay']");
  if (!videos.length) return;

  const loadVideoSource = (video) => {
    if (!video) return;
    if (video.dataset.srcLoaded === "true") return;
    if (video.dataset.src) {
      video.src = video.dataset.src;
      video.dataset.srcLoaded = "true";
      video.preload = video.dataset.preloadHint || "auto";
      if (typeof video.load === "function") {
        video.load();
      }
    }
  };

  let currentIndex = 0;
  let started = false;

  const showVideo = (index) => {
    currentIndex = index % videos.length;
    videos.forEach((vid, idx) => {
      const isActive = idx === currentIndex;
      vid.style.display = isActive ? "block" : "none";
      vid.classList.toggle("active", isActive);
      if (isActive) {
        loadVideoSource(vid);
        const playPromise = vid.play();
        if (playPromise && typeof playPromise.catch === "function") playPromise.catch(() => {});
      } else {
        vid.pause();
      }
    });
  };

  const unmuteVideos = () => {
    videos.forEach((v) => (v.muted = false));
  };

  const pauseAllVideos = () => {
    videos.forEach((v) => v.pause());
  };

  const hideOverlay = () => {
    if (!overlay) return;
    overlay.classList.remove("show");
    overlay.style.pointerEvents = "none";
  };

  const startPlayback = () => {
    if (started) return;
    started = true;
    showVideo(currentIndex);
    videos
      .slice(1)
      .forEach((vid, index) => setTimeout(() => loadVideoSource(vid), (index + 1) * 400));
  };

  const resumeActiveVideo = () => {
    const activeVideo = section.querySelector(".howitworks-video.active");
    if (activeVideo) {
      loadVideoSource(activeVideo);
      const playPromise = activeVideo.play();
      if (playPromise && typeof playPromise.catch === "function") playPromise.catch(() => {});
    }
  };

  loadVideoSource(videos[0]);

  videos.forEach((vid, idx) => {
    vid.addEventListener("ended", () => {
      if (!started) return;
      showVideo((idx + 1) % videos.length);
    });
  });

  if (overlay) {
    overlay.classList.add("show");
    overlay.style.pointerEvents = "auto";
    overlay.addEventListener("click", () => {
      startPlayback();
      unmuteVideos();
      resumeActiveVideo();
      hideOverlay();
    });
  }

  const getVisibilityRatio = () => {
    const rect = videoContainer.getBoundingClientRect();
    const viewHeight = window.innerHeight || document.documentElement.clientHeight || 0;
    const visibleHeight = Math.min(rect.bottom, viewHeight) - Math.max(rect.top, 0);
    if (rect.height <= 0) return 0;
    return Math.max(0, Math.min(visibleHeight / rect.height, 1));
  };

  const isSectionInViewport = () => getVisibilityRatio() > 0.3;

  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.intersectionRatio >= 0.35) {
            startPlayback();
            resumeActiveVideo();
          } else if (entry.intersectionRatio <= 0.2 && started) {
            pauseAllVideos();
          }
        });
      },
      { threshold: [0, 0.2, 0.35], rootMargin: "0px 0px 0px 0px" }
    );
    observer.observe(videoContainer);
  } else {
    startPlayback();
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) {
      pauseAllVideos();
    } else if (started) {
      if (isSectionInViewport()) {
        resumeActiveVideo();
      }
    }
  });

  const handleScroll = () => {
    if (isSectionInViewport()) {
      startPlayback();
      resumeActiveVideo();
    } else if (started) {
      pauseAllVideos();
    }
  };

  window.addEventListener("scroll", handleScroll, { passive: true });
  window.addEventListener(
    "beforeunload",
    () => {
      pauseAllVideos();
    },
    { once: true }
  );
  if (!overlay) {
    startPlayback();
  }
};

const setPanelText = (panel, text) => {
  panel.innerHTML = "";
  const lines = (text || "").split("\n");
  lines.forEach((line, index) => {
    const span = document.createElement("span");
    span.textContent = line;
    panel.appendChild(span);
    if (index !== lines.length - 1) {
      panel.appendChild(document.createElement("br"));
    }
  });
};

const cycleHeroFeed = () => {
  const liveTile = document.querySelector("[data-role='live-agent-feed']");
  if (!liveTile) return;
  const line = liveTile.querySelector(".live-line");
  if (!line) return;
  const messages = [
    "Pal is scanning Mag7 price action...",
    "Health coach is sketching tomorrow’s workout...",
    "Trade desk mapping VWAP, options flow, and risk...",
    "Pal is drilling into the juiciest disclosures so you see what whales and lawmakers just did.",
    "Future-self preview warming up the render engines...",
  ];
  let index = 0;
  const swap = () => {
    index = (index + 1) % messages.length;
    line.textContent = messages[index];
  };
  setInterval(swap, 4000);
};

const rotateQuotes = () => {
  const line = document.querySelector("[data-role='quote-rotator'] .quote-line");
  if (!line) return;
  const quotes = [
    "\"Discipline is choosing between what you want now and what you want most.\"",
    "\"The market pays you to be disciplined, not right.\"",
    "\"Your body keeps the score. Feed it wins.\"",
  ];
  let index = 0;
  setInterval(() => {
    index = (index + 1) % quotes.length;
    line.textContent = quotes[index];
  }, 8000);
};

const primeTicker = () => {
  const ticker = document.querySelector("[data-role='social-ticker']");
  if (!ticker) return;
  if (ticker.dataset.duplicated === "true") return;
  ticker.innerHTML += ticker.innerHTML;
  ticker.dataset.duplicated = "true";
};

const initStickyCTA = () => {
  const bar = document.querySelector("[data-role='sticky-premium']");
  if (!bar) return;
  let lastY = window.scrollY;
  window.addEventListener("scroll", () => {
    const current = window.scrollY;
    if (current < lastY && current > 200) {
      bar.classList.add("show");
    } else {
      bar.classList.remove("show");
    }
    lastY = current;
  });
};

const DEFAULT_SECTION_CACHE_TTL_MS = 10 * 60 * 1000; // fallback if no per-section value

const getSectionCacheTtlMs = (container) => {
  if (!container) return DEFAULT_SECTION_CACHE_TTL_MS;
  const raw = container.dataset.cacheTtlMs;
  if (!raw) return DEFAULT_SECTION_CACHE_TTL_MS;
  const ttl = parseInt(raw, 10);
  if (Number.isNaN(ttl)) return DEFAULT_SECTION_CACHE_TTL_MS;
  return ttl;
};

const readSectionCache = (key, ttlMs) => {
  if (!key || typeof window === "undefined" || !window.sessionStorage) return null;
  try {
    const raw = sessionStorage.getItem(key);
    if (!raw) return null;
    const payload = JSON.parse(raw);
    if (!payload || typeof payload !== "object") return null;
    if (!payload.html || !payload.timestamp) return null;
    if (ttlMs <= 0) {
      sessionStorage.removeItem(key);
      return null;
    }
    if (Date.now() - payload.timestamp > ttlMs) {
      sessionStorage.removeItem(key);
      return null;
    }
    return payload.html;
  } catch (error) {
    return null;
  }
};

const writeSectionCache = (key, html) => {
  if (!key || typeof window === "undefined" || !window.sessionStorage) return;
  try {
    sessionStorage.setItem(key, JSON.stringify({ html, timestamp: Date.now() }));
  } catch (error) {
    // Best effort; ignore quota errors in private browsing.
  }
};

const SECTION_REQUEST_CONTROLLERS = {};

const waitForMinimumDelay = async (startedAt, minMs = 0) => {
  if (!minMs) return;
  const elapsed = Date.now() - startedAt;
  if (elapsed >= minMs) return;
  await new Promise((resolve) => setTimeout(resolve, minMs - elapsed));
};

const renderSectionLoaderMessage = (container, text, loading = false) => {
  const loadingClass = loading ? " is-loading" : "";
  const disabledAttr = loading ? " disabled" : "";
  container.innerHTML = `
    <p class="microcopy mb-0 d-flex align-items-center gap-2" style="color: #5eead4;">
      <span>${text}</span>
      <button type="button" class="btn btn-link btn-sm p-0 section-refresh-link d-inline-flex align-items-center gap-1${loadingClass}" data-role="section-refresh"${disabledAttr}>
        <span class="refresh-logo" aria-hidden="true"></span>
      </button>
    </p>
  `;
};

// Re-show a clickable "See latest..." link after manual watchlist save
const showSeeLatestLink = (mode) => {
  const container = getSectionLoaderForMode(mode);
  if (!container) return;
  const msg = mode === "long"
    ? "Your Holdings changed &mdash; Get recommendations, Actions &amp; Allocations"
    : "Your Watchlist changed &mdash; Get recommendations, Levels &amp; Positions";
  container.innerHTML = `<p class="microcopy mb-0"><a href="#" class="link-accent" data-role="section-load-link">${msg}</a></p>`;
  const link = container.querySelector("[data-role='section-load-link']");
  if (link) {
    link.addEventListener("click", (e) => {
      e.preventDefault();
      refreshDeskForMode(mode, { force: true, showLoadingLine: true, minVisibleMs: 500 });
    }, { once: true });
  }
};

const getSectionLoaderForMode = (mode) => {
  if (mode !== "long" && mode !== "swing") return null;
  const sectionId = mode === "swing" ? "#swingSection" : "#longSection";
  return document.querySelector(`${sectionId} [data-role='section-loader']`);
};

const refreshSectionLoader = async (container, options = {}) => {
  if (!container || container.dataset.loading === "true") return false;
  const endpoint = container.dataset.endpoint;
  if (!endpoint) return false;
  const userKey = document?.body?.dataset?.userKey || "anon";
  const cacheKey = `section:${userKey}:${endpoint}`;
  const forceRefresh = options.force === true;
  const manualRefresh = options.manualRefresh === true;
  const minVisibleMs = Number.isFinite(options.minVisibleMs) ? options.minVisibleMs : options.showLoadingLine === true ? 450 : 0;
  const responseHtml = typeof options.responseHtml === "string" ? options.responseHtml : null;
  const focusTarget =
    container.closest(".section-block") ||
    container.closest(".card") ||
    container.closest(".section-body") ||
    container;
  const requestEndpoint = forceRefresh
    ? (() => {
        const url = new URL(endpoint, window.location.origin);
        url.searchParams.set("force", "1");
        if (manualRefresh) {
          url.searchParams.set("manual_refresh", "1");
        }
        return url.toString();
      })()
    : endpoint;
  if (options.showLoadingLine === true) {
    const loadingText = options.loadingText || container.dataset.loadingText || "Get recommendations, Actions &amp; Allocations for your Holdings";
    renderSectionLoaderMessage(container, loadingText, true);
  }
  const startedAt = Date.now();
  const refreshBtn = container.querySelector("[data-role='section-refresh']");
  container.dataset.loading = "true";
  container.classList.add("section-refreshing");
  if (refreshBtn) refreshBtn.classList.add("is-loading");
  if (responseHtml !== null) {
    try {
      await waitForMinimumDelay(startedAt, minVisibleMs);
      container.innerHTML = responseHtml;
      container.dataset.hasWarmCache = "true";
      writeSectionCache(cacheKey, responseHtml);
      initWealthControls(container);
      initIdeasBoard();
      if (manualRefresh) {
        queueScrollIntoView(focusTarget, 16);
      }
      return true;
    } finally {
      container.classList.remove("section-refreshing");
      delete container.dataset.loading;
      if (refreshBtn) refreshBtn.classList.remove("is-loading");
    }
  }
  if (SECTION_REQUEST_CONTROLLERS[endpoint]) {
    SECTION_REQUEST_CONTROLLERS[endpoint].abort();
  }
  const controller = new AbortController();
  SECTION_REQUEST_CONTROLLERS[endpoint] = controller;
  try {
    const res = await fetch(requestEndpoint, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
      signal: controller.signal,
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    const html = await res.text();
    await waitForMinimumDelay(startedAt, minVisibleMs);
    container.innerHTML = html;
    container.dataset.hasWarmCache = "true";
    writeSectionCache(cacheKey, html);
    initWealthControls(container);
    initIdeasBoard();
    if (manualRefresh) {
      queueScrollIntoView(focusTarget, 16);
    }
    return true;
  } catch (error) {
    if (error.name === "AbortError") return false;
    container.innerHTML = `<p class="microcopy text-warning">Pal is unable to reach an external service at this time.</p>`;
    return false;
  } finally {
    container.classList.remove("section-refreshing");
    delete container.dataset.loading;
    if (refreshBtn) refreshBtn.classList.remove("is-loading");
    if (SECTION_REQUEST_CONTROLLERS[endpoint] === controller) {
      delete SECTION_REQUEST_CONTROLLERS[endpoint];
    }
  }
};

const initSectionLoaders = () => {
  const containers = document.querySelectorAll("[data-role='section-loader']");
  if (!containers.length) return;
  containers.forEach((container) => {
    if (container.dataset.loaderInit === "true") return;
    container.dataset.loaderInit = "true";
    if (container.dataset.refreshInit !== "true") {
      container.dataset.refreshInit = "true";
      container.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-role='section-refresh']");
        if (!btn) return;
        event.preventDefault();
        refreshSectionLoader(container, {
          force: container.dataset.forceRefresh === "true",
          manualRefresh: true,
        });
      });
    }
    const endpoint = container.dataset.endpoint;
    if (!endpoint) return;
    const userKey = document?.body?.dataset?.userKey || "anon";
    const cacheKey = `section:${userKey}:${endpoint}`;
    const cachedHtml = readSectionCache(cacheKey, getSectionCacheTtlMs(container));
    if (cachedHtml) {
      container.innerHTML = cachedHtml;
      container.dataset.hasWarmCache = "true";
      initWealthControls(container);
      initIdeasBoard();
    }
    let loading = false;
    const loadSection = async () => {
      if (loading || container.dataset.loading === "true") return;
      loading = true;
      if (container.dataset.hasWarmCache === "true") {
        // Warm cache — silent background refresh, no visual change yet
      } else {
        const loadingText = container.dataset.loadingText || "Get recommendations, Actions &amp; Allocations for your Holdings";
        renderSectionLoaderMessage(container, loadingText, true);
      }
      try {
        await refreshSectionLoader(container, {
          force: container.dataset.forceRefresh === "true",
          showLoadingLine: false,
        });
      } catch (error) {
        container.innerHTML = `<p class="microcopy text-warning">Pal is unable to reach an external service at this time.</p>`;
      } finally {
        loading = false;
      }
    };

    // Wire the static "See latest..." link as a click-to-load trigger
    const wireStaticLink = () => {
      const link = container.querySelector("[data-role='section-load-link']");
      if (!link) return;
      link.addEventListener("click", (e) => {
        e.preventDefault();
        loadSection();
      });
    };
    wireStaticLink();

    const sectionBody = container.closest(".section-body");
    const hookToggle = () => {
      if (!sectionBody) return;
      const sectionId = sectionBody.id ? `#${sectionBody.id}` : null;
      if (!sectionId) return;
      const toggle = document.querySelector(`[data-role='section-toggle'][data-target='${sectionId}']`);
      if (!toggle) return;
      toggle.addEventListener("click", () => {
        if (!sectionBody.classList.contains("collapsed")) {
          // Only auto-load if we have a warm cache (silent background refresh).
          // Otherwise show the static link and let the user click to load.
          if (container.dataset.hasWarmCache === "true") {
            loadSection();
          }
        }
      });
    };

    if (sectionBody) {
      hookToggle();
      if (!sectionBody.classList.contains("collapsed")) {
        // Section already open on page load — auto-load if cached, otherwise
        // let the user click the link.
        if (container.dataset.hasWarmCache === "true") {
          loadSection();
        }
      }
    } else {
      loadSection();
    }

    if (container.dataset.preload === "true") {
      const delay = parseInt(container.dataset.preloadDelay || "400", 10);
      setTimeout(loadSection, delay);
    }
  });
};

const getWatchlistRefreshContext = (root, mode, form = null) => {
  const activeForm =
    form ||
    root.querySelector(`[data-role='watchlist-form'][data-watchlist-mode='${mode}']`);
  return {
    form: activeForm,
    span: root.querySelector(`[data-role='ai-suggested'][data-mode='${mode}']`),
    rationaleWrap: root.querySelector(`[data-role='ai-rationale-wrap'][data-mode='${mode}']`),
    rationale: root.querySelector(`[data-role='ai-rationale'][data-mode='${mode}']`),
    updated: root.querySelector(`[data-role='ai-updated'][data-mode='${mode}']`),
    errorLine: root.querySelector(`[data-role='ai-error'][data-mode='${mode}']`),
    hiddenInput: activeForm ? activeForm.querySelector("input[name='ai_value']") : null,
  };
};

const isPalSuggestionStale = (form) => {
  if (!form) return false;
  const mode = form.dataset.watchlistMode || "";
  const uiRefreshTtlMs = mode === "swing" ? 15 * 60 * 1000 : mode === "long" ? 60 * 60 * 1000 : 0;
  const cacheTtlMs = parseInt(form.dataset.aiCacheTtlMs || "0", 10) || 0;
  const ttlMs = uiRefreshTtlMs || cacheTtlMs;
  const cacheTs = parseFloat(form.dataset.aiCacheTs || "0");
  if (!ttlMs || !Number.isFinite(cacheTs) || cacheTs <= 0) return false;
  return Date.now() - cacheTs * 1000 > ttlMs;
};

const updatePalRefreshVisibility = (form, mode) => {
  if (!form) return;
  const activeMode = mode || form.dataset.watchlistMode || "";
  const refreshBtn = form.querySelector(`[data-role='ai-refresh'][data-mode='${activeMode}']`);
  const suggested = form.querySelector(`[data-role='ai-suggested'][data-mode='${activeMode}']`);
  if (!refreshBtn || !suggested) return;
  const hasSuggestion = Boolean((suggested.textContent || "").trim());
  refreshBtn.classList.toggle("d-none", !(hasSuggestion && isPalSuggestionStale(form)));
};

const wireProcessingRefresh = (root, mode) => {
  const errorLine = root.querySelector(`[data-role='ai-error'][data-mode='${mode}']`);
  const aiRefreshBtn = root.querySelector(`[data-role='ai-refresh'][data-mode='${mode}']`);
  if (!errorLine || !aiRefreshBtn) return;
  const refreshBtn = errorLine.querySelector("[data-role='processing-refresh']");
  if (!refreshBtn || refreshBtn.dataset.processingInit === "true") return;
  refreshBtn.dataset.processingInit = "true";
  refreshBtn.addEventListener("click", () => {
    aiRefreshBtn.click();
  });
};

const refreshDeskForMode = async (mode, options = {}) => {
  const loader = getSectionLoaderForMode(mode);
  if (!loader || typeof refreshSectionLoader !== "function") return false;
  return refreshSectionLoader(loader, {
    force: options.force === true || loader.dataset.forceRefresh === "true",
    manualRefresh: true,
    showLoadingLine: options.showLoadingLine === true,
    minVisibleMs: options.minVisibleMs,
    responseHtml: options.responseHtml,
  });
};

const buildApplyWatchlistEndpoint = (mode) => {
  const url = new URL(`/wealth/watchlist/apply/${mode}`, window.location.origin);
  const loader = getSectionLoaderForMode(mode);
  if (loader && loader.dataset.endpoint) {
    const endpointUrl = new URL(loader.dataset.endpoint, window.location.origin);
    endpointUrl.searchParams.forEach((value, key) => {
      url.searchParams.set(key, value);
    });
  }
  return url.toString();
};

const refreshPalSuggestions = async (root, mode, options = {}) => {
  const startedAt = Date.now();
  const minVisibleMs = Number.isFinite(options.minVisibleMs) ? options.minVisibleMs : 450;
  const { form, span, rationaleWrap, rationale, updated, errorLine, hiddenInput } = getWatchlistRefreshContext(
    root,
    mode,
    options.form
  );
  try {
    const res = await fetch(`/wealth/watchlist/refresh/${mode}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.error || "Pal could not refresh ideas right now. Try Refresh again in a moment.");
    }
    await waitForMinimumDelay(startedAt, minVisibleMs);
    if (span) {
      const suffix = data.error ? ` (${data.error})` : "";
      span.textContent = `${data.tickers}${suffix}`;
    }
    if (errorLine) {
      if (data.error) {
        if (data.error.startsWith("Pal is fetching fresh ideas")) {
          errorLine.innerHTML = `Pal is fetching fresh ideas. <span class="ai-refresh-logo" aria-hidden="true"></span> <button class="btn btn-link btn-sm p-0 section-refresh-link" type="button" data-role="processing-refresh" data-mode="${mode}">Refresh</button>`;
          wireProcessingRefresh(root, mode);
        } else {
          errorLine.textContent = data.error;
        }
        errorLine.classList.remove("d-none");
      } else {
        errorLine.textContent = "";
        errorLine.classList.add("d-none");
      }
    }
    if (updated && data.time) {
      updated.textContent = data.time;
    }
    if (form && Number.isFinite(Number(data.cache_timestamp))) {
      form.dataset.aiCacheTs = String(data.cache_timestamp);
      updatePalRefreshVisibility(form, mode);
    }
    if (hiddenInput) {
      hiddenInput.value = (data.tickers || "").replace(/\s+/g, "");
    }
    if (rationale) {
      if (Array.isArray(data.rationale) && data.rationale.length) {
        if (rationaleWrap) rationaleWrap.classList.remove("d-none");
        let tbody = rationale.querySelector("tbody");
        if (!tbody) {
          rationale.innerHTML = '<table class="table table-sm table-striped align-middle mb-0 rationale-table"><thead class="table-light"><tr><th>Ticker</th><th>Why</th></tr></thead><tbody></tbody></table>';
          tbody = rationale.querySelector("tbody");
        }
        tbody.innerHTML = data.rationale
          .map(
            (item) =>
              `<tr><td class="rationale-ticker"><strong>${item.ticker}</strong></td><td class="rationale-reason">${item.reason}</td></tr>`
          )
          .join("");
      } else {
        const tbody = rationale.querySelector("tbody");
        if (tbody) tbody.innerHTML = "";
        if (rationaleWrap) rationaleWrap.classList.add("d-none");
      }
    }
    return { ok: true, data, form, span, rationale, updated, errorLine, hiddenInput };
  } catch (error) {
    await waitForMinimumDelay(startedAt, minVisibleMs);
    const message =
      error && error.message && error.message !== "Failed to fetch"
        ? error.message
        : "Pal could not refresh ideas right now. Try Refresh again in a moment.";
    if (span) {
      span.textContent = message;
    }
    if (rationale) {
      const errTbody = rationale.querySelector("tbody");
      if (errTbody) errTbody.innerHTML = `<tr><td colspan="2" class="text-warning">${message}</td></tr>`;
    }
    if (errorLine) {
      errorLine.textContent = message;
      errorLine.classList.remove("d-none");
    }
    return { ok: false, error, form, span, rationale, updated, errorLine, hiddenInput };
  }
};

const initWatchlistRefresh = (root = document) => {
  const buttons = root.querySelectorAll("[data-role='ai-refresh']");
  if (!buttons.length) return;
  buttons.forEach((btn) => {
    if (btn.dataset.refreshInit === "true") return;
    btn.dataset.refreshInit = "true";
    wireProcessingRefresh(root, btn.dataset.mode);
    btn.addEventListener("click", async () => {
      const mode = btn.dataset.mode;
      const { span, rationaleWrap, rationale, errorLine } = getWatchlistRefreshContext(root, mode, btn.closest("form"));
      const processingBtn = errorLine ? errorLine.querySelector("[data-role='processing-refresh']") : null;
      const refreshWrap = btn.closest(".ai-refresh-wrap");
      const originalLabel = btn.textContent;
      const processingLabel = processingBtn ? processingBtn.textContent : "";
      btn.disabled = true;
      btn.textContent = "Refreshing...";
      if (processingBtn) {
        processingBtn.textContent = "Refreshing...";
      }
      if (span) span.textContent = "Refreshing Pal suggestion";
      if (rationale) {
        if (rationaleWrap) rationaleWrap.classList.remove("d-none");
        const rTbody = rationale.querySelector("tbody");
        if (rTbody) rTbody.innerHTML = '<tr><td colspan="2" class="text-muted">Refreshing rationale…</td></tr>';
      }
      if (refreshWrap) refreshWrap.classList.add("is-loading");
      if (errorLine) errorLine.classList.add("is-loading");
      try {
        await refreshPalSuggestions(root, mode, { form: btn.closest("form"), minVisibleMs: 500 });
      } finally {
        btn.disabled = false;
        btn.textContent = originalLabel;
        if (processingBtn) {
          processingBtn.textContent = processingLabel;
        }
        if (refreshWrap) refreshWrap.classList.remove("is-loading");
        if (errorLine) errorLine.classList.remove("is-loading");
      }
    });
  });
};

const initOptionsDeskRefresh = (root = document) => {
  const button = root.querySelector("[data-role='options-refresh']");
  if (!button || button.dataset.optionsRefreshInit === "true") return;
  button.dataset.optionsRefreshInit = "true";
  button.addEventListener("click", async () => {
    const originalLabel = button.textContent;
    const refreshWrap = button.closest(".section-refresh-wrap");
    const sectionBody = document.querySelector("#optionsBody");
    const toggle = document.querySelector("[data-role='section-toggle'][data-target='#optionsBody']");
    const section = document.querySelector("#optionsSection");
    if (sectionBody && sectionBody.classList.contains("collapsed")) {
      sectionBody.classList.remove("collapsed");
      if (section) section.classList.remove("collapsed");
      if (toggle) {
        setToggleButtonVisual(toggle, false);
      }
    }
    button.disabled = true;
    button.classList.add("is-loading");
    if (refreshWrap) refreshWrap.classList.add("is-loading");
    button.textContent = "Refreshing...";
    try {
      const res = await fetch("/wealth/watchlist/refresh/options", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
      });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.error || "Pal is unable to reach an external service at this time.");
      }
      const optionsSection = document.querySelector("#optionsSection [data-role='section-loader']");
      if (optionsSection) {
        await refreshSectionLoader(optionsSection, { force: true, manualRefresh: true });
      }
    } catch (error) {
      button.textContent = originalLabel;
      button.disabled = false;
      button.classList.remove("is-loading");
      if (refreshWrap) refreshWrap.classList.remove("is-loading");
      // Best effort: keep UI clean if refresh fails.
      return;
    }
    button.textContent = originalLabel;
    button.disabled = false;
    button.classList.remove("is-loading");
    if (refreshWrap) refreshWrap.classList.remove("is-loading");
  });
};

// Client-side ticker validation — mirrors server _sanitize_ticker + _normalize_and_validate_watchlist
const TICKER_STOPWORDS = new Set([
  "I","IM","IVE","ID","MY","ME","WE","US","IT","ITS",
  "DONT","HAVE","TO","ARE","WAS","WERE","WILL","CAN","NOT",
  "IS","DO","DID","HAS","HAD","GET","GOT","LET","MAY","BE","BEEN","DOES",
  "THE","AND","WITH","FROM","THIS","THAT","FOR","BUT","OR",
  "AT","IN","ON","BY","AN","IF","SO","UP",
  "YOU","YOUR","AS","OF",
  "YES","NO","NONE","NA","OK",
  "BUY","SELL","HOLD","LONG","PUT","CALL",
  "TRADE","SHORT","SWING","ENTRY","EXIT","STOP",
  "PRICE","PRICES",
  "AM","PM","ET","EST","EDT","NOW","TODAY","WEEK",
  "LIVE","DATA","NOTE","ALERT","NEWS","TOP",
  "HIGH","CLOSE",
]);
const validateTickerInput = (value, maxTickers) => {
  if (!value || !value.trim()) return null; // empty is fine
  const tokens = value.trim().split(/[,\s]+/).filter(Boolean);
  const issues = [];
  const valid = [];
  const seen = new Set();
  for (const raw of tokens) {
    const symbol = raw.toUpperCase().replace(/[^A-Z.]/g, "");
    if (!symbol) {
      issues.push(`"${raw}" has invalid characters`);
    } else if (symbol.length > 5) {
      issues.push(`"${raw}" is too long (max 5 chars)`);
    } else if (TICKER_STOPWORDS.has(symbol)) {
      issues.push(`"${raw}" is not a ticker`);
    } else if (seen.has(symbol)) {
      // duplicate — silently skip
    } else {
      seen.add(symbol);
      valid.push(symbol);
    }
  }
  return issues.length ? issues[0] : null;
};

const initWatchlistForms = (root = document) => {
  const forms = root.querySelectorAll("[data-role='watchlist-form']");
  if (!forms.length) return;

  forms.forEach((form) => {
    if (form.dataset.watchInit === "true") return;
    form.dataset.watchInit = "true";
    const maxTickers = parseInt(form.dataset.maxTickers || "0", 10) || 0;
    const manualInput = form.querySelector("textarea[name$='watchlist']") || form.querySelector("input[name$='watchlist']");
    const warning = form.querySelector("[data-role='watchlist-warning']");
    const applyBtn = form.querySelector("[data-role='apply-pal-suggests']");
    updatePalRefreshVisibility(form);
    const showStatus = (message, isError = false) => {
      const status = form.querySelector("[data-role='autosave-status']");
      if (!status) return;
      status.textContent = message;
      status.classList.toggle("text-warning", isError);
      status.classList.toggle("text-muted", !isError);
      status.classList.remove("d-none");
      clearTimeout(status._timer);
      status._timer = setTimeout(() => {
        status.classList.add("d-none");
      }, isError ? 5000 : 1400);
    };
    const hint = form.querySelector(".tiny-note");
    const updateWarning = () => {
      if (!warning) return;
      const tickerIssue = manualInput ? validateTickerInput(manualInput.value, maxTickers) : null;
      if (tickerIssue) {
        warning.textContent = tickerIssue;
        warning.classList.remove("d-none");
        if (hint) hint.classList.add("d-none");
        return;
      }
      warning.classList.add("d-none");
      if (hint) hint.classList.remove("d-none");
    };
    const saveBtn = form.querySelector("[data-role='save-watchlist']");
    let saving = false;
    const submitForm = async (mode) => {
      if (saving) return null;
      const modeInput = form.querySelector("input[name='update_mode']");
      if (modeInput) modeInput.value = mode;
      const fd = new FormData(form);
      try {
        saving = true;
        if (saveBtn) saveBtn.disabled = true;
        const res = await fetch(form.action, {
          method: "POST",
          headers: { "X-Requested-With": "XMLHttpRequest" },
          body: fd,
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.error || "Save failed");
        if (data && data.watchlist && manualInput) {
          manualInput.value = data.watchlist;
          autoResize();
        }
        if (data && data.limit_note) {
          showStatus(data.limit_note, true);
        } else if (data && data.rejected && data.rejected.length) {
          showStatus(`Saved (dropped: ${data.rejected.join(", ")})`, true);
        } else {
          showStatus("Saved");
        }
        // Brief green flash on save button
        if (saveBtn) {
          saveBtn.classList.add("saved");
          setTimeout(() => saveBtn.classList.remove("saved"), 1200);
        }
        // Re-show "See latest..." so user can refresh with new tickers
        const wMode = form.dataset.watchlistMode || "";
        if (wMode) showSeeLatestLink(wMode);
        return data;
      } catch (error) {
        console.warn("Watchlist save failed", error);
        showStatus("Couldn't save. Try again.", true);
        return null;
      } finally {
        saving = false;
        if (saveBtn) saveBtn.disabled = false;
      }
    };
    // Auto-resize textarea to fit content (2 rows baseline, expands naturally)
    const maxH = 64;
    const autoResize = () => {
      if (!manualInput || manualInput.tagName !== "TEXTAREA") return;
      manualInput.style.height = "auto";
      manualInput.style.height = Math.min(manualInput.scrollHeight, maxH) + "px";
    };
    // Live validation as user types (no save)
    if (manualInput) {
      manualInput.addEventListener("input", () => { updateWarning(); autoResize(); });
      autoResize(); // size on initial load
    }
    // Manual save on button click
    if (saveBtn) {
      saveBtn.addEventListener("click", () => {
        updateWarning();
        if (validateTickerInput(manualInput?.value, maxTickers)) return;
        submitForm("custom");
      });
    }
    // Also save on Enter key
    if (manualInput) {
      manualInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          updateWarning();
          if (validateTickerInput(manualInput.value, maxTickers)) return;
          submitForm("custom");
        }
      });
    }
    if (applyBtn) {
      applyBtn.addEventListener("click", async () => {
        const mode = applyBtn.dataset.mode;
        const { span, rationaleWrap, rationale, updated, errorLine, hiddenInput } = getWatchlistRefreshContext(root, mode, form);
        const suggestionsRow = span ? span.closest("span") : null;
        const updatedRow = updated ? updated.closest("div") : null;
        let progressLine = errorLine || root.querySelector(`[data-role='ai-error'][data-mode='${mode}']`);
        let createdProgressLine = false;
        let refreshSucceeded = false;
        let keepProgressLine = false;
        if (!progressLine) {
          progressLine = document.createElement("p");
          progressLine.className = "microcopy text-muted mt-1 mb-0 ai-processing";
          progressLine.dataset.role = "ai-error";
          progressLine.dataset.mode = mode;
          const anchor = updatedRow || suggestionsRow;
          if (anchor) {
            anchor.insertAdjacentElement("afterend", progressLine);
          } else {
            form.appendChild(progressLine);
          }
          createdProgressLine = true;
        }
        const originalLabel = applyBtn.textContent;
        applyBtn.disabled = true;
        applyBtn.textContent = "Refreshing...";
        progressLine.classList.remove("d-none");
        progressLine.classList.add("ai-processing", "is-loading");
        progressLine.innerHTML = `See latest Pal suggests <span class="ai-refresh-logo" aria-hidden="true"></span> <span class="section-refresh-link">Refreshing...</span>`;
        try {
          if (isPalSuggestionStale(form)) {
            const refreshResult = await refreshPalSuggestions(root, mode, { form, minVisibleMs: 500 });
            if (!refreshResult.ok) {
              showStatus("Pal could not refresh ideas right now. Try again in a moment.", true);
              keepProgressLine = true;
              return;
            }
          }
          applyBtn.textContent = "Applying...";
          progressLine.classList.remove("d-none");
          progressLine.classList.add("ai-processing", "is-loading");
          progressLine.innerHTML = `Applying Pal suggests <span class="ai-refresh-logo" aria-hidden="true"></span>`;
          const refreshedContext = getWatchlistRefreshContext(root, mode, form);
          const activeHiddenInput = refreshedContext.hiddenInput || hiddenInput;
          const activeSpan = refreshedContext.span || span;
          const visibleTickers = activeHiddenInput && activeHiddenInput.value
            ? activeHiddenInput.value
            : ((activeSpan && activeSpan.textContent) || "").split("(")[0].trim();
          const res = await fetch(buildApplyWatchlistEndpoint(mode), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify({ visible_tickers: visibleTickers }),
          });
          const data = await res.json();
          if (!res.ok) {
            showStatus(data.error || "Couldn't refresh. Try again.", true);
            return;
          }
          if (manualInput) {
            manualInput.value = data.watchlist || data.tickers || "";
            autoResize();
          }
          if (span) {
            const suffix = data.error ? ` (${data.error})` : "";
            span.textContent = `${data.tickers || ""}${suffix}`;
          }
          if (updated && data.time) {
            updated.textContent = data.time;
          }
          if (Number.isFinite(Number(data.cache_timestamp))) {
            form.dataset.aiCacheTs = String(data.cache_timestamp);
          }
          if (hiddenInput) {
            hiddenInput.value = (data.tickers || "").replace(/\s+/g, "");
          }
          if (rationale) {
            if (Array.isArray(data.rationale) && data.rationale.length) {
              if (rationaleWrap) rationaleWrap.classList.remove("d-none");
              let applyTbody = rationale.querySelector("tbody");
              if (!applyTbody) {
                rationale.innerHTML = '<table class="table table-sm table-striped align-middle mb-0 rationale-table"><thead class="table-light"><tr><th>Ticker</th><th>Why</th></tr></thead><tbody></tbody></table>';
                applyTbody = rationale.querySelector("tbody");
              }
              applyTbody.innerHTML = data.rationale
                .map(
                  (item) =>
                    `<tr><td class="rationale-ticker"><strong>${item.ticker}</strong></td><td class="rationale-reason">${item.reason}</td></tr>`
                )
                .join("");
            } else {
              const applyTbody = rationale.querySelector("tbody");
              if (applyTbody) applyTbody.innerHTML = "";
              if (rationaleWrap) rationaleWrap.classList.add("d-none");
            }
          }
          if (progressLine) {
            if (data.error) {
              progressLine.textContent = data.error;
              progressLine.classList.remove("d-none");
              keepProgressLine = true;
            } else {
              progressLine.innerHTML = "";
              progressLine.classList.add("d-none");
            }
          }
          showStatus("Saved");
          await refreshDeskForMode(mode, {
            showLoadingLine: true,
            minVisibleMs: 500,
            responseHtml: data.section_html || "",
          });
          refreshSucceeded = true;
        } finally {
          applyBtn.disabled = false;
          applyBtn.textContent = originalLabel;
          progressLine.classList.remove("is-loading");
          progressLine.classList.remove("ai-processing");
          if (createdProgressLine && refreshSucceeded && !keepProgressLine) {
            progressLine.remove();
          }
        }
      });
    }
  });
};

const initMomentumToggle = (root = document) => {
  const buttons = root.querySelectorAll("[data-role='momentum-toggle']");
  buttons.forEach((btn) => {
    if (btn.dataset.momentumToggleInit === "true") return;
    const scope = btn.closest(".card") || root;
    const panel = scope.querySelector("[data-role='momentum-panel']");
    if (!panel) return;
    btn.dataset.momentumToggleInit = "true";
    bindPanelToggle(btn, panel);
  });
};

const initLevelsToggle = (root = document) => {
  const buttons = root.querySelectorAll("[data-role='levels-toggle']");
  buttons.forEach((btn) => {
    if (btn.dataset.levelsToggleInit === "true") return;
    const scope = btn.closest(".card") || root;
    const panel = scope.querySelector("[data-role='levels-panel']");
    if (!panel) return;
    btn.dataset.levelsToggleInit = "true";
    bindPanelToggle(btn, panel);
  });
};

const initSectionToggles = () => {
  const buttons = document.querySelectorAll("[data-role='section-toggle']");
  if (!buttons.length) return;
  buttons.forEach((btn) => {
    const targetId = btn.dataset.target;
    const target = document.querySelector(targetId);
    const section = btn.closest(".section-block");
    if (!target) return;
    const updateLabel = () => {
      const collapsed = target.classList.contains("collapsed");
      setToggleButtonVisual(btn, collapsed);
      if (section) {
        section.classList.toggle("collapsed", collapsed);
      }
    };
    btn.addEventListener("click", () => {
      target.classList.toggle("collapsed");
      updateLabel();
      if (!target.classList.contains("collapsed")) {
        const focusTarget = section || target;
        if (shouldScrollExpandTarget(focusTarget, 16)) {
          queueScrollIntoView(focusTarget, 16);
        }
      }
    });
    updateLabel();
  });
};

const hydrateCoachPanels = () => {
  const section = document.querySelector("[data-coach-workout], [data-coach-endpoint]");
  if (!section) return;
  const visionSection = document.getElementById("vision");
  const workoutPanel = section.querySelector("[data-role='coach-panel'][data-type='workout']");
  const previewPanel = section.querySelector("[data-role='coach-panel'][data-type='preview']");
  const workoutEndpoint = section.dataset.coachWorkout;
  const previewEndpoint = section.dataset.coachPreview;
  const combinedEndpoint = section.dataset.coachEndpoint;
  const useSplit = Boolean(workoutEndpoint && previewEndpoint);
  const goalField = document.querySelector("[data-pref-field='health_goal']");
  const weightField = document.querySelector("[data-pref-field='target_weight']");
  const weeksField = visionSection ? visionSection.querySelector("[data-role='vision-weeks']") : null;
  const genderField = visionSection ? visionSection.querySelector("[data-role='vision-gender']") : null;
  const workoutLevelField = section.querySelector("[data-role='workout-level']");
  const workoutDurationField = section.querySelector("[data-role='workout-duration']");

  const buildEndpoint = (endpoint, params) => {
    if (!endpoint) return endpoint;
    const url = new URL(endpoint, window.location.origin);
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value === undefined || value === null || value === "") return;
      url.searchParams.set(key, value);
    });
    return url.toString();
  };

  const readCoachCache = (panel, cacheKey) => {
    if (!panel || !cacheKey || typeof window === "undefined" || !window.sessionStorage) return null;
    const ttlMs = getSectionCacheTtlMs(panel);
    try {
      const raw = sessionStorage.getItem(cacheKey);
      if (!raw) return null;
      const payload = JSON.parse(raw);
      if (!payload || typeof payload !== "object") return null;
      if (!payload.data || !payload.timestamp) return null;
      if (ttlMs <= 0) {
        sessionStorage.removeItem(cacheKey);
        return null;
      }
      if (Date.now() - payload.timestamp > ttlMs) {
        sessionStorage.removeItem(cacheKey);
        return null;
      }
      return payload.data;
    } catch (error) {
      return null;
    }
  };

  const writeCoachCache = (panel, cacheKey, data) => {
    if (!panel || !cacheKey || typeof window === "undefined" || !window.sessionStorage) return;
    try {
      sessionStorage.setItem(cacheKey, JSON.stringify({ data, timestamp: Date.now() }));
    } catch (error) {
      // Best effort; ignore quota errors in private browsing.
    }
  };

  const coachParams = () => ({
    goal: goalField?.value || section.dataset.goal,
    level: workoutLevelField?.value || section.dataset.level,
    weeks: weeksField?.value || section.dataset.weeks,
    weight: weightField?.value || section.dataset.weight,
    weight_unit: section.dataset.weightUnit,
    gender: genderField?.value || section.dataset.gender,
    minutes: workoutDurationField?.value,
  });

  const setLoading = (panel, state) => {
    if (!panel) return;
    panel.classList.toggle("is-loading", state);
    if (state && panel.dataset.type === "workout") {
      const target = panel.querySelector("[data-role='workout-content']") || panel;
      target.innerHTML = `
        <div class="pal-chat-spinner">
          <span class="refresh-logo" aria-hidden="true"></span>
          <span class="microcopy">Agents crafting your sets...</span>
        </div>
      `;
    }
  };

  const showError = (panel, error) => {
    if (!panel) return;
    panel.innerHTML = `<span class="microcopy">Pal is unable to reach an external service at this time.</span>`;
  };

  const updatePanel = (panel, text) => {
    if (!panel) return;
    const target = panel.querySelector("[data-role='workout-content']") || panel;
    setPanelText(target, text || "[Awaiting coach]");
  };

  const renderWorkoutPanel = (panel, payload, options = {}) => {
    if (!panel) return;
    const shouldScroll = options.scroll === true;
    if (!payload || typeof payload === "string") {
      updatePanel(panel, payload);
      if (shouldScroll) {
        queueScrollIntoView(panel, 20);
      }
      return;
    }
    const target = panel.querySelector("[data-role='workout-content']") || panel;
    const ctx = getHealthSettingsContext();
    const totalTime = cleanText(payload.total_time || "");
    const sections = Array.isArray(payload.sections) ? payload.sections : [];
    const notes = cleanText(payload.notes || "");
    const parts = [];
    const durationLabel = compactMinutesLabel(totalTime || `${workoutDurationField?.value || ""} min`);
    if (ctx) {
      parts.push(
        renderPalMessageBlock({
          eyebrow: "⚡ Today's Edge",
          headline: `${ctx.memberName}, this ${durationLabel || "quick"} plan keeps your ${ctx.goalLabel.toLowerCase()} momentum moving.`,
          support: "Fits today without overwhelming you.",
        })
      );
    }
    sections.forEach((section) => {
      const name = cleanText(section.name || "");
      const duration = cleanText(section.duration || "");
      const instructions = cleanText(section.instructions || "");
      if (!name && !instructions) return;
      parts.push(
        `<div class="mb-2"><strong>${name || "Section"}</strong>${duration ? ` <span class="microcopy text-muted">(${duration})</span>` : ""}<p class="microcopy mb-0">${instructions}</p></div>`
      );
    });
    if (notes) {
      parts.push(`<p class="microcopy text-muted mb-0">${notes}</p>`);
    }
    parts.push(renderHealthSettingsNudge("workout"));
    target.innerHTML = parts.join("");
    if (shouldScroll) {
      queueScrollIntoView(panel, 20);
    }
  };

  const controllerStore = {};

  const loadSingle = async (panel, endpoint, key, params, options = {}) => {
    if (!panel || !endpoint) return;
    const shouldScroll = options.scroll === true;
    if (key === "workout") {
      const userKey = document?.body?.dataset?.userKey || "anon";
      const cacheKey = `health-workout:${userKey}:${params.goal || ""}:${params.level || ""}:${params.minutes || ""}`;
      const cached = readCoachCache(panel, cacheKey);
      if (cached) {
        renderWorkoutPanel(panel, cached, { scroll: shouldScroll });
        return;
      }
      panel.dataset.cacheKey = cacheKey;
    }
    if (controllerStore[key]) {
      controllerStore[key].abort();
    }
    const controller = new AbortController();
    controllerStore[key] = controller;
    setLoading(panel, true);
    try {
      const data = await fetchJSON(buildEndpoint(endpoint, params), { signal: controller.signal });
      if (controllerStore[key] !== controller) return;
      if (key === "workout") {
        renderWorkoutPanel(panel, data.workout, { scroll: shouldScroll });
        if (panel.dataset.cacheKey) {
          writeCoachCache(panel, panel.dataset.cacheKey, data.workout);
        }
      } else {
        updatePanel(panel, data[key]);
      }
    } catch (error) {
      if (error.name === "AbortError") return;
      showError(panel, error);
    } finally {
      if (controllerStore[key] === controller) {
        setLoading(panel, false);
      }
    }
  };

  if (useSplit) {
    const params = coachParams();
    loadSingle(workoutPanel, workoutEndpoint, "workout", params, { scroll: false });
    loadSingle(previewPanel, previewEndpoint, "preview", params);
    if (workoutLevelField) {
      workoutLevelField.addEventListener("change", () => {
        loadSingle(workoutPanel, workoutEndpoint, "workout", coachParams(), { scroll: true });
      });
    }
    if (workoutDurationField) {
      workoutDurationField.addEventListener("change", () => {
        loadSingle(workoutPanel, workoutEndpoint, "workout", coachParams(), { scroll: true });
      });
    }
    [goalField, weightField, weeksField, genderField].forEach((field) => {
      if (!field) return;
      const eventName = field.tagName === "INPUT" ? "blur" : "change";
      field.addEventListener(eventName, () => {
        loadSingle(previewPanel, previewEndpoint, "preview", coachParams());
      });
    });
    return;
  }

  if (!combinedEndpoint) return;
  setLoading(workoutPanel, true);
  setLoading(previewPanel, true);
  fetchJSON(buildEndpoint(combinedEndpoint, coachParams()))
    .then((data) => {
      renderWorkoutPanel(workoutPanel, data.workout, { scroll: false });
      updatePanel(previewPanel, data.preview);
    })
    .catch((error) => {
      showError(workoutPanel, error);
      showError(previewPanel, error);
    })
    .finally(() => {
      setLoading(workoutPanel, false);
      setLoading(previewPanel, false);
    });
};

const hydrateVision = () => {
  const form = document.querySelector("[data-role='vision-form']");
  const target = document.getElementById("visionResult");
  if (!form || !target) return;
  const visionSection = document.getElementById("vision");
  const fileInput = form.querySelector("#referencePhoto");
  const weeksSelect = visionSection ? visionSection.querySelector("[data-role='vision-weeks']") : null;
  const genderSelect = visionSection ? visionSection.querySelector("[data-role='vision-gender']") : null;
  const goalSelect = visionSection ? visionSection.querySelector("[data-role='vision-goal']") : null;
  const status = visionSection ? visionSection.querySelector("[data-role='vision-status']") : null;
  const defaultVisionMessage = "See your 4–24 week transformation in seconds.";
  const previewWrapper = document.querySelector("[data-role='vision-upload-preview']");
  const previewImg = previewWrapper ? previewWrapper.querySelector("img") : null;
  const generatedWrapper = document.querySelector("[data-role='vision-generated']");
  const generatedImg = generatedWrapper ? generatedWrapper.querySelector("img") : null;
  const resetPreview = () => {
    if (previewWrapper && previewImg) {
      previewWrapper.hidden = true;
      previewImg.removeAttribute("src");
    }
  };
  const showPreview = (file) => {
    if (!previewWrapper || !previewImg || !file) return;
    const reader = new FileReader();
    reader.onload = (event) => {
      previewImg.src = event.target.result;
      previewWrapper.hidden = false;
      const previewTarget = status && !status.hidden ? status : previewWrapper;
      queueScrollIntoView(previewTarget);
    };
    reader.readAsDataURL(file);
  };
  const setGenerated = (src) => {
    if (!generatedWrapper || !generatedImg) return;
    if (src) {
      generatedImg.src = src;
      generatedWrapper.hidden = false;
    } else {
      generatedWrapper.hidden = true;
      generatedImg.removeAttribute("src");
    }
  };
  const renderStatus = (html) => {
    target.innerHTML = html;
  };
  const renderAnalyzing = () => {
    if (status) status.hidden = false;
    renderStatus("");
  };
  const renderError = (message) => {
    const fallback =
      "Pal is having trouble with this photo. Please try a different, well-lit shot under 10MB or retry in a bit.";
    if (status) status.hidden = true;
    renderStatus(`<span class="microcopy text-warning">${message || fallback}</span>`);
  };
  const submitVision = async () => {
    const file = fileInput && fileInput.files && fileInput.files[0];
    if (!file) {
      if (status) status.hidden = true;
      renderStatus(`<span class="microcopy">${defaultVisionMessage}</span>`);
      return;
    }
    const visionPanel = document.querySelector("[data-role='vision-panel']");
    const visionToggle = document.querySelector("[data-role='vision-toggle']");
    if (visionPanel && visionPanel.classList.contains("collapsed")) {
      visionPanel.classList.remove("collapsed");
      if (visionToggle) {
        setToggleButtonVisual(visionToggle, false);
      }
    }
    if (form.dataset.visionBusy === "true") return;
    form.dataset.visionBusy = "true";
    renderAnalyzing();
    setGenerated(null);
    const fd = new FormData(form);
    if (goalSelect) {
      fd.set("goal", goalSelect.value || "recomp");
    }
    if (weeksSelect) {
      fd.set("weeks", weeksSelect.value || "12");
    }
    if (genderSelect) {
      fd.set("gender", genderSelect.value || "");
    }
    try {
      const res = await fetch(form.action, { method: "POST", body: fd });
      const payload = await res.json();
      if (!res.ok || payload.error) {
        renderError(
          payload.error ||
            "Pal is unable to reach an external service at this time. Please re-try with a photo of you that is well lit and under 10MB."
        );
        return;
      }
      if (payload.image) {
        setGenerated(`data:image/png;base64,${payload.image}`);
      } else {
        setGenerated(null);
      }
      let html = "";
      html += renderPalMessageBlock({
        eyebrow: "Future You",
        headline: payload.headline || "",
        support: payload.support || "",
        bridge: payload.bridge || "",
      });
      if (payload.notice) {
        html += `<div class="microcopy mb-2">${payload.notice}</div>`;
      }
      if (payload.preview) {
        html += `<p class="microcopy mb-0">${cleanText(payload.preview)}</p>`;
      } else {
        html += `<p class="microcopy mb-0">Pal is dialing in your plan.</p>`;
      }
      html += renderHealthSettingsNudge("vision");
      if (status) status.hidden = true;
      renderStatus(html);
    } catch (error) {
      if (status) status.hidden = true;
      renderError("Pal is unable to reach an external service at this time.");
    } finally {
      form.dataset.visionBusy = "false";
    }
  };
  if (fileInput) {
    fileInput.addEventListener("change", (event) => {
      const file = event.target.files && event.target.files[0];
      if (!file) {
        resetPreview();
        setGenerated(null);
        if (status) status.hidden = true;
        renderStatus(`<span class="microcopy">${defaultVisionMessage}</span>`);
        return;
      }
      showPreview(file);
      submitVision();
    });
  }
  const reactiveSelects = [weeksSelect, genderSelect, goalSelect].filter(Boolean);
  reactiveSelects.forEach((select) => {
    select.addEventListener("change", () => {
      const file = fileInput && fileInput.files && fileInput.files[0];
      if (file) submitVision();
    });
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submitVision();
  });
};

const hydrateMealPreview = () => {
  const form = document.querySelector("[data-role='meal-form']");
  const input = form ? form.querySelector("#mealImage") : null;
  const panel = document.querySelector("[data-role='meal-panel']");
  const toggle = document.querySelector("[data-role='meal-toggle']");
  const status = form ? form.querySelector("[data-role='meal-status']") : null;
  const result = document.getElementById("mealResult");
  const wrapper = document.querySelector("[data-role='meal-upload-preview']");
  const img = wrapper ? wrapper.querySelector("img") : null;
  if (!form || !input || !wrapper || !img) return;
  const reset = () => {
    wrapper.hidden = true;
    img.removeAttribute("src");
  };
  const show = (file) => {
    const reader = new FileReader();
    reader.onload = (event) => {
      img.src = event.target.result;
      wrapper.hidden = false;
      const previewTarget = status && !status.hidden ? status : result || wrapper;
      queueScrollIntoView(previewTarget);
    };
    reader.readAsDataURL(file);
  };
  input.addEventListener("change", (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) {
      reset();
      return;
    }
    if (panel && panel.classList.contains("collapsed")) {
      panel.classList.remove("collapsed");
      if (toggle) {
        setToggleButtonVisual(toggle, false);
      }
    }
    show(file);
  });
};

const hydrateMacroPreview = () => {
  const form = document.querySelector("[data-role='macro-form']");
  const input = form ? form.querySelector("#physiquePhoto") : null;
  const wrapper = document.querySelector("[data-role='macro-upload-preview']");
  const img = wrapper ? wrapper.querySelector("img") : null;
  if (!form || !input || !wrapper || !img) return;
  const reset = () => {
    wrapper.hidden = true;
    img.removeAttribute("src");
  };
  const show = (file) => {
    const reader = new FileReader();
    reader.onload = (event) => {
      img.src = event.target.result;
      wrapper.hidden = false;
    };
    reader.readAsDataURL(file);
  };
  input.addEventListener("change", (event) => {
    const file = event.target.files && event.target.files[0];
    if (!file) {
      reset();
      return;
    }
    show(file);
  });
};

const initPalChat = () => {
  const form = document.querySelector("[data-role='pal-chat-form']");
  const output = document.querySelector("[data-role='pal-chat-output']");
  if (!form || !output) return;
  const textarea = form.querySelector("textarea");

  // Debug logging helper - only logs when APP_LOG_VERBOSE is true
  // and the message matches a small allowlist of critical events.
  const debugLog = (...args) => {
    if (!(window.UPLIFTPAL_CONFIG && window.UPLIFTPAL_CONFIG.APP_LOG_VERBOSE)) {
      return;
    }
    const first = typeof args[0] === "string" ? args[0] : "";
    const allowlist = [
      "[Voice Debug] Already speaking",
      "[Voice Debug] speechGuard prevented duplicate",
      "[Voice Debug] Speech error",
      "[Stream Debug] JSON parse error",
      "[Stream Debug] Payload error",
      "[Submit Debug] Already submitting",
    ];
    const shouldLog = allowlist.some((prefix) => first.startsWith(prefix));
    if (shouldLog) {
      console.log(...args);
    }
  };

  if (textarea) {
    try {
      textarea.enterKeyHint = "send";
    } catch (err) {}
    textarea.addEventListener("keydown", (event) => {
      const key = event.key || event.code || "";
      if (!event.shiftKey && (key.toLowerCase() === "enter" || key.toLowerCase() === "return")) {
        event.preventDefault();
        form.requestSubmit();
      }
    });
    // Scroll chat into view when keyboard appears on mobile
    textarea.addEventListener("focus", () => {
      setTimeout(() => {
        const chatCard = document.getElementById("pal-chat");
        if (chatCard) {
          chatCard.scrollIntoView({ behavior: "smooth", block: "start" });

        }
      }, 300);
    });
  }
  const voiceBtn = document.querySelector('#pal-chat').querySelector("[data-role='pal-chat-voice']");
  const chatTitle = document.querySelector('.pal-chat-title');
  const baseTitleText = chatTitle ? chatTitle.textContent : '';
  const basePrompt = ""; // Keep blank after first interaction
  let shouldSpeak = false;
  let isSubmitting = false;
  let speechGuard = false;
  // Text-to-speech functionality
  let lastSpokenText = "";
  let lastSpokenAt = 0;
  let isSpeaking = false; // Global flag to prevent any duplicate speaking
  const normalizeSpeechText = (value) =>
    (value || "")
      .replace(/<[^>]*>/g, "")
      .replace(/&nbsp;/g, " ")
      .replace(/\[\d+\]/g, "")
      .replace(/\*/g, "")  // Remove asterisks to prevent "asterisk" being spoken
      .replace(/[_~`]/g, "")  // Remove markdown formatting characters
      .replace(/\s+/g, " ")
      .trim();
  const normalizeForCompare = (value) => normalizeSpeechText(value).toLowerCase();
  const dedupeChatReply = (text) => {
    const raw = text || "";
    const normalized = normalizeForCompare(raw);
    if (!normalized || normalized.length < 120) return raw;
    if (normalized.length % 2 === 0) {
      const half = normalized.length / 2;
      if (normalized.slice(0, half) === normalized.slice(half)) {
        return raw.slice(0, Math.floor(raw.length / 2)).trim();
      }
    }
    const parts = raw.split(/\n{2,}/).map((part) => part.trim()).filter(Boolean);
    if (parts.length >= 2) {
      const mid = Math.floor(parts.length / 2);
      const first = parts.slice(0, mid).map(normalizeForCompare).join("||");
      const second = parts.slice(mid).map(normalizeForCompare).join("||");
      if (first && first === second) {
        return parts.slice(0, mid).join("\n\n").trim();
      }
    }
    return raw;
  };
  const normalizeChatReply = (text) => {
    let raw = dedupeChatReply(text || "");
    if (!raw) return raw;
    const paragraphs = raw
      .split(/\n{2,}/)
      .map((para) => para.replace(/\[\d+\]/g, "").trim())
      .filter(Boolean);
    if (!paragraphs.length) return raw;
    const seen = new Set();
    const cleanedParas = [];
    paragraphs.forEach((para) => {
      const lines = para.split(/\n+/).map((line) => line.replace(/\s+/g, " ").trim()).filter(Boolean);
      const hasBullets = lines.some((line) => /^([-•*]|\d+\.|[a-zA-Z][\)\.])\s+/.test(line));
      if (hasBullets) {
        const cleanedLines = [];
        lines.forEach((line) => {
          const key = line.toLowerCase();
          if (!key || seen.has(key)) return;
          seen.add(key);
          cleanedLines.push(line);
        });
        if (cleanedLines.length) {
          cleanedParas.push(cleanedLines.join("\n"));
        }
        return;
      }
      const sentences = lines.join(" ").split(/(?<=[.!?])\s+/);
      const cleanedSentences = [];
      sentences.forEach((sentence) => {
        const key = sentence.trim().toLowerCase();
        if (!key || seen.has(key)) return;
        seen.add(key);
        cleanedSentences.push(sentence.trim());
      });
      if (cleanedSentences.length) {
        cleanedParas.push(cleanedSentences.join(" "));
      }
    });
    if (!cleanedParas.length) return raw;
    let result = "";
    cleanedParas.forEach((para) => {
      if (result.length >= 500) return;
      const separator = result ? "\n\n" : "";
      const available = 500 - result.length - separator.length;
      if (available <= 0) return;
      if (para.length <= available) {
        result += separator + para;
      } else {
        let trimmed = para.slice(0, available).trim();
        if (!/([-•*]|\d+\.|[a-zA-Z][\)\.])\s+/.test(para)) {
          const lastStop = Math.max(trimmed.lastIndexOf("."), trimmed.lastIndexOf("!"), trimmed.lastIndexOf("?"));
          if (lastStop > 120) {
            trimmed = trimmed.slice(0, lastStop + 1).trim();
          }
        } else {
          const lastBreak = Math.max(trimmed.lastIndexOf("\n"), trimmed.lastIndexOf("\r"));
          if (lastBreak > 0) {
            trimmed = trimmed.slice(0, lastBreak).trim();
          }
        }
        if (trimmed) {
          result += separator + trimmed;
        }
      }
    });
    return result || raw;
  };
  let speechReady = false;
  let activeUtterance = null;
  const primeSpeech = () => {
    if (!("speechSynthesis" in window)) return;
    try {
      const primer = new SpeechSynthesisUtterance(" ");
      primer.volume = 0;
      window.speechSynthesis.speak(primer);
      window.speechSynthesis.cancel();
    } catch (err) {}
  };
  const speakText = (text) => {
    const normalized = normalizeSpeechText(text);
    if (!normalized || (normalized === lastSpokenText && Date.now() - lastSpokenAt < 10000)) {
      debugLog('[Voice Debug] Skipping duplicate or empty text:', normalized === lastSpokenText ? 'duplicate' : 'empty');
      return;
    }

    // Global speaking flag check
    if (isSpeaking) {
      debugLog('[Voice Debug] Already speaking (global flag), ignoring duplicate call');
      return;
    }

    // Additional check: if we're currently speaking the same text, don't interrupt
    if (activeUtterance && window.speechSynthesis.speaking) {
      debugLog('[Voice Debug] Already speaking (synthesis check), ignoring duplicate call');
      return;
    }

    // Set flags immediately to prevent duplicate calls
    lastSpokenText = normalized;
    lastSpokenAt = Date.now();
    isSpeaking = true;

    // Cancel any ongoing speech
    if (window.speechSynthesis.speaking) {
      window.speechSynthesis.cancel();
    }
    if (activeUtterance) {
      activeUtterance.onend = null;
      activeUtterance = null;
    }

    // Clean HTML tags for speech
    const cleanText = normalized;

    if ('speechSynthesis' in window && cleanText.trim()) {
      const doSpeak = () => {
        const utterance = new SpeechSynthesisUtterance(cleanText);
        // Optimize parameters for better quality with default iOS voices
        utterance.rate = 1.0;    // Normal speed
        utterance.pitch = 1.5;   // Higher pitch for less robotic tone (allowed range is 0-2)
        utterance.volume = 0.25; // Low volume (25%)

        // Use best available English voice (prefer modern/Enhanced/Siri voices on iOS)
        const voices = window.speechSynthesis.getVoices();
        if (voices.length > 0) {
          const nameIncludes = (voice, terms) =>
            voice && voice.name && terms.some((term) => voice.name.toLowerCase().includes(term));
          const preferredVoice =
            voices.find((v) => v.lang === "en-US" && nameIncludes(v, ["siri"])) ||
            voices.find((v) => v.lang === "en-US" && nameIncludes(v, ["enhanced", "premium", "natural"])) ||
            voices.find((v) => v.lang === "en-US" && v.name && !v.name.toLowerCase().includes("compact")) ||
            voices.find((v) => v.lang && v.lang.startsWith("en") && nameIncludes(v, ["siri"])) ||
            voices.find((v) => v.lang && v.lang.startsWith("en") && nameIncludes(v, ["enhanced", "premium", "natural"])) ||
            voices.find((v) => v.lang && v.lang.startsWith("en") && v.name && !v.name.toLowerCase().includes("compact")) ||
            voices.find((v) => v.lang === "en-US") ||
            voices.find((v) => v.lang && v.lang.startsWith("en"));
          if (preferredVoice) {
            utterance.voice = preferredVoice;
          }
        }
        utterance.onend = () => {
          debugLog('[Voice Debug] Speech ended normally');
          activeUtterance = null;
          isSpeaking = false;
          lastSpokenAt = Date.now();
          if (chatTitle) chatTitle.textContent = baseTitleText; // Restore header title
        };
        utterance.onerror = (event) => {
          debugLog('[Voice Debug] Speech error:', event.error);
          activeUtterance = null;
          isSpeaking = false;
          lastSpokenAt = Date.now();
          if (chatTitle) chatTitle.textContent = baseTitleText; // Restore header title
        };
        activeUtterance = utterance;
        debugLog('[Voice] Speaking with voice:', utterance.voice ? utterance.voice.name + ' (' + utterance.voice.voiceURI + ')' : 'default', 'rate:', utterance.rate, 'text:', cleanText.substring(0, 50));
        // Show tip to stop voice in header
        if (chatTitle) chatTitle.textContent = "Double-tap mic to stop voice →";
        window.speechSynthesis.speak(utterance);
      };

      // iOS Safari needs voices to be loaded first
      if (window.speechSynthesis.getVoices().length === 0 && !speechReady) {
        window.speechSynthesis.onvoiceschanged = () => {
          window.speechSynthesis.onvoiceschanged = null;
          speechReady = true;
          doSpeak();
        };
      } else {
        doSpeak();
      }
    }
  };
  const scrollToOutput = () => {
    setTimeout(() => {
      if (output) {
        output.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }, 100);
  };
  const renderReply = (html, isStreaming = false) => {
    // First try to find ai-message-current (actively streaming message)
    let existing = output.querySelector(".ai-message-current");
    debugLog('[Render Debug] renderReply called. isStreaming:', isStreaming, 'existing current:', !!existing, 'html length:', html.length);

    // If streaming and no current marker, check if there's already an ai-message (safety check)
    if (isStreaming && !existing) {
      const allAiMessages = output.querySelectorAll('.ai-message');
      if (allAiMessages.length > 0) {
        // Use the last ai-message if it exists
        existing = allAiMessages[allAiMessages.length - 1];
        // Add the current marker to it
        existing.classList.add('ai-message-current');
        debugLog('[Render Debug] Found existing ai-message, reusing it for streaming');
      }
    }

    if (existing) {
      debugLog('[Render Debug] Updating existing message');
      existing.innerHTML = html;
      if (!isStreaming) {
        debugLog('[Render Debug] Removing ai-message-current class');
        existing.classList.remove("ai-message-current");
      }
    } else {
      debugLog('[Render Debug] Creating new message div');
      const msgDiv = document.createElement("div");
      msgDiv.className = isStreaming ? "chat-message ai-message ai-message-current mb-2" : "chat-message ai-message mb-2";
      msgDiv.innerHTML = html;
      output.appendChild(msgDiv);
      debugLog('[Render Debug] Total ai-message elements:', output.querySelectorAll('.ai-message').length);
    }
    scrollToOutput();
  };
  const renderStatus = (text) => {
    const existing = output.querySelector(".ai-message-current");
    if (existing) {
      existing.innerHTML = `
        <div class="pal-chat-spinner is-loading">
          <span class="refresh-logo" aria-hidden="true"></span>
          <span>${text}</span>
        </div>`;
    } else {
      const msgDiv = document.createElement("div");
      msgDiv.className = "chat-message ai-message ai-message-current mb-2";
      msgDiv.innerHTML = `
        <div class="pal-chat-spinner is-loading">
          <span class="refresh-logo" aria-hidden="true"></span>
          <span>${text}</span>
        </div>`;
      output.appendChild(msgDiv);
    }
    scrollToOutput();
  };
  const renderIdle = () => {
    output.innerHTML = '';
  };
  const submitVoiceFile = async (file) => {
    if (!file) return;
    const formData = new FormData();
    formData.append("audio", file, file.name || "pal-voice.webm");
    renderStatus("Transcribing…");
    try {
      const res = await fetch("/chat/voice", {
        method: "POST",
        credentials: "same-origin",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        renderReply((data && data.error) || "Transcription failed.");
        return;
      }
      if (data && data.text) {
        textarea.value = data.text;
        // Auto-submit with countdown
        let countdown = 2;
        const countdownInterval = setInterval(() => {
          if (countdown > 0) {
            renderStatus(`Sending in ${countdown}...`);
            countdown--;
          } else {
            clearInterval(countdownInterval);
            shouldSpeak = true;
            form.requestSubmit();
          }
        }, 1000);
      } else {
        renderReply((data && data.error) || "No speech detected.");
      }
    } catch (error) {
      renderReply(`[Network issue] ${error.message}`);
    }
  };
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    debugLog('[Submit Debug] Form submit triggered');
    const message = (textarea.value || "").trim();
    if (!message) {
      renderReply("Type a quick note first.");
      return;
    }
    if (isSubmitting) {
      debugLog('[Submit Debug] Already submitting, blocking duplicate');
      return;
    }
    debugLog('[Submit Debug] Starting new submission');
    isSubmitting = true;
    speechGuard = false;
    lastSpokenText = ""; // Reset for new question to allow voice response
    output.innerHTML = ""; // Clear previous messages
    textarea.placeholder = ""; // Clear placeholder after first use
    renderStatus("Pal is typing…");
    let timezone = null;
    try {
      if (typeof Intl !== "undefined" && Intl.DateTimeFormat) {
        timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || null;
      }
    } catch (err) {
      timezone = null;
    }
    const requestId = Date.now() + '-' + Math.random().toString(36).substr(2, 9);
    debugLog('[Submit Debug] Request ID:', requestId, 'Message:', message.substring(0, 50));
    const payload = { message, timezone, stream: true };
    try {
      const res = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify(payload),
      });
      debugLog('[Submit Debug] Request', requestId, 'received response');
      const contentType = res.headers.get("content-type") || "";
      if (res.redirected || res.status === 401) {
        renderReply("Session expired. Please log back in.");
        isSubmitting = false;
        return;
      }
      if (!res.ok) {
        let data = {};
        if (contentType.includes("application/json")) {
          data = await res.json();
        }
        renderReply((data && data.error) || "Pal is offline right now.");
        isSubmitting = false;
        return;
      }
      if (contentType.includes("text/event-stream") && res.body) {
        debugLog('[Stream Debug] Request', requestId, '- Starting event-stream processing');
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        let reply = "";
        let tokenCount = 0;
        while (true) {
          const { value, done } = await reader.read();
          if (done) {
            debugLog('[Stream Debug] Stream done. Total tokens:', tokenCount, 'Final reply length:', reply.length);
            break;
          }
          buffer += decoder.decode(value, { stream: true });
          const parts = buffer.split("\n\n");
          buffer = parts.pop() || "";
          debugLog('[Stream Debug] Processing', parts.length, 'parts');
          parts.forEach((part) => {
            const line = part.trim();
            if (!line.startsWith("data:")) return;
            const raw = line.slice(5).trim();
            if (!raw) return;
            let payload = null;
            try {
              payload = JSON.parse(raw);
            } catch (err) {
              debugLog('[Stream Debug] JSON parse error:', err);
              return;
            }
            if (payload.error) {
              debugLog('[Stream Debug] Payload error:', payload.error);
              renderReply(payload.error);
              isSubmitting = false;
              return;
            }
            if (payload.token) {
              tokenCount++;
              reply += payload.token;
              debugLog('[Stream Debug] Request', requestId, '- Token #' + tokenCount + ', reply length now:', reply.length);
              // Clear textarea on first token
              if (reply.length === payload.token.length) {
                textarea.value = "";
              }
              const safe = (reply || "").replace(/\n/g, "<br>");
              renderReply(`<p class="small mb-0"><strong>Pal:</strong> ${safe}</p>`, true);
            }
          });
        }
        // Speak the complete response after streaming finishes
        const cleanedReply = normalizeChatReply(reply);
        if (cleanedReply !== reply) {
          const safe = cleanedReply.replace(/\n/g, "<br>");
          renderReply(`<p class="small mb-0"><strong>Pal:</strong> ${safe}</p>`, false);
          reply = cleanedReply;
        }
        debugLog('[Voice Debug] Streaming complete. shouldSpeak:', shouldSpeak, 'reply length:', reply?.length, 'speechGuard:', speechGuard, 'isSpeaking:', isSpeaking);
        if (shouldSpeak && reply && !speechGuard && !isSpeaking) {
          speechGuard = true;
          debugLog('[Voice Debug] Calling speakText from streaming path with reply:', reply.substring(0, 50));
          setTimeout(() => {
            debugLog('[Voice Debug] setTimeout executing, isSpeaking:', isSpeaking, 'speechGuard:', speechGuard);
            speakText(reply);
          }, 100);
        } else if (shouldSpeak) {
          debugLog('[Voice Debug] Blocked duplicate voice - speechGuard:', speechGuard, 'isSpeaking:', isSpeaking);
        }
        shouldSpeak = false;
        // Remove streaming marker after completion
        const streamedMsg = output.querySelector(".ai-message-current");
        if (streamedMsg) {
          streamedMsg.classList.remove("ai-message-current");
        }
        isSubmitting = false;
        return;
      }
      let data = {};
      if (contentType.includes("application/json")) {
        data = await res.json();
      }
      const cleanedReply = normalizeChatReply((data && data.reply) || "");
      renderReply(cleanedReply || "[No reply]");
      debugLog('[Voice Debug] Non-streaming response. shouldSpeak:', shouldSpeak, 'speechGuard:', speechGuard);
      if (shouldSpeak && cleanedReply) {
        if (!speechGuard) {
          speechGuard = true;
          debugLog('[Voice Debug] Calling speakText from non-streaming path');
          speakText(cleanedReply);
        } else {
          debugLog('[Voice Debug] speechGuard prevented duplicate call from non-streaming');
        }
        shouldSpeak = false;
      }
      isSubmitting = false;
    } catch (error) {
      renderReply(`[Network issue] ${error.message}`);
      isSubmitting = false;
    }
  });
  if (voiceBtn) {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      const supportsGetUserMedia =
        navigator.mediaDevices &&
        navigator.mediaDevices.getUserMedia;
      if (!supportsGetUserMedia) {
        voiceBtn.disabled = true;
        voiceBtn.innerHTML = "🎤";
        return;
      }
      let recorder = null;
      let recording = false;
      let stream = null;
      let audioContext = null;
      let processor = null;
      let sourceNode = null;
      const samples = [];
      const stopStream = () => {
        if (stream) {
          stream.getTracks().forEach((track) => track.stop());
          stream = null;
        }
        if (processor) {
          processor.disconnect();
          processor = null;
        }
        if (sourceNode) {
          sourceNode.disconnect();
          sourceNode = null;
        }
        if (audioContext) {
          audioContext.close();
          audioContext = null;
        }
      };
      const reset = () => {
        recording = false;
        if (recorder && recorder.state !== "inactive") {
          recorder.stop();
        }
        voiceBtn.innerHTML = voiceBtn.dataset.originalLabel || "🎤";
        voiceBtn.classList.remove("is-listening");
        stopStream();
        if (!textarea.value.trim()) {
          textarea.placeholder = basePrompt;
          renderIdle();
        }
      };
      const encodeWav = (rawSamples, sampleRate) => {
        const buffer = new ArrayBuffer(44 + rawSamples.length * 2);
        const view = new DataView(buffer);
        const writeString = (offset, string) => {
          for (let i = 0; i < string.length; i++) {
            view.setUint8(offset + i, string.charCodeAt(i));
          }
        };
        writeString(0, "RIFF");
        view.setUint32(4, 36 + rawSamples.length * 2, true);
        writeString(8, "WAVE");
        writeString(12, "fmt ");
        view.setUint32(16, 16, true);
        view.setUint16(20, 1, true);
        view.setUint16(22, 1, true);
        view.setUint32(24, sampleRate, true);
        view.setUint32(28, sampleRate * 2, true);
        view.setUint16(32, 2, true);
        view.setUint16(34, 16, true);
        writeString(36, "data");
        view.setUint32(40, rawSamples.length * 2, true);
        let offset = 44;
        for (let i = 0; i < rawSamples.length; i++) {
          const s = Math.max(-1, Math.min(1, rawSamples[i]));
          view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
          offset += 2;
        }
        return new Blob([view], { type: "audio/wav" });
      };
      const startWebAudio = async () => {
        audioContext = new (window.AudioContext || window.webkitAudioContext)();
        sourceNode = audioContext.createMediaStreamSource(stream);
        processor = audioContext.createScriptProcessor(4096, 1, 1);
        processor.onaudioprocess = (event) => {
          const input = event.inputBuffer.getChannelData(0);
          samples.push(new Float32Array(input));
        };
        sourceNode.connect(processor);
        processor.connect(audioContext.destination);
      };
      voiceBtn.addEventListener("click", async () => {
        primeSpeech();
        if (recording) {
          if (recorder) recorder.stop();
          else {
            const flat = samples.reduce((acc, chunk) => acc + chunk.length, 0);
            const merged = new Float32Array(flat);
            let offset = 0;
            samples.forEach((chunk) => {
              merged.set(chunk, offset);
              offset += chunk.length;
            });
            const wav = encodeWav(merged, audioContext ? audioContext.sampleRate : 44100);
            const file = new File([wav], "pal-voice.wav", { type: "audio/wav" });
            submitVoiceFile(file).finally(reset);
          }
          return;
        }
        try {
          stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch (err) {
          renderReply("Mic permission denied. Please allow microphone access.");
          reset();
          return;
        }
        voiceBtn.classList.add("is-listening");
        voiceBtn.dataset.originalLabel = voiceBtn.innerHTML;
        voiceBtn.innerHTML = "⏹️";
        textarea.placeholder = "Recording…";
        renderStatus("Recording… tap again to stop.");
        recording = true;
        if (window.MediaRecorder) {
          recorder = new MediaRecorder(stream);
          const chunks = [];
          recorder.addEventListener("dataavailable", (event) => {
            if (event.data && event.data.size > 0) {
              chunks.push(event.data);
            }
          });
          recorder.addEventListener("stop", async () => {
            const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
            const extension = blob.type.includes("mp4") ? "mp4" : "webm";
            const file = new File([blob], `pal-voice.${extension}`, { type: blob.type });
            submitVoiceFile(file).finally(reset);
          });
          recorder.start();
        } else {
          samples.length = 0;
          startWebAudio();
        }
      });
    } else {
      let recognizer = null;
      let listening = false;
      const setIdleState = () => {
        voiceBtn.classList.remove("is-listening");
        if (!textarea.value.trim()) {
          textarea.placeholder = basePrompt;
          renderIdle();
        }
      };
      voiceBtn.addEventListener("click", () => {
        primeSpeech();
        // Stop voice playback if currently speaking
        if (isSpeaking && window.speechSynthesis.speaking) {
          window.speechSynthesis.cancel();
          isSpeaking = false;
          activeUtterance = null;
          lastSpokenText = ""; // Reset when manually stopped
          if (chatTitle) chatTitle.textContent = baseTitleText; // Restore header title
          return;
        }
        if (listening && recognizer) {
          recognizer.stop();
          return;
        }
        recognizer = new SpeechRecognition();
        recognizer.lang = "en-US";
        listening = true;
        voiceBtn.classList.add("is-listening");
        voiceBtn.dataset.originalLabel = voiceBtn.innerHTML;
        voiceBtn.innerHTML = "⏹️";
        textarea.placeholder = "Pal is listening...";
        renderStatus("Listening… speak your question.");
        recognizer.start();
        recognizer.onresult = (event) => {
          const transcript = event.results[0][0].transcript;
          textarea.value = transcript;
          // Auto-submit with countdown
          let countdown = 2;
          const countdownInterval = setInterval(() => {
            if (countdown > 0) {
              renderStatus(`Sending in ${countdown}...`);
              countdown--;
            } else {
              clearInterval(countdownInterval);
              shouldSpeak = true;
              form.requestSubmit();
            }
          }, 1000);
        };
        const reset = () => {
          listening = false;
          voiceBtn.innerHTML = voiceBtn.dataset.originalLabel || "🎤";
          voiceBtn.classList.remove("is-listening");
          setIdleState();
        };
        recognizer.onerror = reset;
        recognizer.onend = reset;
      });
    }
  }
};

const hydrateDashboardCards = () => {
  // Fast exit on non-dashboard pages to avoid 30 unnecessary DOM queries
  const currentPath = document?.body?.dataset?.path || "";
  if (currentPath !== "/dashboard") {
    const quickCheck = document.querySelector("[data-role='wealth-brief']") || document.querySelector("[data-role='health-tip']");
    if (!quickCheck) return;
  }
  const wealthSummaryEl = document.querySelector("[data-role='wealth-brief']");
  const wealthHeadlineEl = document.querySelector("[data-role='wealth-headline']");
  const wealthWhatEl = document.querySelector("[data-role='wealth-what']");
  const wealthWhyEl = document.querySelector("[data-role='wealth-why']");
  const wealthStepEl = document.querySelector("[data-role='wealth-step']");
  const wealthLearnEl = document.querySelector("[data-role='wealth-learn']");
  const pulseOrientationEl = document.querySelector("[data-role='pulse-orientation']");
  const pulseRegimeEl = document.querySelector("[data-role='pulse-regime']");
  const pulseFocusEl = document.querySelector("[data-role='pulse-focus']");
  const pulseFocusTextEl = document.querySelector("[data-role='pulse-focus-text']");
  const pulseLeadWrapEl = document.querySelector("[data-role='pulse-lead-wrap']");
  const pulseLeadHintEl = document.querySelector("[data-role='pulse-lead-hint']");
  const pulseProcessingEl = document.querySelector("[data-role='pulse-processing']");
  const pulseProcessingTextEl = document.querySelector("[data-role='pulse-processing-text']");
  const pulseRefreshBtn = document.querySelector("[data-role='dashboard-wealth-refresh']");
  const pulseRefreshLabel = document.querySelector("[data-role='dashboard-wealth-refresh-label']");
  const pulseRefreshNote = document.querySelector("[data-role='dashboard-wealth-refresh-note']");
  const pulseListsWrap = document.querySelector("[data-role='pulse-watchlists']");
  const pulseMoreToggleEls = Array.from(document.querySelectorAll("[data-role='pulse-more-toggle']"));
  const pulseScrollEl = document.querySelector("[data-role='market-pulse']");
  const wealthUpdatedEl = document.querySelector("[data-role='dashboard-wealth-updated']");
  const healthTipEl = document.querySelector("[data-role='health-tip']");
  const healthScrollEl = document.querySelector("[data-role='health-scroll']");
  const healthExtraEl = document.querySelector("[data-role='health-extra']");
  const healthStatEl = document.querySelector("[data-role='health-stat']");
  const healthRoutineWrap = document.querySelector("[data-role='health-routine']");
  const healthRoutineList = document.querySelector("[data-role='health-routine-list']");
  const healthTrendWrap = document.querySelector("[data-role='health-trend']");
  const healthTrendTitle = document.querySelector("[data-role='health-trend-title']");
  const healthTrendText = document.querySelector("[data-role='health-trend-text']");
  const healthTrendBonus = document.querySelector("[data-role='health-trend-bonus']");
  const healthTrendColor = document.querySelector("[data-role='health-trend-color']");
  const healthUpdatedEl = document.querySelector("[data-role='dashboard-health-updated']");
  if (!wealthSummaryEl && !wealthHeadlineEl && !healthTipEl) return;

  const DASHBOARD_CACHE_TTL_MS = 60 * 1000;
  const canCache = typeof window !== "undefined" && window.sessionStorage;
  const userKey = document?.body?.dataset?.userKey || "anon";
  const readDashboardCache = (key) => {
    if (!canCache) return null;
    try {
      const raw = sessionStorage.getItem(key);
      if (!raw) return null;
      const payload = JSON.parse(raw);
      if (!payload || typeof payload !== "object") return null;
      if (!payload.timestamp || !payload.data) return null;
      return payload;
    } catch (error) {
      return null;
    }
  };
  const writeDashboardCache = (key, data) => {
    if (!canCache) return;
    try {
      sessionStorage.setItem(key, JSON.stringify({ timestamp: Date.now(), data }));
    } catch (error) {
      // Best effort cache.
    }
  };
  const isFresh = (payload) => Date.now() - payload.timestamp < DASHBOARD_CACHE_TTL_MS;

  const normalizeWatchEntries = (items) =>
    Array.isArray(items)
      ? items
          .map((item) => ({
            ticker: (item?.ticker || "").toUpperCase(),
            reason: item?.reason || "",
          }))
          .filter((item) => item.ticker && item.reason)
      : [];

  const pulseUsesCollapsedMobileLayout = () => window.matchMedia("(max-width: 600px)").matches;

  const syncPulseSectionState = (host, extraCount) => {
    if (!host) return;
    const type = host.dataset.type;
    const listEl = host.querySelector(`[data-role='pulse-list'][data-type='${type}']`);
    const toggleEl = host.querySelector(`[data-role='pulse-more-toggle'][data-type='${type}']`);
    const emptyEl = host.querySelector(`[data-role='pulse-empty'][data-type='${type}']`);
    const hasExtras = extraCount > 0;
    const singleSideLayout = Boolean(host.closest(".pulse-single-side"));
    const useCollapsed = pulseUsesCollapsedMobileLayout() && !singleSideLayout;
    if (!hasExtras) {
      host.dataset.hasMore = "false";
      if (toggleEl) toggleEl.hidden = true;
      if (listEl) listEl.hidden = true;
      if (emptyEl) emptyEl.hidden = emptyEl.textContent.trim() === "";
      host.dataset.expanded = "false";
      return;
    }
    if (!host.dataset.expanded) {
      host.dataset.expanded = useCollapsed ? "false" : "true";
    }
    host.dataset.hasMore = "true";
    if (!useCollapsed) {
      host.dataset.expanded = "true";
      if (toggleEl) toggleEl.hidden = true;
      if (listEl) listEl.hidden = false;
      return;
    }
    if (toggleEl) {
      toggleEl.hidden = false;
      toggleEl.textContent = host.dataset.expanded === "true" ? "Less ↑" : `+${extraCount} more ↓`;
    }
    if (listEl) {
      listEl.hidden = false;
    }
    if (emptyEl) emptyEl.hidden = true;
  };

  const renderWatchSection = (type, items) => {
    const host = document.querySelector(`[data-role='pulse-watch'][data-type='${type}']`);
    const featureEl = document.querySelector(`[data-role='pulse-feature'][data-type='${type}']`);
    const featureTickerEl = featureEl?.querySelector("[data-role='pulse-feature-ticker']");
    const featureReasonEl = featureEl?.querySelector("[data-role='pulse-feature-reason']");
    const listEl = document.querySelector(`[data-role='pulse-list'][data-type='${type}']`);
    const emptyEl = document.querySelector(`[data-role='pulse-empty'][data-type='${type}']`);
    if (!host || !listEl) return false;
    listEl.innerHTML = "";
    const entries = Array.isArray(items)
      ? normalizeWatchEntries(items)
      : [];
    if (!entries.length) {
      if (host) host.hidden = true;
      if (featureEl) featureEl.hidden = true;
      if (emptyEl) {
        emptyEl.textContent = "";
        emptyEl.hidden = true;
      }
      host.dataset.expanded = "false";
      syncPulseSectionState(host, 0);
      return false;
    }
    if (featureEl && featureTickerEl && featureReasonEl) {
      featureTickerEl.textContent = entries[0].ticker;
      featureReasonEl.textContent = sanitizeAiText(entries[0].reason);
      featureEl.hidden = false;
    }
    if (emptyEl) {
      emptyEl.textContent = "";
      emptyEl.hidden = true;
    }
    const extras = entries.slice(1, 3);
    extras.forEach((entry) => {
      const li = document.createElement("li");
      const tickerSpan = document.createElement("span");
      tickerSpan.className = "ticker";
      tickerSpan.textContent = entry.ticker;
      const reasonSpan = document.createElement("span");
      reasonSpan.className = "reason text-muted";
      reasonSpan.textContent = sanitizeAiText(entry.reason);
      li.appendChild(tickerSpan);
      li.appendChild(reasonSpan);
      listEl.appendChild(li);
    });
    if (host) host.hidden = false;
    syncPulseSectionState(host, extras.length);
    return true;
  };

  const renderWatchPlaceholder = (type, message) => {
    const host = document.querySelector(`[data-role='pulse-watch'][data-type='${type}']`);
    const featureEl = document.querySelector(`[data-role='pulse-feature'][data-type='${type}']`);
    const listEl = document.querySelector(`[data-role='pulse-list'][data-type='${type}']`);
    const emptyEl = document.querySelector(`[data-role='pulse-empty'][data-type='${type}']`);
    if (!host || !emptyEl || !listEl) return false;
    host.hidden = false;
    host.dataset.expanded = "false";
    if (featureEl) featureEl.hidden = true;
    listEl.innerHTML = "";
    listEl.hidden = true;
    emptyEl.textContent = message;
    emptyEl.hidden = false;
    syncPulseSectionState(host, 0);
    return true;
  };

  const updatePulseScrollState = () => {
    if (!pulseScrollEl) return;
    const scrollable = pulseScrollEl.scrollHeight - 2 > pulseScrollEl.clientHeight;
    pulseScrollEl.dataset.scrollable = scrollable ? "true" : "false";
    if (!scrollable) {
      pulseScrollEl.dataset.scrollEnd = "true";
      return;
    }
    const atBottom = pulseScrollEl.scrollTop + pulseScrollEl.clientHeight >= pulseScrollEl.scrollHeight - 4;
    pulseScrollEl.dataset.scrollEnd = atBottom ? "true" : "false";
  };

  const updatePulseLeadExpansionState = () => {
    if (!wealthSummaryEl || !pulseLeadWrapEl || !pulseLeadHintEl) return;
    const fullText = sanitizeAiText(wealthSummaryEl.dataset.fullText || "");
    const hasContent = Boolean(fullText);
    const isExpanded = pulseLeadWrapEl.dataset.expanded === "true";
    const isOverflowing = hasContent && wealthSummaryEl.scrollHeight > wealthSummaryEl.clientHeight + 2;
    const isExpandable = hasContent && (isOverflowing || isExpanded);
    pulseLeadWrapEl.dataset.expandable = isExpandable ? "true" : "false";
    if (!isExpandable) {
      pulseLeadWrapEl.dataset.expanded = "false";
      pulseLeadHintEl.hidden = true;
      pulseLeadHintEl.textContent = "more ↓";
      return;
    }
    pulseLeadHintEl.hidden = false;
    pulseLeadHintEl.textContent = isExpanded ? "Less ↑" : "more ↓";
  };

  const splitSummary = (text) => {
    let raw = (text || "").trim().replace(/^"+|"+$/g, "");
    raw = raw.replace(/^\s*"?pulse"?\s*:\s*/i, "");
    if (raw.startsWith("{") || raw.startsWith("[")) {
      try {
        const parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object" && parsed.pulse) {
          raw = String(parsed.pulse || "").trim();
        }
      } catch (error) {
        // Keep raw when JSON parsing fails.
      }
    }
    raw = raw.replace(/\[\d+\]/g, "");
    raw = sanitizeAiText(raw);
    if (!raw) return { lead: "", leadFull: "", full: "" };
    const replacements = [
      { token: "__US__", value: "U.S." },
      { token: "__UK__", value: "U.K." },
      { token: "__EU__", value: "E.U." },
      { token: "__EG__", value: "e.g." },
      { token: "__IE__", value: "i.e." },
      { token: "__AM_LOWER_DOT__", value: "a.m." },
      { token: "__PM_LOWER_DOT__", value: "p.m." },
      { token: "__AM_UPPER_DOT__", value: "A.M." },
      { token: "__PM_UPPER_DOT__", value: "P.M." },
      { token: "__AM_LOWER__", value: "a.m" },
      { token: "__PM_LOWER__", value: "p.m" },
      { token: "__AM_UPPER__", value: "A.M" },
      { token: "__PM_UPPER__", value: "P.M" },
      { token: "__DR__", value: "Dr." },
      { token: "__MR__", value: "Mr." },
      { token: "__MS__", value: "Ms." },
      { token: "__MRS__", value: "Mrs." },
      { token: "__SP__", value: "S&P." },
      { token: "__JAN__", value: "Jan." },
      { token: "__FEB__", value: "Feb." },
      { token: "__MAR__", value: "Mar." },
      { token: "__APR__", value: "Apr." },
      { token: "__JUN__", value: "Jun." },
      { token: "__JUL__", value: "Jul." },
      { token: "__AUG__", value: "Aug." },
      { token: "__SEP__", value: "Sep." },
      { token: "__SEPT__", value: "Sept." },
      { token: "__OCT__", value: "Oct." },
      { token: "__NOV__", value: "Nov." },
      { token: "__DEC__", value: "Dec." },
    ];
    let safeRaw = raw.replace(/(\d)\.(\d)/g, "$1__DECIMAL__$2");
    replacements.forEach(({ token, value }) => {
      safeRaw = safeRaw.replace(new RegExp(value.replace(/\./g, "\\."), "g"), token);
    });
    const parts = safeRaw.match(/[^.!?]+[.!?]+|[^.!?]+$/g) || [safeRaw];
    const restore = (value) =>
      replacements
        .reduce((acc, { token, value }) => acc.replace(new RegExp(token, "g"), value), value)
        .replace(/__DECIMAL__/g, ".");
    const clampLine = (value) => {
      const max = 155;
      if (value.length <= max) return value;
      const trimmed = value.slice(0, max);
      const lastSpace = trimmed.lastIndexOf(" ");
      return `${trimmed.slice(0, Math.max(lastSpace, max - 1)).trim()}…`;
    };
    const full = restore(parts.map((p) => p.trim()).join(" "));
    if (parts.length === 1) {
      return { lead: clampLine(full), leadFull: full, full };
    }
    const leadRaw = parts
      .slice(0, 2)
      .map((part) => part.trim())
      .filter(Boolean)
      .join(" ");
    const leadRestored = restore(leadRaw);
    return {
      lead: clampLine(leadRestored),
      leadFull: leadRestored,
      full,
    };
  };

  const derivePulseRegime = (value, summary, longs, shorts) => {
    const explicit = sanitizeAiText(value || "");
    if (explicit) return explicit;
    const lowered = (summary || "").toLowerCase();
    if (!lowered || lowered.includes("markets are currently closed") || lowered.includes("extended hours")) return "";
    if (longs.length && shorts.length) return "Rotation";
    if (/(oil|strait|hormuz|tariff|geopolit|inflation|yield|rates)/.test(lowered)) {
      return shorts.length ? "Defensive" : "Fragile";
    }
    if (/(fed|cpi|ppi|nfp|jobs|payroll|earnings|guidance)/.test(lowered)) return "Event-driven";
    if (longs.length >= 2) return "Broadening";
    if (shorts.length >= 2) return "Risk-off";
    if (longs.length === 1 || shorts.length === 1) return "Narrow";
    return "";
  };

  const derivePulseRegimeTone = (regime) => {
    const normalized = (regime || "").toString().trim().toLowerCase();
    if (!normalized) return "";
    if (/(risk-on|broadening)/.test(normalized)) return "supportive";
    if (/(rotation|event-driven|narrow)/.test(normalized)) return "balanced";
    if (/fragile/.test(normalized)) return "cautious";
    if (/(risk-off|defensive)/.test(normalized)) return "defensive";
    return "balanced";
  };

  const derivePulseEdgeBucket = (summary, longs, shorts, regime) => {
    const normalized = (regime || "").toString().trim().toLowerCase();
    if (/(risk-off|defensive|fragile)/.test(normalized)) return "riskoff";
    if (/(event-driven|rotation|narrow)/.test(normalized)) return "chop";
    if (/(risk-on|broadening)/.test(normalized)) return "trend";
    const lowered = (summary || "").toLowerCase();
    if (longs.length && shorts.length) return "chop";
    if (longs.length >= 2 && !shorts.length && /(surge|breakout|rally|jump|stronger)/.test(lowered)) return "breakout";
    if (longs.length && !shorts.length) return "trend";
    if (shorts.length) return "riskoff";
    return "chop";
  };

  const derivePulseMarketEdge = (value, summary, longs, shorts, regime) => {
    const explicit = sanitizeAiText(value || "");
    const summarySanitized = sanitizeAiText(summary || "");
    const explicitWordCount = explicit ? explicit.split(/\s+/).filter(Boolean).length : 0;
    if (
      explicit &&
      explicitWordCount >= 10 &&
      explicitWordCount <= 16 &&
      (explicit.match(/[.!?]/g) || []).length <= 1 &&
      !/\b(should|consider|buy|sell|add|avoid|expect|likely|could|may)\b/i.test(explicit) &&
      !/\b(monitor closely|keep an eye on)\b/i.test(explicit) &&
      /\b(watch|wait for)\b/i.test(explicit) &&
      summarySanitized &&
      explicit.toLowerCase() !== summarySanitized.toLowerCase()
    ) {
      return explicit;
    }
    const lowered = (summary || "").toLowerCase();
    if (!lowered || lowered.includes("markets are currently closed") || lowered.includes("extended hours")) return "";
    const bucket = derivePulseEdgeBucket(summary, longs, shorts, regime);
    if (bucket === "breakout") {
      return "Breakout pressure is building - watch for follow-through beyond the first leaders.";
    }
    if (bucket === "trend") {
      if (/(oil|strait|hormuz|energy)/.test(lowered)) {
        return "Energy leadership is holding - watch whether strength broadens beyond the current winners.";
      }
      if (/(fed|cpi|ppi|inflation|yield|rates)/.test(lowered)) {
        return "Trend support is holding - watch whether rate pressure keeps leadership unusually narrow.";
      }
      return "Trend support is holding - watch whether leadership broadens beyond the current winners.";
    }
    if (bucket === "riskoff") {
      if (/(oil|strait|hormuz|energy)/.test(lowered)) {
        return "Defensive rotation is building - watch whether energy leadership can offset broader pressure.";
      }
      if (/(fed|cpi|ppi|inflation|yield|rates)/.test(lowered)) {
        return "Defensive rotation is building - watch whether rate-sensitive weakness spreads beyond obvious laggards.";
      }
      return "Defensive rotation is building - watch whether downside pressure spreads beyond the obvious laggards.";
    }
    if (/(deadline|ceasefire|talks|truce|tariff|headline)/.test(lowered)) {
      return "Headline-driven chop - watch reaction to the next policy headline.";
    }
    if (/(oil|strait|hormuz|energy)/.test(lowered)) {
      return "Headline-driven chop - watch whether energy leadership can outlast the next policy swing.";
    }
    if (/(fed|cpi|ppi|inflation|yield|rates)/.test(lowered)) {
      return "Rates-driven chop persists - watch whether buyers keep stepping in after each headline swing.";
    }
    if (/(jobs|payroll|labor|nfp)/.test(lowered)) {
      return "Macro-driven chop persists - watch whether cyclicals firm or defensives retake control.";
    }
    if (/(earnings|guidance)/.test(lowered)) {
      return "Headline-driven chop - watch whether leadership broadens beyond the first winners.";
    }
    if (longs.length && shorts.length) {
      return "Headline-driven chop - watch whether weakness spreads or leadership finally broadens.";
    }
    if (longs.length) {
      return "Trend support is holding - watch whether today's winners pull in broader participation.";
    }
    if (shorts.length) {
      return "Defensive rotation is building - watch whether pressure spreads beyond the current laggards.";
    }
    return "";
  };

  let processingOverride = null;
  let lastWealthPayload = null;
  const renderMarketPulse = (payload, updatedAt) => {
    if (!wealthSummaryEl && !wealthHeadlineEl) return;
    lastWealthPayload = payload || lastWealthPayload;
    const summary = (payload && payload.summary) || "";
    const trimmedSummary = summary.trim();
    const minReadyLength = 60;
    const isJsonish =
      trimmedSummary.startsWith("{") ||
      trimmedSummary.startsWith("[") ||
      /^"?pulse"?\s*:/i.test(trimmedSummary);
    const lowered = trimmedSummary.toLowerCase();
    const isOperationalMessage =
      lowered.includes("closed") ||
      lowered.includes("extended hours") ||
      lowered.includes("updating now") ||
      lowered.includes("most recent session") ||
      lowered.includes("no dominant market driver");
    const isTooShort = !isOperationalMessage && trimmedSummary.length < minReadyLength;
    const isProcessing = isJsonish || isTooShort;
    const processingText = processingOverride || "Processing latest financials…";
    const showProcessing = Boolean(processingOverride) || isProcessing;
    const { lead, leadFull, full } = splitSummary(summary);
    const longEntries = normalizeWatchEntries(payload?.long_watch || []);
    const shortEntries = normalizeWatchEntries(payload?.short_watch || []);
    const regime = derivePulseRegime(payload?.regime, summary, longEntries, shortEntries);
    const marketEdge = derivePulseMarketEdge(payload?.market_edge, summary, longEntries, shortEntries, regime);
    if (pulseProcessingEl) {
      pulseProcessingEl.hidden = !showProcessing;
    }
    if (pulseProcessingTextEl) {
      pulseProcessingTextEl.textContent = processingText;
    }
    if (pulseRefreshNote) {
      pulseRefreshNote.classList.toggle("d-none", processingOverride !== "Market data is temporarily delayed. Pal will update shortly.");
    }
    if (pulseRefreshBtn) {
      pulseRefreshBtn.classList.toggle("d-none", processingOverride === "Market data is temporarily delayed. Pal will update shortly.");
    }
    if (pulseScrollEl) {
      pulseScrollEl.classList.toggle("is-processing", isProcessing);
      pulseScrollEl.classList.toggle("is-jsonish", isProcessing && isJsonish);
    }
    if (pulseOrientationEl) {
      pulseOrientationEl.hidden = !regime;
    }
    if (pulseRegimeEl) {
      pulseRegimeEl.textContent = regime;
      pulseRegimeEl.hidden = !regime;
      if (regime) {
        pulseRegimeEl.dataset.tone = derivePulseRegimeTone(regime);
      } else {
        delete pulseRegimeEl.dataset.tone;
      }
    }
    if (pulseFocusEl) {
      if (pulseFocusTextEl) {
        pulseFocusTextEl.textContent = marketEdge || "";
      } else {
        pulseFocusEl.textContent = marketEdge ? `Market Edge: ${marketEdge}` : "";
      }
      pulseFocusEl.hidden = !marketEdge;
    }
    if (wealthHeadlineEl) {
      const fallback = wealthHeadlineEl.dataset.fallback || "Building your Wealth Snapshot…";
      wealthHeadlineEl.textContent = lead || (payload && payload.headline) || fallback;
      [wealthWhatEl, wealthWhyEl, wealthStepEl, wealthLearnEl].forEach((el) => {
        if (!el) return;
        el.textContent = "";
        el.classList.add("d-none");
      });
    } else if (wealthSummaryEl) {
      const fallback = wealthSummaryEl.dataset.fallback || "Priming Pal’s market pulse…";
      const topSummary = full || leadFull || lead || fallback;
      wealthSummaryEl.textContent = topSummary;
      wealthSummaryEl.dataset.fullText = topSummary;
      if (pulseLeadWrapEl) {
        pulseLeadWrapEl.dataset.expanded = "false";
      }
    }
    if (wealthUpdatedEl && updatedAt) {
      wealthUpdatedEl.textContent = `Updated ${updatedAt}`;
    }
    if (wealthHeadlineEl) {
      if (pulseListsWrap) pulseListsWrap.hidden = true;
      requestAnimationFrame(() => updatePulseScrollState());
      return;
    }
    const hasLong = renderWatchSection("long", longEntries);
    const hasShort = renderWatchSection("short", shortEntries);
    const hasLongPlaceholder = !hasLong && hasShort
      ? renderWatchPlaceholder("long", "No clear strength pocket yet - upside is not concentrated.")
      : false;
    const hasShortPlaceholder = !hasShort && hasLong
      ? renderWatchPlaceholder("short", "Pressure is diffuse - no single pocket is dominating downside yet.")
      : false;
    const showLongBlock = hasLong || hasLongPlaceholder;
    const showShortBlock = hasShort || hasShortPlaceholder;
    if (pulseListsWrap) {
      pulseListsWrap.hidden = !(showLongBlock || showShortBlock);
      pulseListsWrap.classList.toggle("pulse-single-side", Boolean(showLongBlock) !== Boolean(showShortBlock));
    }
    if (pulseScrollEl) {
      pulseScrollEl.classList.toggle("pulse-compact", !(showLongBlock || showShortBlock));
    }
    requestAnimationFrame(() => {
      updatePulseLeadExpansionState();
      updatePulseScrollState();
    });
  };

  let pulseScrollTimer = null;
  if (pulseScrollEl) {
    const handlePulseScroll = () => {
      if (!pulseScrollEl) return;
      pulseScrollEl.dataset.interacting = "true";
      if (pulseScrollTimer) clearTimeout(pulseScrollTimer);
      pulseScrollTimer = setTimeout(() => {
        if (pulseScrollEl) {
          pulseScrollEl.dataset.interacting = "false";
        }
      }, 400);
      updatePulseScrollState();
    };
    pulseScrollEl.addEventListener("scroll", handlePulseScroll);
    window.addEventListener("resize", () => {
      updatePulseLeadExpansionState();
      updatePulseScrollState();
    });
  }

  if (pulseLeadWrapEl && wealthSummaryEl) {
    pulseLeadWrapEl.addEventListener("click", () => {
      if (pulseLeadWrapEl.dataset.expandable !== "true") return;
      pulseLeadWrapEl.dataset.expanded = pulseLeadWrapEl.dataset.expanded === "true" ? "false" : "true";
      requestAnimationFrame(() => {
        updatePulseLeadExpansionState();
        updatePulseScrollState();
      });
    });
  }

  pulseMoreToggleEls.forEach((button) => {
    let lastTouchEndAt = 0;
    button.addEventListener(
      "touchend",
      (event) => {
        const now = Date.now();
        if (now - lastTouchEndAt < 320) {
          event.preventDefault();
        }
        lastTouchEndAt = now;
      },
      { passive: false }
    );
    button.addEventListener("click", () => {
      const type = button.dataset.type;
      const host = document.querySelector(`[data-role='pulse-watch'][data-type='${type}']`);
      if (!host) return;
      host.dataset.expanded = host.dataset.expanded === "true" ? "false" : "true";
      const extraCount = host.querySelectorAll(`[data-role='pulse-list'][data-type='${type}'] li`).length;
      syncPulseSectionState(host, extraCount);
      requestAnimationFrame(() => {
        updatePulseLeadExpansionState();
        updatePulseScrollState();
      });
    });
  });

  window.addEventListener("resize", () => {
    ["long", "short"].forEach((type) => {
      const host = document.querySelector(`[data-role='pulse-watch'][data-type='${type}']`);
      if (!host) return;
      const extraCount = host.querySelectorAll(`[data-role='pulse-list'][data-type='${type}'] li`).length;
      syncPulseSectionState(host, extraCount);
    });
    updatePulseLeadExpansionState();
    updatePulseScrollState();
  });

  const updateHealthScrollState = () => {
    if (!healthScrollEl) return;
    const scrollable = healthScrollEl.scrollHeight - 2 > healthScrollEl.clientHeight;
    healthScrollEl.dataset.scrollable = scrollable ? "true" : "false";
    if (!scrollable) {
      healthScrollEl.dataset.scrollEnd = "true";
      return;
    }
    const atBottom = healthScrollEl.scrollTop + healthScrollEl.clientHeight >= healthScrollEl.scrollHeight - 4;
    healthScrollEl.dataset.scrollEnd = atBottom ? "true" : "false";
  };

  let healthScrollTimer = null;
  if (healthScrollEl) {
    const handleHealthScroll = () => {
      if (!healthScrollEl) return;
      healthScrollEl.dataset.interacting = "true";
      if (healthScrollTimer) clearTimeout(healthScrollTimer);
      healthScrollTimer = setTimeout(() => {
        if (healthScrollEl) {
          healthScrollEl.dataset.interacting = "false";
        }
      }, 400);
      updateHealthScrollState();
    };
    healthScrollEl.addEventListener("scroll", handleHealthScroll);
    window.addEventListener("resize", () => updateHealthScrollState());
  }

  const renderHealthBrief = (payload, updatedAt) => {
    if (!healthTipEl) return;
    const fallback = healthTipEl.dataset.fallback || "Loading your momentum cue…";
    const tip = (payload && payload.tip) || fallback;
    healthTipEl.textContent = tip;
    if (healthUpdatedEl && updatedAt) {
      healthUpdatedEl.textContent = `Updated ${updatedAt}`;
    }
    if (healthExtraEl) {
      const extra = (payload && payload.extra) || "";
      if (extra) {
        healthExtraEl.hidden = false;
        healthExtraEl.textContent = extra;
      } else {
        healthExtraEl.hidden = true;
      }
    }
    if (healthTrendWrap) {
      const trend = payload?.trend;
      const title = (trend && trend.title) || "";
      const copy = (trend && trend.insight) || "";
      const bonus = (trend && trend.bonus) || "";
      const color = (trend && trend.color) || "";
      if (title || copy || bonus || color) {
        healthTrendWrap.hidden = false;
        if (healthTrendTitle) healthTrendTitle.textContent = title;
        if (healthTrendText) healthTrendText.textContent = copy;
        if (healthTrendBonus) {
          if (bonus) {
            healthTrendBonus.hidden = false;
            healthTrendBonus.textContent = bonus;
          } else {
            healthTrendBonus.hidden = true;
          }
        }
        if (healthTrendColor) {
          if (color) {
            healthTrendColor.hidden = false;
            healthTrendColor.textContent = color;
          } else {
            healthTrendColor.hidden = true;
          }
        }
      } else {
        healthTrendWrap.hidden = true;
      }
    }
    if (healthStatEl) {
      const stat = (payload && payload.stat) || "";
      if (stat) {
        healthStatEl.hidden = false;
        healthStatEl.textContent = stat;
      } else {
        healthStatEl.hidden = true;
      }
    }
    if (healthRoutineWrap && healthRoutineList) {
      const routine = Array.isArray(payload?.routine) ? payload.routine.filter((item) => item) : [];
      if (routine.length) {
        healthRoutineWrap.hidden = false;
        healthRoutineList.innerHTML = "";
        routine.slice(0, 3).forEach((item) => {
          const li = document.createElement("li");
          li.textContent = item;
          healthRoutineList.appendChild(li);
        });
      } else {
        healthRoutineWrap.hidden = true;
        healthRoutineList.innerHTML = "";
      }
    }
    requestAnimationFrame(() => updateHealthScrollState());
  };

  const needsWealth = Boolean(wealthSummaryEl || wealthHeadlineEl);
  const needsHealth = Boolean(healthTipEl);

  const renderWealthPayload = (data) => {
    if (!needsWealth) return;
    renderMarketPulse(data?.wealth_brief || null, data?.wealth_updated_at || data?.updated_at);
  };

  const renderCombined = (data) => {
    if (needsWealth) {
      renderWealthPayload(data);
    }
    if (needsHealth) {
      renderHealthBrief(data.health_brief || null, data.health_updated_at || data.updated_at);
    }
  };

  if (pulseRefreshBtn) {
    pulseRefreshBtn.addEventListener("click", async () => {
      if (pulseRefreshBtn.classList.contains("is-loading")) return;
      processingOverride = "Processing latest financials…";
      pulseRefreshBtn.classList.add("is-loading");
      pulseRefreshBtn.disabled = true;
      if (pulseRefreshLabel) {
        pulseRefreshLabel.textContent = "Refreshing...";
      }
      if (lastWealthPayload) {
        renderMarketPulse(lastWealthPayload);
      }
      try {
        const data = await fetchJSON("/dashboard/cards/wealth");
        processingOverride = null;
        renderWealthPayload(data);
        const cacheKey = `dashboard:${userKey}:wealth`;
        writeDashboardCache(cacheKey, data);
      } catch (error) {
        processingOverride = "Market data is temporarily delayed. Pal will update shortly.";
        if (lastWealthPayload) {
          renderMarketPulse(lastWealthPayload);
        }
        if (pulseRefreshBtn) {
          pulseRefreshBtn.classList.add("d-none");
        }
        if (pulseRefreshNote) {
          pulseRefreshNote.classList.remove("d-none");
        }
      } finally {
        pulseRefreshBtn.classList.remove("is-loading");
        pulseRefreshBtn.disabled = false;
        if (pulseRefreshLabel) {
          pulseRefreshLabel.textContent = "Refresh";
        }
      }
    });
  }

  if (needsWealth && needsHealth) {
    const cacheKey = `dashboard:${userKey}:cards`;
    const cached = readDashboardCache(cacheKey);
    if (cached) {
      renderCombined(cached.data);
      if (isFresh(cached)) {
        return;
      }
    }
    fetchJSON("/dashboard/cards")
      .then((data) => {
        // If wealth is still processing, don't overwrite the server-rendered
        // content with a transient loading state.
        if (data.wealth_processing) {
          if (needsHealth) renderHealthBrief(data.health_brief || null, data.health_updated_at || data.updated_at);
        } else {
          renderCombined(data);
        }
        writeDashboardCache(cacheKey, data);
        if (data.wealth_processing) {
          const wealthRetry = (attempt) => {
            fetchJSON("/dashboard/cards/wealth")
              .then((retryData) => {
                if (!retryData.wealth_processing) {
                  renderWealthPayload(retryData);
                  writeDashboardCache(cacheKey, Object.assign({}, data, {
                    wealth_brief: retryData.wealth_brief,
                    wealth_updated_at: retryData.wealth_updated_at,
                  }));
                } else if (attempt < 2) {
                  setTimeout(() => wealthRetry(attempt + 1), 4000);
                }
              })
              .catch(() => {});
          };
          setTimeout(() => wealthRetry(1), 4000);
        }
      })
      .catch((error) => {
        if (!cached) {
          renderMarketPulse({ summary: `[Dashboard delay] ${error.message}` });
          renderHealthBrief({ tip: `[Dashboard delay] ${error.message}` });
        }
      });
    return;
  }

  if (needsWealth) {
    const cacheKey = `dashboard:${userKey}:wealth`;
    const cached = readDashboardCache(cacheKey);
    if (cached) {
      renderWealthPayload(cached.data);
      if (isFresh(cached)) {
        return;
      }
    }
    fetchJSON("/dashboard/cards/wealth")
      .then((data) => {
        // If wealth is still processing, keep the server-rendered content.
        if (!data.wealth_processing) {
          renderWealthPayload(data);
        }
        writeDashboardCache(cacheKey, data);
        if (data.wealth_processing) {
          const wealthRetry = (attempt) => {
            fetchJSON("/dashboard/cards/wealth")
              .then((retryData) => {
                if (!retryData.wealth_processing) {
                  renderWealthPayload(retryData);
                  writeDashboardCache(cacheKey, retryData);
                } else if (attempt < 2) {
                  setTimeout(() => wealthRetry(attempt + 1), 4000);
                }
              })
              .catch(() => {});
          };
          setTimeout(() => wealthRetry(1), 4000);
        }
      })
      .catch((error) => {
        if (!cached) {
          renderMarketPulse({ summary: `[Dashboard delay] ${error.message}` });
        }
      });
  }

  if (needsHealth) {
    const cacheKey = `dashboard:${userKey}:health`;
    const cached = readDashboardCache(cacheKey);
    if (cached) {
      renderHealthBrief(cached.data.health_brief || null, cached.data.health_updated_at || cached.data.updated_at);
      if (isFresh(cached)) {
        return;
      }
    }
    fetchJSON("/dashboard/cards/health")
      .then((data) => {
        renderHealthBrief(data.health_brief || null, data.health_updated_at || data.updated_at);
        writeDashboardCache(cacheKey, data);
      })
      .catch((error) => {
        if (!cached) {
          renderHealthBrief({ tip: `[Dashboard delay] ${error.message}` });
        }
      });
  }
};

const hydrateMindReset = () => {
  const mindPanel = document.querySelector("[data-role='mind-panel']");
  const mindToggle = document.querySelector("[data-role='mind-toggle']");
  const effectButtons = document.querySelectorAll("[data-role='mind-effect']");
  const timeButtons = document.querySelectorAll("[data-role='mind-time']");
  const content = document.querySelector("[data-role='mind-content']");
  const collapsedTitle = document.querySelector("[data-role='mind-collapsed-title']");
  const collapsedSubtitle = document.querySelector("[data-role='mind-collapsed-subtitle']");

  if (!mindPanel || !mindToggle || !content) return;

  let currentEffect = "CALM";
  let currentTime = "2 minutes";
  const userKey = document?.body?.dataset?.userKey || "anon";
  const mindCacheTtlMs = getSectionCacheTtlMs(mindPanel);
  const readMindCache = (key) => {
    if (!key || typeof window === "undefined" || !window.sessionStorage) return null;
    try {
      const raw = sessionStorage.getItem(key);
      if (!raw) return null;
      const payload = JSON.parse(raw);
      if (!payload || typeof payload !== "object") return null;
      if (!payload.data || !payload.timestamp) return null;
      if (mindCacheTtlMs <= 0) {
        sessionStorage.removeItem(key);
        return null;
      }
      if (Date.now() - payload.timestamp > mindCacheTtlMs) {
        sessionStorage.removeItem(key);
        return null;
      }
      return payload.data;
    } catch (error) {
      return null;
    }
  };
  const writeMindCache = (key, data) => {
    if (!key || typeof window === "undefined" || !window.sessionStorage) return;
    try {
      sessionStorage.setItem(key, JSON.stringify({ data, timestamp: Date.now() }));
    } catch (error) {
      // Best effort; ignore quota errors in private browsing.
    }
  };
  const mindCacheKey = () => `mind-reset:${userKey}:${currentEffect}:${currentTime}`;

  const buildEndpoint = (params) => {
    const url = new URL("/health/ai/mind_reset", window.location.origin);
    Object.entries(params || {}).forEach(([key, value]) => {
      if (value === undefined || value === null || value === "") return;
      url.searchParams.set(key, value);
    });
    return url.toString();
  };

  const setLoading = (state) => {
    mindPanel.classList.toggle("is-loading", state);
  };

  const syncMindHeader = () => {
    const copy = getMindHeaderCopy(currentEffect, currentTime);
    if (collapsedTitle) collapsedTitle.textContent = copy.title;
    if (collapsedSubtitle) collapsedSubtitle.textContent = copy.subtitle;
  };

  const setGenerating = () => {
    syncMindHeader();
    content.innerHTML = `
      <div class="pal-chat-spinner">
        <span class="refresh-logo" aria-hidden="true"></span>
        <span class="microcopy">Pal is helping you reset your state...</span>
      </div>
    `;
  };

  const setActiveButton = (nodes, value) => {
    nodes.forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.value === value);
    });
  };

  const renderMindReset = (payload, options = {}) => {
    if (!payload) return;
    const shouldScroll = options.scroll !== false;
    const expanded = payload.expanded || {};
    syncMindHeader();
    content.innerHTML = "";
    const messageBlock = renderPalMessageBlock({
      eyebrow: "⚡ Mind Reset",
      headline: payload.hook || "",
      support: payload.bridge || "",
    });
    if (messageBlock) {
      content.insertAdjacentHTML("beforeend", messageBlock);
    }
    const meta = document.createElement("p");
    meta.className = "microcopy text-muted mb-2";
    const effectLabel = currentEffect.charAt(0) + currentEffect.slice(1).toLowerCase();
    const timeLabel = compactMinutesLabel(currentTime);
    meta.textContent = `${effectLabel} • ${timeLabel}`;
    const list = document.createElement("ol");
    list.className = "microcopy mb-2";
    const steps = Array.isArray(expanded.steps) ? expanded.steps : [];
    steps.forEach((step) => {
      const li = document.createElement("li");
      const stepTitle = step.title ? `${step.title}` : "Step";
      const stepTime = step.time ? ` (${step.time})` : "";
      const instruction = step.instruction ? ` — ${step.instruction}` : "";
      li.textContent = `${stepTitle}${stepTime}${instruction}`;
      list.appendChild(li);
    });
    const optional = expanded.optional_step || {};
    const optionalLine = document.createElement("p");
    optionalLine.className = "microcopy text-muted mb-0";
    if (optional.title || optional.instruction) {
      const optionalTime = optional.time ? ` (${optional.time})` : "";
      optionalLine.textContent = `Optional: ${optional.title || "Extra"}${optionalTime} — ${optional.instruction || ""}`.trim();
    } else {
      optionalLine.textContent = "";
    }
    content.appendChild(meta);
    if (list.children.length) {
      content.appendChild(list);
    }
    if (optionalLine.textContent) {
      content.appendChild(optionalLine);
    }
    if (shouldScroll) {
      const scrollTarget = content.querySelector(".pal-message-block") || content;
      queueScrollIntoView(scrollTarget, 20);
    }
  };

  const showError = () => {
    content.innerHTML = `<span class="microcopy">Pal is unable to reach an external service at this time.</span>`;
  };

  let mindController = null;

  const loadMindReset = async (options = {}) => {
    const shouldScroll = options.scroll !== false;
    const cached = readMindCache(mindCacheKey());
    if (cached) {
      renderMindReset(cached, { scroll: shouldScroll });
      return;
    }
    setLoading(true);
    setGenerating();
    if (mindController) {
      mindController.abort();
    }
    const controller = new AbortController();
    mindController = controller;
    try {
      const data = await fetchJSON(
        buildEndpoint({ desired_effect: currentEffect, total_time: currentTime }),
        { signal: controller.signal }
      );
      if (mindController !== controller) return;
      if (data.error) {
        showError();
        return;
      }
      writeMindCache(mindCacheKey(), data);
      renderMindReset(data, { scroll: shouldScroll });
    } catch (error) {
      if (error.name === "AbortError") return;
      showError();
    } finally {
      if (mindController === controller) {
        setLoading(false);
      }
    }
  };

  if (mindToggle) {
    bindPanelToggle(mindToggle, mindPanel, "Show", "Hide", { scrollOnExpand: false });
    mindToggle.addEventListener("click", () => {
      if (!mindPanel.classList.contains("collapsed")) {
        loadMindReset({ scroll: false });
      }
    });
  }

  effectButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      currentEffect = btn.dataset.value || "CALM";
      setActiveButton(effectButtons, currentEffect);
      syncMindHeader();
      loadMindReset({ scroll: false });
    });
  });

  timeButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      currentTime = btn.dataset.value || "2 minutes";
      setActiveButton(timeButtons, currentTime);
      syncMindHeader();
      loadMindReset({ scroll: false });
    });
  });

  setActiveButton(effectButtons, currentEffect);
  setActiveButton(timeButtons, currentTime);
  syncMindHeader();
};

const warmDashboardCards = () => {
  const body = document.body;
  if (!body || body.dataset.authenticated !== "true") return;
  if (body.dataset.path === "/dashboard") return;
  if (!window.sessionStorage) return;
  try {
    const userKey = body.dataset.userKey || "anon";
    const key = `dashboardWarm:${userKey}:v1`;
    if (sessionStorage.getItem(key)) return;
    sessionStorage.setItem(key, "1");
    const headers = { "X-Requested-With": "XMLHttpRequest" };
    fetch("/dashboard/cards", { headers, credentials: "same-origin" }).catch(() => {});
  } catch (error) {
    // Best effort: skip warming in restricted storage modes.
  }
};

const initEventRsvp = () => {
  const buttons = document.querySelectorAll("[data-role='event-rsvp']");
  if (!buttons.length) return;
  buttons.forEach((btn) => {
    if (btn.dataset.rsvpInit === "true") return;
    btn.dataset.rsvpInit = "true";
    btn.addEventListener("click", async () => {
      const eventId = btn.dataset.eventId;
      const status = btn.dataset.status;
      if (!eventId || !status) return;
      const original = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Saving...";
      try {
        const res = await fetch(`/api/events/${eventId}/rsvp`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify({ status }),
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data.error || "RSVP failed");
        }
        const goingEl = document.querySelector(`[data-role='event-going-count'][data-event-id='${eventId}']`);
        const interestedEl = document.querySelector(`[data-role='event-interested-count'][data-event-id='${eventId}']`);
        const statusEl = document.querySelector(`[data-role='event-rsvp-status'][data-event-id='${eventId}']`);
        if (goingEl && typeof data.going_count === "number") goingEl.textContent = data.going_count;
        if (interestedEl && typeof data.interested_count === "number") interestedEl.textContent = data.interested_count;
        if (statusEl) statusEl.textContent = data.status ? `You marked: ${data.status}` : "";
      } catch (error) {
        console.warn("RSVP failed", error);
      } finally {
        btn.disabled = false;
        btn.textContent = original;
      }
    });
  });
};

const initEventShare = () => {
  const buttons = document.querySelectorAll("[data-role='event-copy-link']");
  if (!buttons.length) return;
  buttons.forEach((btn) => {
    if (btn.dataset.copyInit === "true") return;
    btn.dataset.copyInit = "true";
    btn.addEventListener("click", async () => {
      const url = window.location.href;
      const original = btn.textContent;
      try {
        await navigator.clipboard.writeText(url);
        btn.textContent = "Copied!";
      } catch (error) {
        console.warn("Copy failed", error);
        btn.textContent = "Copy failed";
      } finally {
        setTimeout(() => {
          btn.textContent = original;
        }, 1200);
      }
    });
  });
};


// Auth page controls: password toggle, submit spinner, strength meter, toast dismiss
// (moved from inline <script> in base.html to avoid parser-blocking)
const initAuthPageControls = () => {
  document.querySelectorAll('[data-role="password-toggle"]').forEach(function(btn){
    btn.addEventListener('click', function(){
      var input = btn.closest('.position-relative').querySelector('input');
      var icon = btn.querySelector('[data-role="toggle-icon"]');
      if (input.type === 'password') { input.type = 'text'; icon.textContent = '\u{1F512}'; }
      else { input.type = 'password'; icon.textContent = '\u{1F441}'; }
    });
  });
  document.querySelectorAll('[data-role="auth-form"]').forEach(function(form){
    form.addEventListener('submit', function(){
      var btn = form.querySelector('.btn-submit');
      if (btn) btn.classList.add('is-loading');
    });
  });
  var pwField = document.querySelector('[autocomplete="new-password"]');
  var strengthBar = document.querySelector('[data-role="password-strength"]');
  if (pwField && strengthBar) {
    var fill = strengthBar.querySelector('[data-role="strength-fill"]');
    var label = strengthBar.querySelector('[data-role="strength-label"]');
    pwField.addEventListener('input', function(){
      var v = pwField.value;
      if (!v) { strengthBar.hidden = true; return; }
      strengthBar.hidden = false;
      var score = 0;
      if (v.length >= 6) score++;
      if (v.length >= 10) score++;
      if (/[A-Z]/.test(v) && /[a-z]/.test(v)) score++;
      if (/\d/.test(v)) score++;
      if (/[^a-zA-Z0-9]/.test(v)) score++;
      var pct = Math.min(score * 20, 100);
      var color = pct <= 40 ? '#ef5350' : pct <= 60 ? '#f6a321' : '#4caf50';
      var text = pct <= 40 ? 'Weak' : pct <= 60 ? 'Fair' : pct <= 80 ? 'Good' : 'Strong';
      fill.style.width = pct + '%';
      fill.style.background = color;
      label.textContent = text;
      label.style.color = color;
    });
  }
  document.querySelectorAll('.flash-toast').forEach(function(toast){
    var closeBtn = toast.querySelector('.flash-toast-close');
    if (closeBtn) closeBtn.addEventListener('click', function(){ toast.remove(); });
    var isImportant = toast.classList.contains('flash-warning') || toast.classList.contains('flash-success');
    var delay = isImportant ? 10000 : 5000;
    setTimeout(function(){ toast.style.opacity = '0'; toast.style.transition = 'opacity 0.3s'; setTimeout(function(){ toast.remove(); }, 300); }, delay);
  });
};

const bootstrapApp = () => {
  // ── Critical path: Market Pulse first, then essential dashboard UI ──
  initAuthPageControls();
  hydrateDashboardCards();
  initDashboardClock();
  initSectionLoaders();
  initSectionToggles();
  initWealthControls();
  initSectionLabelReveal();
  // Health hydration + panel toggles — all early-exit when elements absent,
  // but must be ready immediately on /health for hash auto-expand + spinners
  hydrateCoachPanels();
  hydrateVision();
  hydrateMealPreview();
  hydrateMindReset();
  hydrateMacroPreview();
  const panels = [
    ["[data-role='macro-toggle']", "[data-role='macro-panel']"],
    ["[data-role='workout-toggle']", "[data-role='coach-panel'][data-type='workout']"],
    ["[data-role='vision-toggle']", "[data-role='vision-panel']"],
    ["[data-role='preview-toggle']", "[data-role='coach-panel'][data-type='preview']"],
    ["[data-role='meal-toggle']", "[data-role='meal-panel']"],
  ];
  panels.forEach(([toggleSel, panelSel]) => {
    const toggle = document.querySelector(toggleSel);
    const panel = document.querySelector(panelSel);
    if (toggle && panel) bindPanelToggle(toggle, panel);
  });

  // ── Deferred: heavy modules run after critical paint ──
  const runDeferred = () => {
    // Pal Chat + voice (heaviest single module)
    initPalChat();
    // Forms, ideas, events
    attachForms();
    initIdeasBoard();
    initEventRsvp();
    initEventShare();
    initSettingsAutosave();
    initPreferenceAutosave();
    initEmailValidation();
    // Homepage-only (all early-exit when elements absent)
    initHowItWorksVideo();
    cycleHeroFeed();
    rotateQuotes();
    primeTicker();
    initStickyCTA();
    warmDashboardCards();
    // Signal that all deferred modules are ready
    document.dispatchEvent(new Event("upliftpal:deferred-ready"));
  };

  if ("requestIdleCallback" in window) {
    requestIdleCallback(runDeferred, { timeout: 3000 });
  } else {
    setTimeout(runDeferred, 2500);
  }
};

document.addEventListener("DOMContentLoaded", bootstrapApp);

const initSettingsAutosave = () => {
  const forms = document.querySelectorAll("[data-role='auto-save-settings']");
  if (!forms.length) return;
  const debounceMs = 800;
  forms.forEach((form) => {
    if (form.dataset.autoSaveInit === "true") return;
    form.dataset.autoSaveInit = "true";
    let timer;
    let lastSnapshot = "";
    const showStatus = (message, isError = false) => {
      const status = form.querySelector("[data-role='autosave-status']");
      if (!status) return;
      status.textContent = message;
      status.classList.toggle("text-warning", isError);
      status.classList.toggle("text-muted", !isError);
      status.classList.remove("d-none");
      clearTimeout(status._timer);
      status._timer = setTimeout(() => {
        status.classList.add("d-none");
      }, isError ? 2600 : 1200);
    };
    const validateWatchlist = () => {
      if (form.dataset.validateWatchlist !== "true") return true;
      const inputs = form.querySelectorAll("input[name='default_long_watchlist'], input[name='default_swing_watchlist']");
      for (const input of inputs) {
        const value = (input.value || "").trim();
        if (!value) continue;
        const parts = value.split(/[,\s]+/).filter(Boolean);
        const invalid = parts.find((part) => !/^[A-Za-z\.]{1,5}$/.test(part));
        if (invalid) {
          showStatus(`"${invalid}" doesn't look like a ticker.`, true);
          return false;
        }
      }
      return true;
    };
    const snapshot = () => {
      const fd = new FormData(form);
      const entries = [];
      for (const [key, value] of fd.entries()) {
        entries.push(`${key}=${String(value).trim()}`);
      }
      return entries.sort().join("&");
    };
    lastSnapshot = snapshot();
    const schedule = () => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => {
        if (!validateWatchlist()) return;
        const nextSnapshot = snapshot();
        if (!nextSnapshot || nextSnapshot === lastSnapshot) return;
        lastSnapshot = nextSnapshot;
        const fd = new FormData(form);
        fetch(form.action, {
          method: "POST",
          headers: { "X-Requested-With": "XMLHttpRequest" },
          body: fd,
        })
          .then((res) => res.json().then((data) => ({ res, data })))
          .then(({ res, data }) => {
            if (!res.ok) throw new Error(data.error || "Save failed");
            showStatus("Saved");
          })
          .catch(() => {
            showStatus("Couldn't save. Try again.", true);
          });
      }, debounceMs);
    };
    const inputs = form.querySelectorAll("input, select, textarea");
    inputs.forEach((input) => {
      input.addEventListener("input", schedule);
      input.addEventListener("change", schedule);
    });
  });
};

const initPreferenceAutosave = () => {
  const fields = document.querySelectorAll("[data-pref-field]");
  const syncMatchingFields = (prefField, value, sourceField) => {
    const matching = document.querySelectorAll(`[data-pref-field='${prefField}']`);
    matching.forEach((field) => {
      if (field === sourceField) return;
      if (field.value === value) return;
      field.value = value;
      field.dispatchEvent(new Event("change", { bubbles: true }));
    });
  };
  fields.forEach((field) => {
    let lastValue = field.value;
    field.addEventListener("change", async () => {
      const newValue = field.value;
      if (newValue === lastValue) return;
      lastValue = newValue;
      syncMatchingFields(field.dataset.prefField, newValue, field);
      try {
        await fetch("/health/preferences", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ field: field.dataset.prefField, value: newValue }),
        });
      } catch (error) {
        console.warn("Preference autosave failed", error);
      }
    });
    if (field.tagName === "INPUT") {
      field.addEventListener("blur", () => {
        const newValue = field.value;
        if (newValue === lastValue) return;
        lastValue = newValue;
        syncMatchingFields(field.dataset.prefField, newValue, field);
        fetch("/health/preferences", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ field: field.dataset.prefField, value: newValue }),
        }).catch((error) => console.warn("Preference autosave failed", error));
      });
    }
  });
};

const initSectionLabelReveal = () => {
  if (typeof IntersectionObserver === "undefined") return;
  const labels = document.querySelectorAll(".section-label");
  if (!labels.length) return;
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("visible");
          observer.unobserve(entry.target);
        }
      });
    },
    { threshold: 0.2 }
  );
  labels.forEach((label) => observer.observe(label));
};

const initDashboardClock = () => {
  const clock = document.querySelector("[data-role='dashboard-clock']");
  if (!clock || typeof Intl === "undefined" || typeof Intl.DateTimeFormat === "undefined") return;
  const startAttr = clock.dataset.startTime;
  let currentMs = startAttr ? Date.parse(startAttr) : Date.now();
  if (Number.isNaN(currentMs)) currentMs = Date.now();
  const formatter = new Intl.DateTimeFormat("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "numeric",
    second: "numeric",
    hour12: true,
    timeZone: "America/New_York",
  });
  const formatValue = (date) => {
    const parts = formatter.formatToParts(date);
    const pick = (type) => parts.find((part) => part.type === type)?.value || "";
    const weekday = pick("weekday");
    const month = pick("month");
    const day = pick("day");
    const hour = pick("hour");
    const minute = pick("minute");
    const second = pick("second");
    const period = (pick("dayPeriod") || "").toLowerCase();
    return `${weekday} ${month} ${day}, ${hour}:${minute}:${second}${period} EST`;
  };
  const tick = () => {
    clock.textContent = formatValue(new Date(currentMs));
    currentMs += 1000;
  };
  tick();
  setInterval(tick, 1000);
};

const initEmailValidation = () => {
  const fields = document.querySelectorAll("[data-email-field='true']");
  if (!fields.length) return;
  const pattern = /^[^\s@]+@[^\s@]+\.[^\s@]+$/i;
  fields.forEach((field) => {
    const validate = () => {
      const value = (field.value || "").trim();
      if (!value || pattern.test(value)) {
        field.setCustomValidity("");
      } else {
        field.setCustomValidity("Enter a valid email (ex: you@example.com).");
      }
    };
    field.addEventListener("input", validate);
    field.addEventListener("blur", validate);
    validate();
  });
};
