/* ============================================================================
   F13 CMS — Client-side interactivity (no build step required)
   ============================================================================ */

(function () {
    "use strict";

    // ------------------------------------------------------------------
    // Toast notifications
    // ------------------------------------------------------------------
    function showToast(message, category = "info") {
        let stack = document.getElementById("toast-stack");
        if (!stack) {
            stack = document.createElement("div");
            stack.id = "toast-stack";
            stack.className = "toast-stack";
            document.body.appendChild(stack);
        }
        const toast = document.createElement("div");
        toast.className = `toast toast-${category}`;
        const span = document.createElement("span");
        span.textContent = message;
        const close = document.createElement("button");
        close.className = "toast-close";
        close.type = "button";
        close.setAttribute("aria-label", "Dismiss notification");
        close.textContent = "×";
        close.addEventListener("click", () => toast.remove());
        toast.append(span, close);
        stack.appendChild(toast);
        setTimeout(() => {
            toast.style.opacity = "0";
            toast.style.transition = "opacity 0.25s ease";
            setTimeout(() => toast.remove(), 260);
        }, 4200);
    }

    window.F13CMS = { showToast };

    document.querySelectorAll("[data-auto-dismiss]").forEach((el) => {
        const closeBtn = el.querySelector(".toast-close");
        if (closeBtn) closeBtn.addEventListener("click", () => el.remove());
        setTimeout(() => {
            el.style.opacity = "0";
            el.style.transition = "opacity 0.25s ease";
            setTimeout(() => el.remove(), 260);
        }, 4600);
    });

    // ------------------------------------------------------------------
    // Mobile sidebar drawer (with body scroll lock + Escape close)
    // ------------------------------------------------------------------
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebar-backdrop");
    const menuBtn = document.getElementById("mobile-menu-btn");
    const syncDrawerLock = () => {
        if (!sidebar) return;
        document.body.classList.toggle("drawer-open", sidebar.classList.contains("open"));
    };
    const closeDrawer = () => {
        if (!sidebar || !backdrop) return;
        sidebar.classList.remove("open");
        backdrop.classList.remove("open");
        syncDrawerLock();
    };
    if (menuBtn && sidebar && backdrop) {
        const toggle = () => {
            sidebar.classList.toggle("open");
            backdrop.classList.toggle("open");
            syncDrawerLock();
        };
        menuBtn.addEventListener("click", toggle);
        backdrop.addEventListener("click", closeDrawer);
    }

    // ------------------------------------------------------------------
    // Slugify helper & auto-slug wiring
    // ------------------------------------------------------------------
    function slugify(value) {
        return String(value || "")
            .trim()
            .toLowerCase()
            .replace(/[^a-z0-9\s-]/g, "")
            .replace(/[\s_-]+/g, "-")
            .replace(/^-+|-+$/g, "");
    }

    document.querySelectorAll("[data-slug-target]").forEach((sourceInput) => {
        const targetSelector = sourceInput.getAttribute("data-slug-target");
        const targetInput = document.querySelector(targetSelector);
        if (!targetInput) return;
        const lockMode = sourceInput.getAttribute("data-slug-locked") === "true";
        let manualOverride = lockMode || targetInput.value.trim().length > 0;

        targetInput.addEventListener("input", () => {
            manualOverride = true;
        });

        sourceInput.addEventListener("input", () => {
            if (!manualOverride) {
                targetInput.value = slugify(sourceInput.value);
            }
        });

        const regenBtn = document.querySelector(`[data-slug-regen="${targetSelector}"]`);
        if (regenBtn) {
            regenBtn.addEventListener("click", () => {
                targetInput.value = slugify(sourceInput.value);
                manualOverride = false;
                showToast("Slug regenerated from title.", "info");
            });
        }
    });

    // ------------------------------------------------------------------
    // Copy to clipboard (URLs & API endpoints)
    // ------------------------------------------------------------------
    async function copyText(text, successMsg) {
        try {
            await navigator.clipboard.writeText(text);
        } catch {
            const ta = document.createElement("textarea");
            ta.value = text;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            ta.remove();
        }
        showToast(successMsg || "Copied to clipboard.", "success");
    }

    document.addEventListener("click", (event) => {
        const btn = event.target.closest("[data-copy]");
        if (btn) {
            copyText(btn.getAttribute("data-copy") || "", "Public URL copied to clipboard.");
            return;
        }
        const apiBtn = event.target.closest("[data-copy-api]");
        if (apiBtn) {
            const rel = apiBtn.getAttribute("data-copy-api") || "";
            copyText(`${window.location.origin}${rel}`, "Public JSON API URL copied.");
        }
    });

    // ------------------------------------------------------------------
    // Modal Helpers (automatic body scroll lock for ALL modals, including inline ones)
    // ------------------------------------------------------------------
    function syncModalScrollLock() {
        const anyOpen = Boolean(document.querySelector(".modal-overlay.open"));
        document.body.classList.toggle("modal-open", anyOpen);
    }

    function openModal(modal) {
        if (modal) {
            modal.classList.add("open");
            syncModalScrollLock();
        }
    }

    function closeModal(modal) {
        if (modal) {
            modal.classList.remove("open");
            syncModalScrollLock();
        }
    }

    // Keep body scroll lock in sync even when page-specific scripts toggle .open directly
    if (typeof MutationObserver !== "undefined") {
        const modalObserver = new MutationObserver(syncModalScrollLock);
        document.querySelectorAll(".modal-overlay").forEach((ov) => {
            modalObserver.observe(ov, { attributes: true, attributeFilter: ["class"] });
        });
    }

    document.addEventListener("click", (e) => {
        const opener = e.target.closest("[data-open-modal]");
        if (opener) {
            openModal(document.getElementById(opener.getAttribute("data-open-modal")));
            return;
        }
        const closer = e.target.closest("[data-close-modal]");
        if (closer) {
            closeModal(closer.closest(".modal-overlay"));
        }
    });

    document.querySelectorAll(".modal-overlay").forEach((overlay) => {
        overlay.addEventListener("click", (e) => {
            if (e.target === overlay) closeModal(overlay);
        });
    });

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            document.querySelectorAll(".modal-overlay.open").forEach(closeModal);
            closeDrawer();
        }
    });

    // ------------------------------------------------------------------
    // Delete Confirmation Modal
    // ------------------------------------------------------------------
    const deleteModal = document.getElementById("delete-modal");
    const deleteForm = document.getElementById("delete-modal-form");
    const deleteNext = document.getElementById("delete-modal-next");
    const deleteTitle = document.getElementById("delete-modal-title");
    const deleteMessage = document.getElementById("delete-modal-message");

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-confirm-delete]");
        if (!trigger || !deleteModal || !deleteForm) return;
        event.preventDefault();
        deleteForm.setAttribute("action", trigger.getAttribute("data-action") || "#");
        if (deleteNext) {
            deleteNext.value = trigger.getAttribute("data-next") || "";
        }
        deleteTitle.textContent = trigger.getAttribute("data-title") || "Confirm deletion";
        deleteMessage.textContent =
            trigger.getAttribute("data-message") ||
            "This action cannot be undone. Are you sure you want to delete this item?";
        openModal(deleteModal);
    });

    // ------------------------------------------------------------------
    // Edit Category Modal
    // ------------------------------------------------------------------
    const editCatModal = document.getElementById("edit-category-modal");
    const editCatForm = document.getElementById("edit-category-form");
    const editCatName = document.getElementById("edit-cat-name");
    const editCatSlug = document.getElementById("edit-cat-slug");
    const editCatType = document.getElementById("edit-cat-type");
    const editCatDesc = document.getElementById("edit-cat-desc");
    const editCatOrder = document.getElementById("edit-cat-order");

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-edit-category]");
        if (!trigger || !editCatModal || !editCatForm) return;
        editCatForm.setAttribute("action", `/categories/${trigger.dataset.id}/edit`);
        editCatName.value = trigger.dataset.name || "";
        editCatSlug.value = trigger.dataset.slug || "";
        if (editCatType) editCatType.value = trigger.dataset.sectionType || "general";
        if (editCatDesc) editCatDesc.value = trigger.dataset.description || "";
        if (editCatOrder) editCatOrder.value = trigger.dataset.sortOrder || "0";
        openModal(editCatModal);
        editCatName.focus();
    });

    // ------------------------------------------------------------------
    // Content Block Add / Edit Modal (Sections, Page Builder, Text Library)
    // ------------------------------------------------------------------
    const blockModal = document.getElementById("block-modal");
    const blockForm = document.getElementById("block-modal-form");
    const blockModalTitle = document.getElementById("block-modal-title");
    const blockSubmitBtn = document.getElementById("block-modal-submit");
    const blkPageId = document.getElementById("blk-page-id");
    const blkTitle = document.getElementById("blk-title");
    const blkSubtitle = document.getElementById("blk-subtitle");
    const blkContent = document.getElementById("blk-content");
    const blkMediaUrl = document.getElementById("blk-media-url");
    const blkMediaGroup = document.getElementById("blk-media-group");
    const blkMediaLabel = document.getElementById("blk-media-label");
    const blkThumbGroup = document.getElementById("blk-thumb-group");
    const blkThumbUrl = document.getElementById("blk-thumb-url");
    const blkCtaGroup = document.getElementById("blk-cta-group");
    const blkCtaLabel = document.getElementById("blk-cta-label");
    const blkCtaUrl = document.getElementById("blk-cta-url");
    const blkContactGroup = document.getElementById("blk-contact-group");
    const blkEmail = document.getElementById("blk-email");
    const blkPhone = document.getElementById("blk-phone");
    const blkLocation = document.getElementById("blk-location");
    const blkCategory = document.getElementById("blk-category");
    const blkBadge = document.getElementById("blk-badge");
    const blkStatus = document.getElementById("blk-status");
    const defaultPageId = blkPageId ? blkPageId.value : "";
    const defaultCategory = blkCategory ? blkCategory.value : "";

    function syncBlockFieldVisibility() {
        if (!blockForm) return;
        const checked = blockForm.querySelector('input[name="block_type"]:checked');
        const type = checked ? checked.value : "text";
        const needsMedia = ["image", "video", "card"].includes(type);
        const needsThumb = type === "video";
        const needsCta = ["button", "card", "text", "contact_info"].includes(type);
        const needsContact = ["contact_info", "card"].includes(type);

        if (blkMediaGroup) blkMediaGroup.style.display = needsMedia ? "" : "none";
        if (blkThumbGroup) blkThumbGroup.style.display = needsThumb ? "" : "none";
        if (blkCtaGroup) blkCtaGroup.style.display = needsCta ? "" : "none";
        if (blkContactGroup) blkContactGroup.style.display = needsContact ? "" : "none";
        if (blkMediaLabel) {
            if (type === "image") blkMediaLabel.textContent = "Image URL";
            else if (type === "video") blkMediaLabel.textContent = "Video URL (MP4 / YouTube / Vimeo)";
            else blkMediaLabel.textContent = "Image or Video URL (Optional)";
        }
    }

    if (blockForm) {
        blockForm.querySelectorAll('input[name="block_type"]').forEach((radio) => {
            radio.addEventListener("change", syncBlockFieldVisibility);
        });
    }

    document.addEventListener("click", (event) => {
        const addBtn = event.target.closest("[data-open-block-modal]");
        if (addBtn && blockModal && blockForm) {
            const type = addBtn.getAttribute("data-open-block-modal") || "text";
            blockForm.setAttribute("action", "/blocks/new");
            blockModalTitle.textContent = `Add ${type.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase())} Block`;
            blockSubmitBtn.textContent = "Add Block";
            if (blkPageId) blkPageId.value = defaultPageId;
            if (blkCategory) blkCategory.value = defaultCategory;
            if (blkTitle) blkTitle.value = "";
            if (blkSubtitle) blkSubtitle.value = "";
            if (blkContent) blkContent.value = "";
            if (blkMediaUrl) blkMediaUrl.value = "";
            if (blkThumbUrl) blkThumbUrl.value = "";
            if (blkCtaLabel) blkCtaLabel.value = "";
            if (blkCtaUrl) blkCtaUrl.value = "";
            if (blkEmail) blkEmail.value = "";
            if (blkPhone) blkPhone.value = "";
            if (blkLocation) blkLocation.value = "";
            if (blkBadge) blkBadge.value = "";
            if (blkStatus) blkStatus.value = "published";
            const radio = blockForm.querySelector(`input[name="block_type"][value="${type}"]`);
            if (radio) radio.checked = true;
            syncBlockFieldVisibility();
            openModal(blockModal);
            return;
        }

        const editBtn = event.target.closest("[data-edit-block]");
        if (editBtn && blockModal && blockForm) {
            const d = editBtn.dataset;
            blockForm.setAttribute("action", `/blocks/${d.id}/edit`);
            blockModalTitle.textContent = "Edit Content Block";
            blockSubmitBtn.textContent = "Save Changes";
            if (blkPageId) blkPageId.value = d.pageId || "";
            if (blkCategory) blkCategory.value = d.category || "";
            if (blkTitle) blkTitle.value = d.title || "";
            if (blkSubtitle) blkSubtitle.value = d.subtitle || "";
            if (blkContent) blkContent.value = d.content || "";
            if (blkMediaUrl) blkMediaUrl.value = d.mediaUrl || "";
            if (blkThumbUrl) blkThumbUrl.value = d.thumbnailUrl || "";
            if (blkCtaLabel) blkCtaLabel.value = d.ctaLabel || "";
            if (blkCtaUrl) blkCtaUrl.value = d.ctaUrl || "";
            if (blkEmail) blkEmail.value = d.email || "";
            if (blkPhone) blkPhone.value = d.phone || "";
            if (blkLocation) blkLocation.value = d.location || "";
            if (blkBadge) blkBadge.value = d.badge || "";
            if (blkStatus) blkStatus.value = d.status || "published";
            const radio = blockForm.querySelector(`input[name="block_type"][value="${d.blockType || "text"}"]`);
            if (radio) radio.checked = true;
            syncBlockFieldVisibility();
            openModal(blockModal);
        }
    });

    // ------------------------------------------------------------------
    // Safe Lightweight Markdown Preview Renderer (XSS-safe)
    // ------------------------------------------------------------------
    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function safeUrl(url) {
        const trimmed = String(url || "").trim();
        if (/^(https?:\/\/|mailto:)/i.test(trimmed)) return escapeHtml(trimmed);
        return "#";
    }

    function formatInline(raw) {
        let s = escapeHtml(raw);
        s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
        s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, url) => `<img src="${safeUrl(url)}" alt="${alt}">`);
        s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, text, url) => `<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${text}</a>`);
        s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
        s = s.replace(/__([^_]+)__/g, "<strong>$1</strong>");
        s = s.replace(/\*([^*]+)\*/g, "<em>$1</em>");
        s = s.replace(/_([^_]+)_/g, "<em>$1</em>");
        s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
        return s;
    }

    function renderMarkdownPreview(src) {
        if (!src || !src.trim()) {
            return '<p class="empty-preview">Start writing Markdown to see a live preview...</p>';
        }
        const lines = src.replace(/\r\n/g, "\n").split("\n");
        const out = [];
        let i = 0;

        while (i < lines.length) {
            const line = lines[i];
            if (line.trim().startsWith("```")) {
                const lang = line.trim().slice(3).trim();
                const code = [];
                i += 1;
                while (i < lines.length && !lines[i].trim().startsWith("```")) {
                    code.push(escapeHtml(lines[i]));
                    i += 1;
                }
                i += 1;
                const cls = lang ? ` class="language-${escapeHtml(lang)}"` : "";
                out.push(`<pre><code${cls}>${code.join("\n")}</code></pre>`);
                continue;
            }
            if (!line.trim()) { i += 1; continue; }
            const heading = line.match(/^(#{1,6})\s+(.*)$/);
            if (heading) {
                const level = heading[1].length;
                out.push(`<h${level}>${formatInline(heading[2])}</h${level}>`);
                i += 1;
                continue;
            }
            if (/^(\*{3,}|-{3,}|_{3,})$/.test(line.trim())) { out.push("<hr>"); i += 1; continue; }
            if (line.trim().startsWith(">")) {
                const q = [];
                while (i < lines.length && lines[i].trim().startsWith(">")) {
                    q.push(lines[i].replace(/^\s*>\s?/, ""));
                    i += 1;
                }
                out.push(`<blockquote>${q.map(formatInline).join("<br>")}</blockquote>`);
                continue;
            }
            if (/^\s*[-*+]\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
                    items.push(`<li>${formatInline(lines[i].replace(/^\s*[-*+]\s+/, ""))}</li>`);
                    i += 1;
                }
                out.push(`<ul>${items.join("")}</ul>`);
                continue;
            }
            if (/^\s*\d+\.\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                    items.push(`<li>${formatInline(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
                    i += 1;
                }
                out.push(`<ol>${items.join("")}</ol>`);
                continue;
            }
            const para = [];
            while (
                i < lines.length &&
                lines[i].trim() &&
                !lines[i].trim().startsWith("```") &&
                !/^(#{1,6})\s+/.test(lines[i]) &&
                !lines[i].trim().startsWith(">") &&
                !/^\s*[-*+]\s+/.test(lines[i]) &&
                !/^\s*\d+\.\s+/.test(lines[i])
            ) {
                para.push(formatInline(lines[i]));
                i += 1;
            }
            out.push(`<p>${para.join("<br>")}</p>`);
        }
        return out.join("\n");
    }

    // ------------------------------------------------------------------
    // Post Editor Markdown Toolbar & Live Preview
    // ------------------------------------------------------------------
    const mdTextarea = document.getElementById("post-content");
    const mdPreview = document.getElementById("md-preview");
    const mdPanes = document.getElementById("md-panes");
    const wordCountEl = document.getElementById("md-word-count");

    function updatePreviewAndStats() {
        if (!mdTextarea) return;
        const val = mdTextarea.value;
        if (mdPreview) mdPreview.innerHTML = renderMarkdownPreview(val);
        if (wordCountEl) {
            const words = val.trim() ? val.trim().split(/\s+/).length : 0;
            wordCountEl.textContent = `${words} ${words === 1 ? "word" : "words"} · ${val.length} chars`;
        }
    }

    function insertAroundSelection(before, after, placeholder) {
        if (!mdTextarea) return;
        const start = mdTextarea.selectionStart;
        const end = mdTextarea.selectionEnd;
        const selected = mdTextarea.value.slice(start, end) || placeholder;
        mdTextarea.setRangeText(`${before}${selected}${after}`, start, end, "select");
        mdTextarea.focus();
        updatePreviewAndStats();
    }

    if (mdTextarea) {
        mdTextarea.addEventListener("input", updatePreviewAndStats);
        updatePreviewAndStats();

        document.querySelectorAll("[data-md-action]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const action = btn.getAttribute("data-md-action");
                switch (action) {
                    case "bold": insertAroundSelection("**", "**", "bold text"); break;
                    case "italic": insertAroundSelection("*", "*", "italic text"); break;
                    case "h2": insertAroundSelection("\n## ", "\n", "Section Heading"); break;
                    case "h3": insertAroundSelection("\n### ", "\n", "Subheading"); break;
                    case "quote": insertAroundSelection("\n> ", "\n", "Quote text"); break;
                    case "code": insertAroundSelection("`", "`", "code"); break;
                    case "codeblock": insertAroundSelection("\n```\n", "\n```\n", "// code here"); break;
                    case "ul": insertAroundSelection("\n- ", "", "List item"); break;
                    case "ol": insertAroundSelection("\n1. ", "", "List item"); break;
                    case "link": insertAroundSelection("[", "](https://example.com)", "link text"); break;
                    case "hr": insertAroundSelection("\n---\n", "", ""); break;
                    case "image": openMediaPicker("content", "image"); break;
                }
            });
        });

        document.querySelectorAll("[data-md-mode]").forEach((tab) => {
            tab.addEventListener("click", () => {
                document.querySelectorAll("[data-md-mode]").forEach((t) => t.classList.remove("active"));
                tab.classList.add("active");
                if (mdPanes) mdPanes.className = `md-panes mode-${tab.getAttribute("data-md-mode")}`;
                updatePreviewAndStats();
            });
        });
    }

    // ------------------------------------------------------------------
    // Featured Image Preview (Post Editor)
    // ------------------------------------------------------------------
    const featuredInput = document.getElementById("featured_image_url");
    const featuredPreview = document.getElementById("featured-image-preview");

    function refreshFeaturedPreview() {
        if (!featuredInput || !featuredPreview) return;
        const url = featuredInput.value.trim();
        if (url && /^https?:\/\//i.test(url)) {
            featuredPreview.innerHTML = "";
            const img = document.createElement("img");
            img.src = url;
            img.alt = "Featured image preview";
            img.onerror = () => {
                featuredPreview.innerHTML = "<span>Unable to load image preview</span>";
            };
            featuredPreview.appendChild(img);
        } else {
            featuredPreview.innerHTML = "<span>No featured image selected</span>";
        }
    }

    if (featuredInput) {
        featuredInput.addEventListener("input", refreshFeaturedPreview);
        refreshFeaturedPreview();
    }

    // ------------------------------------------------------------------
    // Global Media Picker Modal (Images + Videos + Inline Upload)
    // ------------------------------------------------------------------
    const pickerModal = document.getElementById("media-picker-modal");
    const pickerGrid = document.getElementById("media-picker-grid");
    const pickerUploadInput = document.getElementById("media-picker-upload");
    let pickerTarget = "featured";
    let pickerFilter = "";

    function applyPickedItem(item) {
        if (pickerTarget === "content" && mdTextarea) {
            const snippet = `\n![${item.file_name || "image"}](${item.file_url})\n`;
            mdTextarea.setRangeText(snippet, mdTextarea.selectionStart, mdTextarea.selectionEnd, "end");
            mdTextarea.focus();
            updatePreviewAndStats();
            showToast("Media inserted into post content.", "success");
        } else if (pickerTarget === "block_media" && blkMediaUrl) {
            blkMediaUrl.value = item.file_url || "";
            showToast("Media URL selected for this block.", "success");
        } else if (featuredInput) {
            featuredInput.value = item.file_url || "";
            refreshFeaturedPreview();
            showToast("Featured image updated.", "success");
        }
        closeModal(pickerModal);
    }

    async function loadPickerMedia() {
        if (!pickerGrid) return;
        pickerGrid.innerHTML = '<p class="text-muted">Loading media from Supabase...</p>';
        try {
            const qs = pickerFilter ? `?type=${encodeURIComponent(pickerFilter)}` : "";
            const resp = await fetch(`/api/media${qs}`);
            if (!resp.ok) throw new Error("Failed to load media.");
            const data = await resp.json();
            const items = data.items || [];
            if (!items.length) {
                pickerGrid.innerHTML = '<p class="text-muted">No matching items yet. Use Upload File above or add a Video URL in Media Library.</p>';
                return;
            }
            pickerGrid.innerHTML = "";
            items.forEach((item) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "picker-item";
                if (item.media_type === "video") {
                    const box = document.createElement("div");
                    box.className = "picker-video-thumb";
                    box.textContent = "▶ Video";
                    btn.appendChild(box);
                } else {
                    const img = document.createElement("img");
                    img.src = item.file_url;
                    img.alt = item.file_name || "Media";
                    btn.appendChild(img);
                }
                const caption = document.createElement("span");
                caption.textContent = item.file_name || "Untitled";
                btn.appendChild(caption);
                btn.addEventListener("click", () => applyPickedItem(item));
                pickerGrid.appendChild(btn);
            });
        } catch (err) {
            pickerGrid.innerHTML = `<p class="text-muted">${escapeHtml(err.message)}</p>`;
        }
    }

    function openMediaPicker(target, initialFilter = "") {
        pickerTarget = target || "featured";
        pickerFilter = initialFilter || "";
        document.querySelectorAll("[data-picker-filter]").forEach((t) => {
            t.classList.toggle("active", (t.dataset.pickerFilter || "") === pickerFilter);
        });
        openModal(pickerModal);
        loadPickerMedia();
    }

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-open-media-picker]");
        if (trigger) {
            let filter = "";
            if (trigger.dataset.openMediaPicker === "block_media" && blockForm) {
                const checked = blockForm.querySelector('input[name="block_type"]:checked');
                if (checked && (checked.value === "image" || checked.value === "video")) {
                    filter = checked.value;
                }
            } else if (trigger.dataset.openMediaPicker === "featured") {
                filter = "image";
            }
            openMediaPicker(trigger.dataset.openMediaPicker, filter);
            return;
        }
        const filterBtn = event.target.closest("[data-picker-filter]");
        if (filterBtn) {
            pickerFilter = filterBtn.dataset.pickerFilter || "";
            document.querySelectorAll("[data-picker-filter]").forEach((t) => t.classList.remove("active"));
            filterBtn.classList.add("active");
            loadPickerMedia();
        }
    });

    if (pickerUploadInput) {
        pickerUploadInput.addEventListener("change", async () => {
            const file = pickerUploadInput.files && pickerUploadInput.files[0];
            if (!file) return;
            const formData = new FormData();
            formData.append("file", file);
            if (blkCategory && blkCategory.value && pickerTarget === "block_media") {
                formData.append("category", blkCategory.value);
            }
            try {
                showToast("Uploading file to Supabase Storage...", "info");
                const resp = await fetch("/api/media/upload", { method: "POST", body: formData });
                const data = await resp.json();
                if (!resp.ok) throw new Error(data.error || "Upload failed.");
                if (data.item) applyPickedItem(data.item);
                else loadPickerMedia();
            } catch (err) {
                showToast(err.message || "Upload failed.", "error");
            } finally {
                pickerUploadInput.value = "";
            }
        });
    }

    // ------------------------------------------------------------------
    // Staff Management: Password Generator, Copy Credentials & Role Presets
    // ------------------------------------------------------------------
    const ROLE_PRESETS = {
        admin: {
            can_add: true, can_edit: true, can_delete: true, can_publish: true,
            can_upload_media: true, can_manage_categories: true, can_manage_staff: true,
        },
        hr: {
            can_add: true, can_edit: true, can_delete: false, can_publish: false,
            can_upload_media: true, can_manage_categories: false, can_manage_staff: true,
        },
        editor: {
            can_add: true, can_edit: true, can_delete: false, can_publish: false,
            can_upload_media: true, can_manage_categories: false, can_manage_staff: false,
        },
    };

    function generatePassword(length = 14) {
        const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789!@#$%^&*";
        const buf = new Uint32Array(length);
        (window.crypto || window.msCrypto).getRandomValues(buf);
        return Array.from(buf, (n) => chars[n % chars.length]).join("");
    }

    document.addEventListener("click", (event) => {
        const genBtn = event.target.closest("[data-generate-password]");
        if (genBtn) {
            const target = document.querySelector(genBtn.getAttribute("data-generate-password"));
            if (target) {
                target.value = generatePassword(14);
                target.type = "text";
                showToast("Strong password generated!", "info");
            }
            return;
        }
        const copyCredBtn = event.target.closest("[data-copy-credentials]");
        if (copyCredBtn) {
            const emailEl = document.querySelector(copyCredBtn.getAttribute("data-email-src"));
            const passEl = document.querySelector(copyCredBtn.getAttribute("data-pass-src"));
            const email = emailEl ? emailEl.value.trim() : "";
            const pass = passEl ? passEl.value.trim() : "";
            if (!email || !pass) {
                showToast("Enter email and generate a password first.", "error");
                return;
            }
            copyText(
                `F13 CMS Login\nURL: ${window.location.origin}/login\nEmail: ${email}\nPassword: ${pass}`,
                "Login credentials copied!"
            );
            return;
        }
        const editUserBtn = event.target.closest("[data-edit-user]");
        if (editUserBtn) {
            const modal = document.getElementById("edit-user-modal");
            const form = document.getElementById("edit-user-form");
            const emailTxt = document.getElementById("edit-user-email");
            const roleSel = document.getElementById("edit-user-role");
            const permsWrap = document.getElementById("edit-user-perms");
            if (!modal || !form) return;
            form.setAttribute("action", `/users/${editUserBtn.dataset.id}/role`);
            if (emailTxt) emailTxt.textContent = editUserBtn.dataset.email || "";
            if (roleSel) roleSel.value = editUserBtn.dataset.role || "editor";
            try {
                const parsed = JSON.parse(editUserBtn.dataset.perms || "{}");
                if (permsWrap) {
                    permsWrap.querySelectorAll("input[data-perm-key]").forEach((cb) => {
                        cb.checked = Boolean(parsed[cb.dataset.permKey]);
                    });
                }
            } catch { /* ignore */ }
            openModal(modal);
        }
    });

    document.querySelectorAll("select[data-role-preset]").forEach((sel) => {
        sel.addEventListener("change", () => {
            const wrap = document.querySelector(sel.getAttribute("data-role-preset"));
            const preset = ROLE_PRESETS[sel.value];
            if (!wrap || !preset) return;
            wrap.querySelectorAll("input[data-perm-key]").forEach((cb) => {
                if (cb.dataset.permKey in preset) cb.checked = preset[cb.dataset.permKey];
            });
        });
    });

    // ------------------------------------------------------------------
    // Lazy click-to-play YouTube / Video Facades (fast initial paint)
    // ------------------------------------------------------------------
    document.addEventListener("click", (event) => {
        const facade = event.target.closest(".video-facade");
        if (!facade) return;
        const embedUrl = facade.getAttribute("data-embed-url");
        if (!embedUrl) return;
        const iframe = document.createElement("iframe");
        iframe.src = `${embedUrl}${embedUrl.includes("?") ? "&" : "?"}autoplay=1`;
        iframe.title = facade.getAttribute("aria-label") || "Video player";
        iframe.setAttribute("frameborder", "0");
        iframe.setAttribute("allow", "autoplay; encrypted-media; picture-in-picture; fullscreen");
        iframe.setAttribute("allowfullscreen", "true");
        iframe.style.width = "100%";
        iframe.style.height = "100%";
        facade.replaceWith(iframe);
    });

    // ------------------------------------------------------------------
    // Drag-and-Drop Upload Zone (Media Library page)
    // ------------------------------------------------------------------
    const dropzone = document.getElementById("media-dropzone");
    const fileInput = document.getElementById("media-file-input");
    const uploadForm = document.getElementById("media-upload-form");
    const uploadBtnLabel = document.getElementById("media-upload-label");

    if (dropzone && fileInput && uploadForm) {
        const submitFile = () => {
            if (fileInput.files && fileInput.files.length > 0) {
                if (uploadBtnLabel) {
                    uploadBtnLabel.textContent = `Uploading ${fileInput.files[0].name}...`;
                }
                uploadForm.submit();
            }
        };

        dropzone.addEventListener("click", (e) => {
            if (e.target.closest("button") || e.target.closest("select") || e.target === fileInput) return;
            fileInput.click();
        });

        fileInput.addEventListener("change", submitFile);

        ["dragenter", "dragover"].forEach((evt) => {
            dropzone.addEventListener(evt, (e) => {
                e.preventDefault();
                dropzone.classList.add("dragover");
            });
        });

        ["dragleave", "drop"].forEach((evt) => {
            dropzone.addEventListener(evt, (e) => {
                e.preventDefault();
                dropzone.classList.remove("dragover");
            });
        });

        dropzone.addEventListener("drop", (e) => {
            const files = e.dataTransfer && e.dataTransfer.files;
            if (files && files.length > 0) {
                fileInput.files = files;
                submitFile();
            }
        });
    }
})();
