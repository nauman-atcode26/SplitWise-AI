/**
 * SplitWise AI — Client-side interactions, charts, loading states & split calculator
 */

const CURRENCY_SYMBOL = "₹";
const inrCurrencyFormatter = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
});
const inrAxisFormatter = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 2,
});

function formatINRNumber(value, decimals = 2) {
    const num = Number(value || 0);
    if (!Number.isFinite(num)) return `${CURRENCY_SYMBOL}0.00`;
    const formatted =
        decimals === 0 ? inrAxisFormatter.format(Math.abs(num)) : inrCurrencyFormatter.format(Math.abs(num));
    return num < 0 ? `-${CURRENCY_SYMBOL}${formatted}` : `${CURRENCY_SYMBOL}${formatted}`;
}

function formatINR(cents) {
    return formatINRNumber(Number(cents || 0) / 100, 2);
}

document.addEventListener("DOMContentLoaded", () => {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    // Ensure every POST form carries the session CSRF token
    if (csrfToken) {
        document.querySelectorAll('form[method="POST"], form[method="post"]').forEach((form) => {
            if (!form.querySelector('input[name="csrf_token"]')) {
                const hidden = document.createElement("input");
                hidden.type = "hidden";
                hidden.name = "csrf_token";
                hidden.value = csrfToken;
                form.appendChild(hidden);
            }
        });
    }

    // Apply column labels for responsive stacked mobile tables
    applyMobileTableLabels();

    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebar-backdrop");
    const menuToggle = document.getElementById("menu-toggle");
    const sidebarClose = document.getElementById("sidebar-close");

    // 1. Mobile sidebar drawer toggle
    function openSidebar() {
        if (!sidebar || !backdrop) return;
        sidebar.classList.add("open");
        backdrop.classList.add("visible");
    }

    function closeSidebar() {
        if (!sidebar || !backdrop) return;
        sidebar.classList.remove("open");
        backdrop.classList.remove("visible");
    }

    if (menuToggle) menuToggle.addEventListener("click", openSidebar);
    if (sidebarClose) sidebarClose.addEventListener("click", closeSidebar);
    if (backdrop) backdrop.addEventListener("click", closeSidebar);

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            closeSidebar();
        }
    });

    // 2. Toast notifications & dismissible flash banners
    const toastContainer = document.getElementById("toast-container");

    function showToast(message, category = "info") {
        if (!toastContainer || !message) return;
        const toast = document.createElement("div");
        toast.className = category === "error" ? "toast toast-error" : "toast";
        toast.textContent = message;
        toastContainer.appendChild(toast);

        setTimeout(() => {
            toast.remove();
        }, 3800);
    }

    document.querySelectorAll(".alert-close").forEach((btn) => {
        btn.addEventListener("click", () => {
            const alertBox = btn.closest(".alert");
            if (alertBox) alertBox.remove();
        });
    });

    document.querySelectorAll("[data-flash-message]").forEach((alertEl) => {
        const textEl = alertEl.querySelector("span");
        const msg = textEl ? textEl.textContent.trim() : "";
        const category = alertEl.getAttribute("data-flash-category") || "info";
        if (msg) {
            showToast(msg, category);
        }
    });

    // 3. Password visibility toggle on auth forms
    document.querySelectorAll("[data-toggle-password]").forEach((toggleBtn) => {
        toggleBtn.addEventListener("click", () => {
            const targetId = toggleBtn.getAttribute("data-toggle-password");
            const input = document.getElementById(targetId);
            if (!input) return;

            const isHidden = input.type === "password";
            input.type = isHidden ? "text" : "password";
            toggleBtn.textContent = isHidden ? "Hide" : "Show";
        });
    });

    // 4. Form submit loading states (skip if cancelled by validation/confirm)
    document.querySelectorAll("form[data-loading-form]").forEach((form) => {
        form.addEventListener("submit", (event) => {
            if (event.defaultPrevented) return;
            const submitBtn = form.querySelector('button[type="submit"]');
            if (!submitBtn || submitBtn.disabled) return;

            const loadingText = submitBtn.getAttribute("data-loading-text") || "Processing...";
            submitBtn.disabled = true;
            submitBtn.classList.add("is-loading");
            const spinner = document.createElement("span");
            spinner.className = "btn-spinner";
            spinner.setAttribute("aria-hidden", "true");
            const labelSpan = document.createElement("span");
            labelSpan.textContent = loadingText;
            submitBtn.replaceChildren(spinner, labelSpan);
        });
    });

    // 5. Interactive dashboard charts (Trend bars + Category donut)
    const trendTooltip = document.getElementById("trend-tooltip");
    const trendCols = document.querySelectorAll(".trend-col");

    if (trendTooltip && trendCols.length > 0) {
        const defaultLeft = trendTooltip.children[0] ? trendTooltip.children[0].textContent : "";
        const defaultRight = trendTooltip.children[1] ? trendTooltip.children[1].textContent : "";

        const setTooltip = (leftText, rightText) => {
            if (trendTooltip.children[0]) trendTooltip.children[0].textContent = leftText;
            if (trendTooltip.children[1]) trendTooltip.children[1].textContent = rightText;
        };

        trendCols.forEach((col) => {
            const dateStr = col.getAttribute("data-trend-date");
            const amountStr = col.getAttribute("data-trend-amount");
            const countStr = col.getAttribute("data-trend-count");
            const noun = countStr === "1" ? "expense" : "expenses";

            const activate = () => setTooltip(`${dateStr} · ${countStr} ${noun}`, amountStr);
            const reset = () => setTooltip(defaultLeft, defaultRight);

            col.addEventListener("mouseenter", activate);
            col.addEventListener("focus", activate);
            col.addEventListener("mouseleave", reset);
            col.addEventListener("blur", reset);
        });
    }

    const donutLabel = document.getElementById("donut-center-label");
    const donutValue = document.getElementById("donut-center-value");
    const donutSegments = document.querySelectorAll(".donut-segment");

    if (donutLabel && donutValue && donutSegments.length > 0) {
        const defaultTotal = donutValue.getAttribute("data-default") || donutValue.textContent;

        donutSegments.forEach((seg) => {
            const catName = seg.getAttribute("data-cat-name");
            const catAmount = seg.getAttribute("data-cat-amount");
            const catPct = seg.getAttribute("data-cat-percent");

            seg.addEventListener("mouseenter", () => {
                donutLabel.textContent = `${catName} (${catPct}%)`;
                donutValue.textContent = catAmount;
            });

            seg.addEventListener("mouseleave", () => {
                donutLabel.textContent = "Your Share";
                donutValue.textContent = defaultTotal;
            });
        });
    }

    // 6. Interactive filtering of dashboard expenses (tabs + search bar)
    const filterTabs = document.querySelectorAll(".tab-btn");
    const expenseRows = document.querySelectorAll(".expense-row");
    const searchInput = document.getElementById("expense-search");
    const emptyState = document.getElementById("empty-filter-state");

    let activeDirection = "all";
    let searchQuery = "";

    function applyExpenseFilters() {
        let visibleCount = 0;

        expenseRows.forEach((row) => {
            const direction = row.getAttribute("data-direction");
            const titleAndGroup = row.getAttribute("data-title") || "";

            const matchesTab = activeDirection === "all" || direction === activeDirection;
            const matchesSearch = !searchQuery || titleAndGroup.includes(searchQuery);

            if (matchesTab && matchesSearch) {
                row.classList.remove("hidden");
                visibleCount += 1;
            } else {
                row.classList.add("hidden");
            }
        });

        if (emptyState) {
            emptyState.classList.toggle("hidden", visibleCount > 0);
        }
    }

    filterTabs.forEach((tab) => {
        tab.addEventListener("click", () => {
            filterTabs.forEach((btn) => btn.classList.remove("active"));
            tab.classList.add("active");
            activeDirection = tab.getAttribute("data-filter") || "all";
            applyExpenseFilters();
        });
    });

    if (searchInput) {
        searchInput.addEventListener("input", (event) => {
            searchQuery = event.target.value.trim().toLowerCase();
            applyExpenseFilters();
        });
    }

    // 7. Add Expense form: live Equal / Custom split calculator
    const expenseForm = document.getElementById("add-expense-form");
    if (expenseForm) {
        const amountInput = document.getElementById("expense-amount");
        const splitRadios = expenseForm.querySelectorAll('input[name="split_type"]');
        const participantRows = expenseForm.querySelectorAll(".participant-row");
        const liveSummary = document.getElementById("split-live-summary");

        function toCents(value) {
            const parsed = Number.parseFloat(value);
            if (!Number.isFinite(parsed) || parsed < 0) return 0;
            return Math.round(parsed * 100);
        }

        function getSelectedSplitType() {
            const checked = expenseForm.querySelector('input[name="split_type"]:checked');
            return checked ? checked.value : "equal";
        }

        function updateSplitUI() {
            const splitType = getSelectedSplitType();
            const totalCents = toCents(amountInput ? amountInput.value : "0");
            const checkedRows = [];

            participantRows.forEach((row) => {
                const checkbox = row.querySelector(".participant-checkbox");
                const equalPreview = row.querySelector(".equal-share-preview");
                const customWrap = row.querySelector(".custom-share-wrap");
                const customInput = row.querySelector(".custom-share-input");
                const isChecked = checkbox && checkbox.checked;

                row.classList.toggle("participant-unchecked", !isChecked);

                if (splitType === "equal") {
                    if (equalPreview) equalPreview.classList.remove("hidden");
                    if (customWrap) customWrap.classList.add("hidden");
                    if (customInput) customInput.disabled = true;
                } else {
                    if (equalPreview) equalPreview.classList.add("hidden");
                    if (customWrap) customWrap.classList.remove("hidden");
                    if (customInput) customInput.disabled = !isChecked;
                }

                if (isChecked) {
                    checkedRows.push(row);
                } else if (equalPreview) {
                    equalPreview.textContent = formatINR(0);
                }
            });

            if (splitType === "equal") {
                if (checkedRows.length === 0) {
                    if (liveSummary) {
                        liveSummary.textContent = "Select at least 1 participant";
                        liveSummary.className = "split-live-summary summary-warn";
                    }
                    return;
                }

                const base = Math.floor(totalCents / checkedRows.length);
                const remainder = totalCents % checkedRows.length;

                checkedRows.forEach((row, index) => {
                    const share = base + (index < remainder ? 1 : 0);
                    const preview = row.querySelector(".equal-share-preview");
                    if (preview) preview.textContent = formatINR(share);
                });

                if (liveSummary) {
                    const avgText = formatINR(base);
                    liveSummary.textContent =
                        totalCents > 0
                            ? `${checkedRows.length} selected · ~${avgText} / person`
                            : `${checkedRows.length} selected`;
                    liveSummary.className = "split-live-summary summary-ok";
                }
            } else {
                let assignedCents = 0;
                checkedRows.forEach((row) => {
                    const customInput = row.querySelector(".custom-share-input");
                    if (customInput && customInput.value.trim() !== "") {
                        assignedCents += toCents(customInput.value);
                    }
                });

                if (liveSummary) {
                    if (checkedRows.length === 0) {
                        liveSummary.textContent = "Select at least 1 participant";
                        liveSummary.className = "split-live-summary summary-warn";
                    } else if (totalCents > 0 && assignedCents === totalCents) {
                        liveSummary.textContent = `Assigned ${formatINR(assignedCents)} / ${formatINR(totalCents)} (Matched)`;
                        liveSummary.className = "split-live-summary summary-ok";
                    } else {
                        const diff = totalCents - assignedCents;
                        const statusLabel =
                            diff >= 0
                                ? `Remaining: ${formatINR(diff)}`
                                : `Over by: ${formatINR(Math.abs(diff))}`;
                        liveSummary.textContent = `Assigned ${formatINR(assignedCents)} / ${formatINR(totalCents)} · ${statusLabel}`;
                        liveSummary.className = "split-live-summary summary-warn";
                    }
                }
            }
        }

        if (amountInput) amountInput.addEventListener("input", updateSplitUI);
        splitRadios.forEach((radio) => radio.addEventListener("change", updateSplitUI));
        participantRows.forEach((row) => {
            const checkbox = row.querySelector(".participant-checkbox");
            const customInput = row.querySelector(".custom-share-input");
            if (checkbox) checkbox.addEventListener("change", updateSplitUI);
            if (customInput) customInput.addEventListener("input", updateSplitUI);
        });

        updateSplitUI();
    }

    // 8. Expenses Page: Quick group jump + multi-filter table
    const quickGroupSelect = document.getElementById("quick-group-select");
    const quickAddBtn = document.getElementById("quick-add-expense-btn");
    if (quickGroupSelect && quickAddBtn) {
        quickAddBtn.addEventListener("click", () => {
            if (quickGroupSelect.value) {
                window.location.href = quickGroupSelect.value;
            }
        });
    }

    const expGroupFilter = document.getElementById("expenses-group-filter");
    const expCatFilter = document.getElementById("expenses-category-filter");
    const expTextFilter = document.getElementById("expenses-text-filter");
    const expTableRows = document.querySelectorAll("#all-expenses-table .filterable-row");
    const expEmptyFilter = document.getElementById("expenses-empty-filter");

    if (expTableRows.length > 0) {
        const applyAllExpensesFilter = () => {
            const grpVal = expGroupFilter ? expGroupFilter.value : "all";
            const catVal = expCatFilter ? expCatFilter.value : "all";
            const txtVal = expTextFilter ? expTextFilter.value.trim().toLowerCase() : "";
            let count = 0;

            expTableRows.forEach((row) => {
                const matchGroup = grpVal === "all" || row.dataset.group === grpVal;
                const matchCat = catVal === "all" || row.dataset.category === catVal;
                const matchText = !txtVal || (row.dataset.title || "").includes(txtVal);
                const visible = matchGroup && matchCat && matchText;
                row.classList.toggle("hidden", !visible);
                if (visible) count += 1;
            });

            if (expEmptyFilter) {
                expEmptyFilter.classList.toggle("hidden", count > 0);
            }
        };

        if (expGroupFilter) expGroupFilter.addEventListener("change", applyAllExpensesFilter);
        if (expCatFilter) expCatFilter.addEventListener("change", applyAllExpensesFilter);
        if (expTextFilter) expTextFilter.addEventListener("input", applyAllExpensesFilter);
    }

    // 9. Transactions Page: Ledger direction filter
    const txFilterBtns = document.querySelectorAll("[data-tx-filter]");
    const txLedgerRows = document.querySelectorAll("#transactions-ledger-table .tx-ledger-row");
    const txEmptyFilter = document.getElementById("tx-empty-filter");

    if (txFilterBtns.length > 0 && txLedgerRows.length > 0) {
        txFilterBtns.forEach((btn) => {
            btn.addEventListener("click", () => {
                txFilterBtns.forEach((b) => b.classList.remove("active"));
                btn.classList.add("active");
                const filterVal = btn.getAttribute("data-tx-filter") || "all";
                let visible = 0;

                txLedgerRows.forEach((row) => {
                    const show = filterVal === "all" || row.dataset.direction === filterVal;
                    row.classList.toggle("hidden", !show);
                    if (show) visible += 1;
                });

                if (txEmptyFilter) {
                    txEmptyFilter.classList.toggle("hidden", visible > 0);
                }
            });
        });
    }

    // 10. AI Assistant: Live server-side AI chat, typing indicator, Clear Chat & Commentary
    const aiForm = document.getElementById("ai-ask-form");
    const aiInput = document.getElementById("ai-question-input");
    const aiFeed = document.getElementById("ai-chat-feed");
    const aiSubmitBtn = document.getElementById("ai-submit-btn");
    const aiTyping = document.getElementById("ai-typing-indicator");
    const aiClearBtn = document.getElementById("ai-clear-btn");
    const aiCommentaryBtn = document.getElementById("ai-commentary-btn");
    const aiCommentaryBody = document.getElementById("ai-commentary-body");

    if (aiForm && aiInput && aiFeed && aiSubmitBtn) {
        const endpoint = aiForm.getAttribute("data-endpoint");
        aiFeed.scrollTop = aiFeed.scrollHeight;

        const appendMessage = ({ text, isUser, isError = false, badge = "", time = "" }) => {
            const row = document.createElement("div");
            row.className = isUser ? "ai-bubble-row ai-bubble-user" : "ai-bubble-row ai-bubble-bot";
            row.setAttribute("data-history-msg", "true");

            const msg = document.createElement("div");
            if (isError) {
                msg.className = "ai-msg ai-msg-error";
            } else {
                msg.className = isUser ? "ai-msg ai-msg-user" : "ai-msg ai-msg-bot";
            }

            const header = document.createElement("div");
            header.className = "ai-msg-header";

            const sender = document.createElement("span");
            sender.className = "ai-msg-sender";
            sender.textContent = isUser ? "You" : (isError ? "Configuration / API Notice" : "SplitWise AI");
            header.appendChild(sender);

            if (badge) {
                const badgeEl = document.createElement("span");
                badgeEl.className = "ai-msg-badge";
                badgeEl.textContent = badge;
                header.appendChild(badgeEl);
            }

            if (time) {
                const timeEl = document.createElement("span");
                timeEl.className = "ai-msg-time";
                timeEl.textContent = time;
                header.appendChild(timeEl);
            }

            const body = document.createElement("div");
            body.className = "ai-msg-body";
            body.textContent = text;

            msg.appendChild(header);
            msg.appendChild(body);
            row.appendChild(msg);
            aiFeed.appendChild(row);
            aiFeed.scrollTop = aiFeed.scrollHeight;
        };

        const setTypingState = (loading) => {
            aiSubmitBtn.disabled = loading;
            aiInput.disabled = loading;
            if (aiTyping) {
                aiTyping.classList.toggle("hidden", !loading);
            }
        };

        const askQuestion = async (question) => {
            const trimmed = question.trim();
            if (!trimmed || !endpoint) return;

            const now = new Date();
            const hhmm = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;

            appendMessage({ text: trimmed, isUser: true, time: hhmm });
            aiInput.value = "";
            setTypingState(true);

            try {
                const response = await fetch(endpoint, {
                    method: "POST",
                    headers: {
                        "Content-Type": "application/json",
                        ...(csrfToken ? { "X-CSRFToken": csrfToken } : {}),
                    },
                    body: JSON.stringify({ question: trimmed }),
                });
                const data = await response.json();
                if (!response.ok) {
                    appendMessage({
                        text: data.error || "Unable to process that question right now.",
                        isUser: false,
                        isError: true,
                    });
                } else {
                    appendMessage({
                        text: data.answer,
                        isUser: false,
                        badge: `${data.provider_label} · ${data.model}`,
                        time: data.time || hhmm,
                    });
                }
            } catch (err) {
                appendMessage({
                    text: "Network error while contacting the SplitWise AI server.",
                    isUser: false,
                    isError: true,
                });
            } finally {
                setTypingState(false);
                aiInput.focus();
            }
        };

        aiForm.addEventListener("submit", (event) => {
            event.preventDefault();
            askQuestion(aiInput.value);
        });

        document.querySelectorAll("[data-ai-prompt]").forEach((chip) => {
            chip.addEventListener("click", () => {
                askQuestion(chip.getAttribute("data-ai-prompt") || "");
            });
        });

        if (aiClearBtn) {
            aiClearBtn.addEventListener("click", async () => {
                const clearUrl = aiClearBtn.getAttribute("data-endpoint");
                if (!clearUrl) return;
                aiClearBtn.disabled = true;
                try {
                    const res = await fetch(clearUrl, {
                        method: "POST",
                        headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
                    });
                    if (res.ok) {
                        aiFeed.querySelectorAll("[data-history-msg]").forEach((el) => el.remove());
                        showToast("Conversation history cleared.");
                    }
                } catch (err) {
                    showToast("Could not clear conversation history.", "error");
                } finally {
                    aiClearBtn.disabled = false;
                }
            });
        }
    }

    if (aiCommentaryBtn && aiCommentaryBody) {
        aiCommentaryBtn.addEventListener("click", async () => {
            const url = aiCommentaryBtn.getAttribute("data-endpoint");
            if (!url) return;
            aiCommentaryBtn.disabled = true;
            const prevLabel = aiCommentaryBtn.textContent;
            aiCommentaryBtn.textContent = "Analyzing...";

            try {
                const res = await fetch(url, {
                    method: "POST",
                    headers: csrfToken ? { "X-CSRFToken": csrfToken } : {},
                });
                const data = await res.json();
                if (!res.ok) {
                    aiCommentaryBody.textContent = data.error || "Could not generate AI commentary.";
                } else {
                    aiCommentaryBody.textContent = data.commentary;
                }
            } catch (err) {
                aiCommentaryBody.textContent = "Connection error while generating AI commentary.";
            } finally {
                aiCommentaryBtn.disabled = false;
                aiCommentaryBtn.textContent = prevLabel;
            }
        });
    }

    // 11. Quick Settle launcher on /settlements + Pre-fill on Group Detail
    const quickSettleSelect = document.getElementById("quick-settle-group-select");
    const quickSettleBtn = document.getElementById("quick-settle-group-btn");
    if (quickSettleSelect && quickSettleBtn) {
        quickSettleBtn.addEventListener("click", () => {
            if (quickSettleSelect.value) {
                window.location.href = quickSettleSelect.value;
            }
        });
    }

    const settlementCard = document.getElementById("record-settlement-card");
    const settlementForm = document.getElementById("record-settlement-form");
    const settlementPayer = document.getElementById("settlement-payer");
    const settlementReceiver = document.getElementById("settlement-receiver");
    const settlementAmount = document.getElementById("settlement-amount");

    if (settlementForm && settlementPayer && settlementReceiver) {
        settlementForm.addEventListener("submit", (event) => {
            if (settlementPayer.value === settlementReceiver.value) {
                event.preventDefault();
                showToast("Payer and receiver must be different group members.", "error");
            }
        });
    }

    document.querySelectorAll(".settle-prefill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const payerId = btn.getAttribute("data-payer");
            const receiverId = btn.getAttribute("data-receiver");
            const amountVal = btn.getAttribute("data-amount");

            if (settlementPayer && payerId) settlementPayer.value = payerId;
            if (settlementReceiver && receiverId) settlementReceiver.value = receiverId;
            if (settlementAmount && amountVal) settlementAmount.value = amountVal;

            if (settlementCard) {
                settlementCard.scrollIntoView({ behavior: "smooth", block: "center" });
            }
            if (settlementAmount) {
                settlementAmount.focus();
            }
        });
    });

    // 12. Milestone 6 Analytics Dashboard (Chart.js + Date Range Filtering)
    initAnalyticsDashboard();

    // 13. Milestone 7 Auth & Profile Form Helpers
    initAuthAndProfileUX();
});

function initAnalyticsDashboard() {
    const root = document.getElementById("analytics-root");
    const payloadEl = document.getElementById("analytics-payload");
    if (!root || !payloadEl) return;

    let report;
    try {
        report = JSON.parse(payloadEl.textContent || "{}");
    } catch (err) {
        return;
    }

    const apiUrl = root.getAttribute("data-api-url") || "/api/analytics";
    const errorBanner = document.getElementById("analytics-error-banner");
    const rangeLabelEl = document.getElementById("analytics-range-label");
    const loadingBadge = document.getElementById("analytics-loading-badge");
    const rangeButtons = document.querySelectorAll(".analytics-range-btn[data-range]");
    const customForm = document.getElementById("analytics-custom-form");
    const startInput = document.getElementById("analytics-start-date");
    const endInput = document.getElementById("analytics-end-date");

    const chartInstances = {
        monthly: null,
        categories: null,
        groups: null,
        members: null,
    };

    const setText = (id, text) => {
        const el = document.getElementById(id);
        if (el && text !== undefined && text !== null) {
            el.textContent = String(text);
        }
    };

    const toggleBlock = (id, show) => {
        const el = document.getElementById(id);
        if (el) {
            el.hidden = !show;
        }
    };

    const showError = (msg) => {
        if (!errorBanner) return;
        if (!msg) {
            errorBanner.textContent = "";
            errorBanner.hidden = true;
        } else {
            errorBanner.textContent = msg;
            errorBanner.hidden = false;
        }
    };

    const makeTextCell = (text, className) => {
        const td = document.createElement("td");
        if (className) td.className = className;
        td.textContent = text;
        return td;
    };

    const makeBadge = (text, toneClass) => {
        const span = document.createElement("span");
        span.className = `badge ${toneClass}`;
        span.textContent = text;
        return span;
    };

    const destroyChart = (key) => {
        if (chartInstances[key]) {
            chartInstances[key].destroy();
            chartInstances[key] = null;
        }
    };

    const chartCommonOptions = () => ({
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
            legend: {
                labels: {
                    color: "#cbd5e1",
                    boxWidth: 12,
                    padding: 14,
                    font: {
                        family: "Inter, system-ui, sans-serif",
                        size: 12,
                    },
                },
            },
            tooltip: {
                backgroundColor: "#14171f",
                titleColor: "#f8fafc",
                bodyColor: "#cbd5e1",
                borderColor: "#262c3a",
                borderWidth: 1,
                padding: 10,
                callbacks: {
                    label(ctx) {
                        const val = typeof ctx.parsed === "object" ? ctx.parsed.y : ctx.parsed;
                        return ` ${ctx.dataset?.label || ctx.label}: ${formatINRNumber(val, 2)}`;
                    },
                },
            },
        },
        scales: {
            x: {
                ticks: { color: "#94a3b8", font: { size: 11 } },
                grid: { color: "rgba(255, 255, 255, 0.05)" },
            },
            y: {
                beginAtZero: true,
                ticks: {
                    color: "#94a3b8",
                    font: { size: 11 },
                    callback(value) {
                        return formatINRNumber(value, 0);
                    },
                },
                grid: { color: "rgba(255, 255, 255, 0.06)" },
            },
        },
    });

    const renderMonthlyChart = (series) => {
        const hasData = Array.isArray(series) && series.length > 0;
        toggleBlock("wrap-chart-monthly", hasData);
        toggleBlock("empty-monthly", !hasData);
        destroyChart("monthly");
        if (!hasData || typeof window.Chart !== "function") return;

        const canvas = document.getElementById("chart-monthly");
        if (!canvas) return;
        chartInstances.monthly = new window.Chart(canvas.getContext("2d"), {
            type: "bar",
            data: {
                labels: series.map((item) => item.month),
                datasets: [
                    {
                        label: "Group Volume",
                        data: series.map((item) => item.group_volume_dollars),
                        backgroundColor: "rgba(16, 185, 129, 0.85)",
                        borderRadius: 6,
                    },
                    {
                        label: "Your Share",
                        data: series.map((item) => item.user_share_dollars),
                        backgroundColor: "rgba(56, 189, 248, 0.8)",
                        borderRadius: 6,
                    },
                    {
                        label: "You Paid",
                        data: series.map((item) => item.user_paid_dollars),
                        backgroundColor: "rgba(167, 139, 250, 0.78)",
                        borderRadius: 6,
                    },
                ],
            },
            options: chartCommonOptions(),
        });
    };

    const renderCategorySection = (categories) => {
        const hasData = Array.isArray(categories) && categories.length > 0;
        toggleBlock("wrap-chart-categories", hasData);
        toggleBlock("wrap-table-categories", hasData);
        toggleBlock("empty-categories", !hasData);
        destroyChart("categories");

        const tbody = document.getElementById("analytics-category-tbody");
        if (tbody) {
            tbody.replaceChildren();
            if (hasData) {
                categories.forEach((cat) => {
                    const tr = document.createElement("tr");

                    const tdCat = document.createElement("td");
                    const dot = document.createElement("span");
                    dot.className = "legend-dot-inline";
                    dot.style.backgroundColor = cat.color || "#10b981";
                    tdCat.appendChild(dot);
                    tdCat.appendChild(document.createTextNode(cat.category));
                    tr.appendChild(tdCat);

                    tr.appendChild(makeTextCell(String(cat.expense_count)));
                    tr.appendChild(makeTextCell(`${cat.group_spend} (${cat.group_percent}%)`, "tx-amount-col"));
                    tr.appendChild(makeTextCell(cat.user_share, "tx-amount-col text-strong"));
                    tbody.appendChild(tr);
                });
            }
        }

        if (!hasData || typeof window.Chart !== "function") return;
        const canvas = document.getElementById("chart-categories");
        if (!canvas) return;
        chartInstances.categories = new window.Chart(canvas.getContext("2d"), {
            type: "doughnut",
            data: {
                labels: categories.map((c) => c.category),
                datasets: [
                    {
                        label: "Category Spend",
                        data: categories.map((c) => c.group_spend_dollars),
                        backgroundColor: categories.map((c) => c.color || "#10b981"),
                        borderColor: "#14171f",
                        borderWidth: 2,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                cutout: "64%",
                plugins: {
                    legend: {
                        position: "right",
                        labels: {
                            color: "#cbd5e1",
                            boxWidth: 11,
                            padding: 12,
                            font: { family: "Inter, system-ui, sans-serif", size: 12 },
                        },
                    },
                    tooltip: chartCommonOptions().plugins.tooltip,
                },
            },
        });
    };

    const renderGroupSection = (groups) => {
        const hasData = Array.isArray(groups) && groups.length > 0;
        toggleBlock("wrap-chart-groups", hasData);
        toggleBlock("wrap-table-groups", hasData);
        toggleBlock("empty-groups", !hasData);
        destroyChart("groups");

        const tbody = document.getElementById("analytics-group-tbody");
        if (tbody) {
            tbody.replaceChildren();
            if (hasData) {
                groups.forEach((grp) => {
                    const tr = document.createElement("tr");

                    const tdName = document.createElement("td");
                    const link = document.createElement("a");
                    link.href = `/groups/${grp.id}`;
                    link.className = "table-link";
                    link.textContent = grp.name;
                    tdName.appendChild(link);
                    tr.appendChild(tdName);

                    tr.appendChild(makeTextCell(String(grp.expense_count)));
                    tr.appendChild(makeTextCell(grp.group_spend, "tx-amount-col"));
                    tr.appendChild(makeTextCell(grp.user_share, "tx-amount-col"));

                    const tdNet = document.createElement("td");
                    tdNet.className = "tx-amount-col";
                    const tone =
                        grp.net_status === "owed"
                            ? "badge-positive"
                            : grp.net_status === "owe"
                              ? "badge-negative"
                              : "badge-neutral";
                    tdNet.appendChild(makeBadge(grp.net_balance, tone));
                    tr.appendChild(tdNet);

                    tbody.appendChild(tr);
                });
            }
        }

        if (!hasData || typeof window.Chart !== "function") return;
        const canvas = document.getElementById("chart-groups");
        if (!canvas) return;
        chartInstances.groups = new window.Chart(canvas.getContext("2d"), {
            type: "bar",
            data: {
                labels: groups.map((g) => g.name),
                datasets: [
                    {
                        label: "Group Spend",
                        data: groups.map((g) => g.group_spend_dollars),
                        backgroundColor: "rgba(16, 185, 129, 0.85)",
                        borderRadius: 6,
                    },
                    {
                        label: "Your Share",
                        data: groups.map((g) => g.user_share_dollars),
                        backgroundColor: "rgba(56, 189, 248, 0.8)",
                        borderRadius: 6,
                    },
                ],
            },
            options: chartCommonOptions(),
        });
    };

    const renderMemberSection = (members) => {
        const hasData = Array.isArray(members) && members.length > 0;
        toggleBlock("wrap-chart-members", hasData);
        toggleBlock("wrap-table-members", hasData);
        toggleBlock("empty-members", !hasData);
        destroyChart("members");

        const tbody = document.getElementById("analytics-member-tbody");
        if (tbody) {
            tbody.replaceChildren();
            if (hasData) {
                members.forEach((m) => {
                    const tr = document.createElement("tr");

                    const tdMember = document.createElement("td");
                    tdMember.textContent = m.is_current_user ? `${m.name} (You)` : m.name;
                    tr.appendChild(tdMember);

                    tr.appendChild(makeTextCell(m.total_paid, "tx-amount-col"));
                    tr.appendChild(makeTextCell(m.total_share, "tx-amount-col"));

                    const tdNet = document.createElement("td");
                    tdNet.className = "tx-amount-col";
                    const tone =
                        m.net_status === "owed"
                            ? "badge-positive"
                            : m.net_status === "owe"
                              ? "badge-negative"
                              : "badge-neutral";
                    tdNet.appendChild(makeBadge(m.net_contrib, tone));
                    tr.appendChild(tdNet);

                    tbody.appendChild(tr);
                });
            }
        }

        if (!hasData || typeof window.Chart !== "function") return;
        const canvas = document.getElementById("chart-members");
        if (!canvas) return;
        chartInstances.members = new window.Chart(canvas.getContext("2d"), {
            type: "bar",
            data: {
                labels: members.map((m) => (m.is_current_user ? `${m.name} (You)` : m.name)),
                datasets: [
                    {
                        label: "Total Paid",
                        data: members.map((m) => m.total_paid_dollars),
                        backgroundColor: "rgba(16, 185, 129, 0.85)",
                        borderRadius: 6,
                    },
                    {
                        label: "Fair Share",
                        data: members.map((m) => m.total_share_dollars),
                        backgroundColor: "rgba(245, 158, 11, 0.8)",
                        borderRadius: 6,
                    },
                ],
            },
            options: chartCommonOptions(),
        });
    };

    const renderRecentSection = (recent) => {
        const hasData = Array.isArray(recent) && recent.length > 0;
        toggleBlock("wrap-table-recent", hasData);
        toggleBlock("empty-recent", !hasData);

        const tbody = document.getElementById("analytics-recent-tbody");
        if (!tbody) return;
        tbody.replaceChildren();
        if (!hasData) return;

        recent.forEach((exp) => {
            const tr = document.createElement("tr");
            tr.appendChild(makeTextCell(exp.date, "tx-date"));

            const tdTitle = document.createElement("td");
            const strongTitle = document.createElement("div");
            strongTitle.className = "tx-title";
            strongTitle.textContent = exp.title;
            const subMeta = document.createElement("div");
            subMeta.className = "tx-sub";
            subMeta.textContent = `${exp.category} · ${exp.split_type}`;
            tdTitle.appendChild(strongTitle);
            tdTitle.appendChild(subMeta);
            tr.appendChild(tdTitle);

            const tdGroup = document.createElement("td");
            const link = document.createElement("a");
            link.href = `/groups/${exp.group_id}`;
            link.className = "table-link";
            link.textContent = exp.group;
            tdGroup.appendChild(link);
            tr.appendChild(tdGroup);

            tr.appendChild(makeTextCell(exp.payer));

            const tdAmount = document.createElement("td");
            tdAmount.className = "tx-amount-col";
            const strongAmt = document.createElement("div");
            strongAmt.className = "tx-amount";
            strongAmt.textContent = exp.amount;
            const subShare = document.createElement("div");
            subShare.className = "tx-sub";
            subShare.textContent = `Share ${exp.share}`;
            tdAmount.appendChild(strongAmt);
            tdAmount.appendChild(subShare);
            tr.appendChild(tdAmount);

            tbody.appendChild(tr);
        });
    };

    const syncActiveButtons = (rangeKey) => {
        rangeButtons.forEach((btn) => {
            btn.classList.toggle("is-active", btn.getAttribute("data-range") === rangeKey);
        });
    };

    const applyReport = (data) => {
        if (!data) return;
        const overview = data.overview || {};
        const range = data.range || {};

        setText("kpi-total-group-spend", overview.total_group_spend || formatINR(0));
        const count = Number(overview.expense_count || 0);
        setText("kpi-expense-count", `${count} ${count === 1 ? "expense" : "expenses"} in range`);
        setText("kpi-user-share", overview.total_user_share || formatINR(0));
        setText("kpi-user-paid", overview.total_user_paid || formatINR(0));
        setText("kpi-avg-expense", overview.average_expense || formatINR(0));
        setText(
            "kpi-active-groups",
            `${overview.active_groups_in_range ?? 0} of ${overview.total_groups_count ?? 0} groups active`
        );

        if (rangeLabelEl) {
            rangeLabelEl.textContent = range.label || "All Time";
        }
        if (startInput && range.start_date !== undefined) {
            startInput.value = range.start_date || "";
        }
        if (endInput && range.end_date !== undefined) {
            endInput.value = range.end_date || "";
        }
        syncActiveButtons(range.key || "all");

        renderMonthlyChart(data.monthly_series || []);
        renderCategorySection(data.categories || []);
        renderGroupSection(data.groups || []);
        renderMemberSection(data.members || []);
        renderRecentSection(data.recent_expenses || []);
        applyMobileTableLabels(root);
    };

    const loadAnalytics = async (params) => {
        showError("");
        if (loadingBadge) loadingBadge.hidden = false;

        const qs = new URLSearchParams();
        if (params.range) qs.set("range", params.range);
        if (params.start_date) qs.set("start_date", params.start_date);
        if (params.end_date) qs.set("end_date", params.end_date);

        try {
            const response = await fetch(`${apiUrl}?${qs.toString()}`, {
                headers: { Accept: "application/json" },
            });
            const data = await response.json();
            if (!response.ok) {
                showError(data.error || "Unable to load analytics data.");
                return;
            }
            applyReport(data);

            if (window.history && window.history.replaceState) {
                const nextUrl = `${window.location.pathname}?${qs.toString()}`;
                window.history.replaceState(null, "", nextUrl);
            }
        } catch (err) {
            showError("Network error while refreshing analytics.");
        } finally {
            if (loadingBadge) loadingBadge.hidden = true;
        }
    };

    rangeButtons.forEach((btn) => {
        btn.addEventListener("click", () => {
            const rangeKey = btn.getAttribute("data-range");
            if (!rangeKey) return;
            syncActiveButtons(rangeKey);
            if (rangeKey === "custom") {
                if (startInput && endInput && startInput.value && endInput.value) {
                    loadAnalytics({
                        range: "custom",
                        start_date: startInput.value,
                        end_date: endInput.value,
                    });
                } else if (startInput) {
                    startInput.focus();
                }
                return;
            }
            loadAnalytics({ range: rangeKey });
        });
    });

    if (customForm) {
        customForm.addEventListener("submit", (event) => {
            event.preventDefault();
            const startVal = startInput ? startInput.value.trim() : "";
            const endVal = endInput ? endInput.value.trim() : "";
            if (!startVal || !endVal) {
                showError("Please select both a start date and an end date.");
                return;
            }
            if (startVal > endVal) {
                showError("Start date cannot be after end date.");
                return;
            }
            loadAnalytics({ range: "custom", start_date: startVal, end_date: endVal });
        });
    }

    applyReport(report);
}

function initAuthAndProfileUX() {
    // Email-change verification password toggle on Profile & Settings
    const emailInput = document.getElementById("settings-email");
    const emailPwdGroup = document.getElementById("profile-email-password-group");
    const emailPwdInput = document.getElementById("profile-current-password");

    if (emailInput && emailPwdGroup && emailPwdInput) {
        const originalEmail = (emailInput.getAttribute("data-original-email") || "").trim().toLowerCase();
        const syncEmailPrompt = () => {
            const changed = emailInput.value.trim().toLowerCase() !== originalEmail;
            emailPwdGroup.hidden = !changed;
            emailPwdInput.required = changed;
            if (!changed) {
                emailPwdInput.value = "";
            }
        };
        emailInput.addEventListener("input", syncEmailPrompt);
        syncEmailPrompt();
    }

    // Password-confirmation helper feedback
    const bindMatchHint = (pwdId, confirmId, hintId, defaultMsg) => {
        const pwd = document.getElementById(pwdId);
        const confirm = document.getElementById(confirmId);
        const hint = document.getElementById(hintId);
        if (!pwd || !confirm || !hint) return;

        const update = () => {
            const p = pwd.value;
            const c = confirm.value;
            hint.classList.remove("is-ok", "is-error");
            if (!p && !c) {
                hint.textContent = defaultMsg;
                return;
            }
            if (p.length < 6) {
                hint.textContent = "Password must be at least 6 characters.";
                hint.classList.add("is-error");
                return;
            }
            if (!c) {
                hint.textContent = "Re-enter your password to confirm.";
                return;
            }
            if (p === c) {
                hint.textContent = "Passwords match.";
                hint.classList.add("is-ok");
            } else {
                hint.textContent = "Passwords do not match yet.";
                hint.classList.add("is-error");
            }
        };

        pwd.addEventListener("input", update);
        confirm.addEventListener("input", update);
    };

    bindMatchHint("password", "confirm_password", "register-password-hint", "Use at least 6 characters.");
    bindMatchHint(
        "new_password",
        "confirm_new_password",
        "settings-password-hint",
        "Must match your new password."
    );
}

function applyMobileTableLabels(scope = document) {
    scope.querySelectorAll("table.tx-table").forEach((table) => {
        const headers = Array.from(table.querySelectorAll("thead th")).map((th) =>
            th.textContent.trim()
        );
        if (headers.length === 0) return;

        table.querySelectorAll("tbody tr").forEach((row) => {
            Array.from(row.children).forEach((cell, idx) => {
                if (cell.tagName === "TD" && headers[idx]) {
                    cell.setAttribute("data-label", headers[idx]);
                }
            });
        });
    });
}
