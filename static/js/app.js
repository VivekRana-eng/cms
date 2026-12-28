/* ============================================================================
   PulseCMS — Client-side interactivity (no build step required)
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

    window.PulseCMS = { showToast };

    // Auto-dismiss server-rendered flash toasts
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
    // Mobile sidebar drawer
    // ------------------------------------------------------------------
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebar-backdrop");
    const menuBtn = document.getElementById("mobile-menu-btn");
    if (menuBtn && sidebar && backdrop) {
        const toggle = () => {
            sidebar.classList.toggle("open");
            backdrop.classList.toggle("open");
        };
        menuBtn.addEventListener("click", toggle);
        backdrop.addEventListener("click", toggle);
    }

    // ------------------------------------------------------------------
    // Slugify helper
    // ------------------------------------------------------------------
    function slugify(value) {
        return String(value || "")
            .trim()
            .toLowerCase()
            .replace(/[^a-z0-9\s-]/g, "")
            .replace(/[\s_-]+/g, "-")
            .replace(/^-+|-+$/g, "");
    }

    // Wire up auto-slug generation for any input with [data-slug-source]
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
    // Copy to clipboard buttons
    // ------------------------------------------------------------------
    document.addEventListener("click", async (event) => {
        const btn = event.target.closest("[data-copy]");
        if (!btn) return;
        const text = btn.getAttribute("data-copy") || "";
        try {
            await navigator.clipboard.writeText(text);
            showToast("Public URL copied to clipboard.", "success");
        } catch {
            const ta = document.createElement("textarea");
            ta.value = text;
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            ta.remove();
            showToast("Public URL copied to clipboard.", "success");
        }
    });

    // ------------------------------------------------------------------
    // Reusable Delete Confirmation Modal
    // ------------------------------------------------------------------
    const deleteModal = document.getElementById("delete-modal");
    const deleteForm = document.getElementById("delete-modal-form");
    const deleteTitle = document.getElementById("delete-modal-title");
    const deleteMessage = document.getElementById("delete-modal-message");

    function closeModal(modal) {
        if (modal) modal.classList.remove("open");
    }

    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
        btn.addEventListener("click", () => closeModal(btn.closest(".modal-overlay")));
    });

    document.querySelectorAll(".modal-overlay").forEach((overlay) => {
        overlay.addEventListener("click", (e) => {
            if (e.target === overlay) closeModal(overlay);
        });
    });

    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            document.querySelectorAll(".modal-overlay.open").forEach(closeModal);
        }
    });

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-confirm-delete]");
        if (!trigger || !deleteModal || !deleteForm) return;
        event.preventDefault();
        deleteForm.setAttribute("action", trigger.getAttribute("data-action") || "#");
        deleteTitle.textContent = trigger.getAttribute("data-title") || "Confirm deletion";
        deleteMessage.textContent =
            trigger.getAttribute("data-message") ||
            "This action cannot be undone. Are you sure you want to delete this item?";
        deleteModal.classList.add("open");
    });

    // ------------------------------------------------------------------
    // Edit Category Modal
    // ------------------------------------------------------------------
    const editCatModal = document.getElementById("edit-category-modal");
    const editCatForm = document.getElementById("edit-category-form");
    const editCatName = document.getElementById("edit-cat-name");
    const editCatSlug = document.getElementById("edit-cat-slug");

    document.addEventListener("click", (event) => {
        const trigger = event.target.closest("[data-edit-category]");
        if (!trigger || !editCatModal || !editCatForm) return;
        editCatForm.setAttribute("action", `/categories/${trigger.dataset.id}/edit`);
        editCatName.value = trigger.dataset.name || "";
        editCatSlug.value = trigger.dataset.slug || "";
        editCatModal.classList.add("open");
        editCatName.focus();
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
        s = s.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, url) => {
            return `<img src="${safeUrl(url)}" alt="${alt}">`;
        });
        s = s.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, text, url) => {
            return `<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${text}</a>`;
        });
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

            // Fenced code blocks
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

            if (!line.trim()) {
                i += 1;
                continue;
            }

            // Headings
            const heading = line.match(/^(#{1,6})\s+(.*)$/);
            if (heading) {
                const level = heading[1].length;
                out.push(`<h${level}>${formatInline(heading[2])}</h${level}>`);
                i += 1;
                continue;
            }

            // Horizontal rule
            if (/^(\*{3,}|-{3,}|_{3,})$/.test(line.trim())) {
                out.push("<hr>");
                i += 1;
                continue;
            }

            // Blockquote
            if (line.trim().startsWith(">")) {
                const quoteLines = [];
                while (i < lines.length && lines[i].trim().startsWith(">")) {
                    quoteLines.push(lines[i].replace(/^\s*>\s?/, ""));
                    i += 1;
                }
                out.push(`<blockquote>${quoteLines.map(formatInline).join("<br>")}</blockquote>`);
                continue;
            }

            // Unordered list
            if (/^\s*[-*+]\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*[-*+]\s+/.test(lines[i])) {
                    items.push(`<li>${formatInline(lines[i].replace(/^\s*[-*+]\s+/, ""))}</li>`);
                    i += 1;
                }
                out.push(`<ul>${items.join("")}</ul>`);
                continue;
            }

            // Ordered list
            if (/^\s*\d+\.\s+/.test(line)) {
                const items = [];
                while (i < lines.length && /^\s*\d+\.\s+/.test(lines[i])) {
                    items.push(`<li>${formatInline(lines[i].replace(/^\s*\d+\.\s+/, ""))}</li>`);
                    i += 1;
                }
                out.push(`<ol>${items.join("")}</ol>`);
                continue;
            }

            // Paragraph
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
    // Post Editor: Markdown Toolbar, Live Preview & Word Counter
    // ------------------------------------------------------------------
    const mdTextarea = document.getElementById("post-content");
    const mdPreview = document.getElementById("md-preview");
    const mdPanes = document.getElementById("md-panes");
    const wordCountEl = document.getElementById("md-word-count");

    function updatePreviewAndStats() {
        if (!mdTextarea) return;
        const val = mdTextarea.value;
        if (mdPreview) {
            mdPreview.innerHTML = renderMarkdownPreview(val);
        }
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
        const replacement = `${before}${selected}${after}`;
        mdTextarea.setRangeText(replacement, start, end, "select");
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
                    case "image": openMediaPicker("content"); break;
                }
            });
        });

        document.querySelectorAll("[data-md-mode]").forEach((tab) => {
            tab.addEventListener("click", () => {
                document.querySelectorAll("[data-md-mode]").forEach((t) => t.classList.remove("active"));
                tab.classList.add("active");
                if (mdPanes) {
                    mdPanes.className = `md-panes mode-${tab.getAttribute("data-md-mode")}`;
                }
                updatePreviewAndStats();
            });
        });
    }

    // ------------------------------------------------------------------
    // Featured Image Preview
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
    // Media Picker Modal (inside Post Editor)
    // ------------------------------------------------------------------
    const pickerModal = document.getElementById("media-picker-modal");
    const pickerGrid = document.getElementById("media-picker-grid");
    const pickerUploadInput = document.getElementById("media-picker-upload");
    let pickerTarget = "featured";

    function applyPickedImage(item) {
        if (pickerTarget === "content" && mdTextarea) {
            const snippet = `\n![${item.file_name || "image"}](${item.file_url})\n`;
            const start = mdTextarea.selectionStart;
            const end = mdTextarea.selectionEnd;
            mdTextarea.setRangeText(snippet, start, end, "end");
            mdTextarea.focus();
            updatePreviewAndStats();
            showToast("Image inserted into post content.", "success");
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
            const resp = await fetch("/api/media");
            if (!resp.ok) throw new Error("Failed to load media.");
            const data = await resp.json();
            const items = data.items || [];
            if (!items.length) {
                pickerGrid.innerHTML = '<p class="text-muted">No images uploaded yet. Use the Upload button above.</p>';
                return;
            }
            pickerGrid.innerHTML = "";
            items.forEach((item) => {
                const btn = document.createElement("button");
                btn.type = "button";
                btn.className = "picker-item";
                const img = document.createElement("img");
                img.src = item.file_url;
                img.alt = item.file_name || "Media image";
                const caption = document.createElement("span");
                caption.textContent = item.file_name || "Untitled";
                btn.append(img, caption);
                btn.addEventListener("click", () => applyPickedImage(item));
                pickerGrid.appendChild(btn);
            });
        } catch (err) {
            pickerGrid.innerHTML = `<p class="text-muted">${escapeHtml(err.message)}</p>`;
        }
    }

    function openMediaPicker(target) {
        pickerTarget = target || "featured";
        if (!pickerModal) return;
        pickerModal.classList.add("open");
        loadPickerMedia();
    }

    document.querySelectorAll("[data-open-media-picker]").forEach((btn) => {
        btn.addEventListener("click", () => openMediaPicker(btn.dataset.openMediaPicker));
    });

    if (pickerUploadInput) {
        pickerUploadInput.addEventListener("change", async () => {
            const file = pickerUploadInput.files && pickerUploadInput.files[0];
            if (!file) return;
            const formData = new FormData();
            formData.append("file", file);
            try {
                showToast("Uploading image to Supabase Storage...", "info");
                const resp = await fetch("/api/media/upload", { method: "POST", body: formData });
                const data = await resp.json();
                if (!resp.ok) throw new Error(data.error || "Upload failed.");
                if (data.item) {
                    applyPickedImage(data.item);
                } else {
                    loadPickerMedia();
                }
            } catch (err) {
                showToast(err.message || "Upload failed.", "error");
            } finally {
                pickerUploadInput.value = "";
            }
        });
    }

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
            if (e.target.closest("button") || e.target === fileInput) return;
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
