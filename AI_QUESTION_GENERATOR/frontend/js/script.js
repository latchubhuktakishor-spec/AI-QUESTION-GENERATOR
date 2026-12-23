/* ==========================================================================
   AI-Based Question Paper Generator — Frontend JavaScript
   Plain vanilla JS (no React/Node/frameworks).
   Uses same-origin fetch() with credentials: "same-origin" so Flask session
   cookies always travel reliably with every request.
   ========================================================================== */

(function () {
    "use strict";

    // =========================================================================
    // 1. Shared Helpers
    // =========================================================================

    function escapeHtml(text) {
        if (text === null || text === undefined) return "";
        return String(text)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function showAlert(boxId, message, type = "info") {
        const el = document.getElementById(boxId);
        if (!el) return;
        el.className = `alert alert-${type}`;
        if (Array.isArray(message)) {
            el.innerHTML = message.map((m) => `<div>${escapeHtml(m)}</div>`).join("");
        } else {
            el.textContent = message;
        }
        el.classList.remove("hidden");
    }

    function hideAlert(boxId) {
        const el = document.getElementById(boxId);
        if (el) el.classList.add("hidden");
    }

    function getQueryParam(name) {
        return new URLSearchParams(window.location.search).get(name);
    }

    /**
     * Wrapper around fetch() that always sends session cookies and returns
     * clear, human-readable error messages instead of generic "Request Failed".
     */
    async function apiFetch(url, options = {}) {
        const fetchOptions = {
            credentials: "same-origin",
            ...options,
        };

        if (fetchOptions.body && !(fetchOptions.body instanceof FormData)) {
            fetchOptions.headers = {
                "Content-Type": "application/json",
                ...(fetchOptions.headers || {}),
            };
            if (typeof fetchOptions.body !== "string") {
                fetchOptions.body = JSON.stringify(fetchOptions.body);
            }
        }

        let response;
        try {
            response = await fetch(url, fetchOptions);
        } catch (_networkError) {
            throw new Error(
                "Could not connect to the Flask backend server. Make sure 'python backend/app.py' is running."
            );
        }

        const contentType = response.headers.get("content-type") || "";
        let data = null;
        if (contentType.includes("application/json")) {
            try {
                data = await response.json();
            } catch (_parseError) {
                data = null;
            }
        }

        if (!response.ok) {
            const serverMsg = (data && (data.error || data.message)) || "";
            if (serverMsg) {
                throw new Error(serverMsg);
            }
            if (response.status === 401) {
                throw new Error("Your session has expired or you are not logged in. Please log in again.");
            }
            if (response.status === 403) {
                throw new Error("Access denied (HTTP 403). You do not have permission for this action.");
            }
            if (response.status === 404) {
                throw new Error("The requested resource or endpoint was not found.");
            }
            throw new Error(`Server returned an unexpected error (HTTP ${response.status}).`);
        }

        return data;
    }

    function openModal(id) {
        const el = document.getElementById(id);
        if (el) el.classList.remove("hidden");
    }

    function closeModal(id) {
        const el = document.getElementById(id);
        if (el) el.classList.add("hidden");
    }

    function initModalClosers() {
        document.querySelectorAll("[data-close-modal]").forEach((btn) => {
            btn.addEventListener("click", () => closeModal(btn.getAttribute("data-close-modal")));
        });
        document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
            backdrop.addEventListener("click", (e) => {
                if (e.target === backdrop) backdrop.classList.add("hidden");
            });
        });
    }

    function initLogoutButton() {
        const logoutBtn = document.getElementById("logoutBtn");
        if (!logoutBtn) return;
        logoutBtn.addEventListener("click", async () => {
            try {
                const res = await apiFetch("/api/auth/logout", { method: "POST" });
                window.location.href = (res && res.redirect) || "/index.html";
            } catch (err) {
                showAlert("alertBox", err.message, "error");
            }
        });
    }

    function isValidEmail(email) {
        return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email);
    }

    /**
     * Equal unit-wise marks distribution (JavaScript side).
     * Mirrors backend paper_generator.calculate_equal_distribution().
     */
    function calculateEqualDistributionJS(totalMarks, units) {
        const total = parseInt(totalMarks, 10);
        if (!total || total <= 0 || !units || units.length === 0) return [];
        const n = units.length;
        const base = Math.floor(total / n);
        const remainder = total % n;
        return units.map((u, idx) => ({
            unit_id: u.id,
            unit_number: u.unit_number,
            unit_name: u.unit_name,
            question_count: u.question_count || 0,
            allocated_marks: base + (idx < remainder ? 1 : 0),
        }));
    }

    // =========================================================================
    // 2. Teacher Login & Registration
    // =========================================================================

    function initTeacherLogin() {
        const form = document.getElementById("teacherLoginForm");
        if (!form) return;

        if (getQueryParam("registered") === "1") {
            showAlert("alertBox", "Registration successful! You can now log in with your teacher account.", "success");
        }

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const identifier = document.getElementById("teacherIdentifier").value.trim();
            const password = document.getElementById("teacherPassword").value;
            const btn = document.getElementById("loginBtn");

            if (!identifier) {
                return showAlert("alertBox", "Please enter your email or username.", "error");
            }
            if (!password) {
                return showAlert("alertBox", "Please enter your password.", "error");
            }

            btn.disabled = true;
            btn.textContent = "Logging in...";
            try {
                const res = await apiFetch("/api/auth/teacher/login", {
                    method: "POST",
                    body: { identifier, password },
                });
                window.location.href = (res && res.redirect) || "/dashboard.html";
            } catch (err) {
                showAlert("alertBox", err.message, "error");
                btn.disabled = false;
                btn.textContent = "Login";
            }
        });
    }

    function initTeacherRegister() {
        const form = document.getElementById("teacherRegisterForm");
        if (!form) return;

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const full_name = document.getElementById("fullName").value.trim();
            const email = document.getElementById("email").value.trim();
            const username = document.getElementById("username").value.trim();
            const password = document.getElementById("password").value;
            const confirm_password = document.getElementById("confirmPassword").value;
            const btn = document.getElementById("registerBtn");

            if (full_name.length < 2) {
                return showAlert("alertBox", "Please enter your full name (at least 2 characters).", "error");
            }
            if (!isValidEmail(email)) {
                return showAlert("alertBox", "Please enter a valid email address.", "error");
            }
            if (!/^[A-Za-z0-9_.-]{3,30}$/.test(username)) {
                return showAlert("alertBox", "Username must be 3-30 characters (letters, numbers, ., _, -).", "error");
            }
            if (password.length < 6) {
                return showAlert("alertBox", "Password must be at least 6 characters long.", "error");
            }
            if (password !== confirm_password) {
                return showAlert("alertBox", "Password and Confirm Password do not match.", "error");
            }

            btn.disabled = true;
            btn.textContent = "Creating account...";
            try {
                const res = await apiFetch("/api/auth/teacher/register", {
                    method: "POST",
                    body: { full_name, email, username, password, confirm_password },
                });
                window.location.href = (res && res.redirect) || "/teacher_login.html?registered=1";
            } catch (err) {
                showAlert("alertBox", err.message, "error");
                btn.disabled = false;
                btn.textContent = "Register Teacher Account";
            }
        });
    }

    // =========================================================================
    // 3. Admin Login & Protected Admin Registration
    // =========================================================================

    function initAdminLogin() {
        const form = document.getElementById("adminLoginForm");
        if (!form) return;

        if (getQueryParam("registered") === "1") {
            showAlert("alertBox", "Administrator account created successfully! Please sign in below.", "success");
        }

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const username = document.getElementById("adminUsername").value.trim();
            const password = document.getElementById("adminPassword").value;
            const btn = document.getElementById("adminLoginBtn");

            if (!username) {
                return showAlert("alertBox", "Please enter your admin username.", "error");
            }
            if (!password) {
                return showAlert("alertBox", "Please enter your password.", "error");
            }

            btn.disabled = true;
            btn.textContent = "Signing in...";
            try {
                const res = await apiFetch("/api/auth/admin/login", {
                    method: "POST",
                    body: { username, password },
                });
                window.location.href = (res && res.redirect) || "/admin.html";
            } catch (err) {
                showAlert("alertBox", err.message, "error");
                btn.disabled = false;
                btn.textContent = "Admin Login";
            }
        });
    }

    async function initAdminRegister() {
        const form = document.getElementById("adminRegisterForm");
        if (!form) return;

        const banner = document.getElementById("adminSetupBanner");
        const codeGroup = document.getElementById("adminCodeGroup");
        let requireCode = false;

        try {
            const status = await apiFetch("/api/auth/admin-setup-status");
            if (status.is_teacher_logged_in) {
                window.location.href = "/dashboard.html?error=access_denied";
                return;
            }
            if (!status.has_admin) {
                banner.className = "alert alert-info";
                banner.textContent =
                    "Initial Administrator Setup: No admin account exists yet. You can create the first administrator account now.";
                codeGroup.classList.add("hidden");
                requireCode = false;
            } else if (status.is_admin_logged_in) {
                banner.className = "alert alert-success";
                banner.textContent =
                    "Authorized Admin Session: You are logged in as an administrator and can register another admin account.";
                codeGroup.classList.add("hidden");
                requireCode = false;
            } else {
                banner.className = "alert alert-warning";
                banner.textContent =
                    "Protected Registration: An administrator already exists. Enter the Admin Authorization Code (printed in the Flask server terminal) or log in as an existing admin.";
                codeGroup.classList.remove("hidden");
                requireCode = true;
            }
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const full_name = document.getElementById("adminName").value.trim();
            const email = document.getElementById("adminEmail").value.trim();
            const username = document.getElementById("adminUsername").value.trim();
            const password = document.getElementById("adminPassword").value;
            const confirm_password = document.getElementById("adminConfirmPassword").value;
            const admin_code = document.getElementById("adminCode").value.trim();
            const btn = document.getElementById("adminRegisterBtn");

            if (full_name.length < 2) {
                return showAlert("alertBox", "Please enter the administrator's full name.", "error");
            }
            if (!isValidEmail(email)) {
                return showAlert("alertBox", "Please enter a valid email address.", "error");
            }
            if (!/^[A-Za-z0-9_.-]{3,30}$/.test(username)) {
                return showAlert("alertBox", "Username must be 3-30 characters (letters, numbers, ., _, -).", "error");
            }
            if (password.length < 6) {
                return showAlert("alertBox", "Password must be at least 6 characters long.", "error");
            }
            if (password !== confirm_password) {
                return showAlert("alertBox", "Password and Confirm Password do not match.", "error");
            }
            if (requireCode && !admin_code) {
                return showAlert("alertBox", "Please enter the Admin Authorization Code.", "error");
            }

            btn.disabled = true;
            btn.textContent = "Registering...";
            try {
                const res = await apiFetch("/api/auth/admin/register", {
                    method: "POST",
                    body: { full_name, email, username, password, confirm_password, admin_code },
                });
                window.location.href = (res && res.redirect) || "/admin_login.html?registered=1";
            } catch (err) {
                showAlert("alertBox", err.message, "error");
                btn.disabled = false;
                btn.textContent = "Register Administrator";
            }
        });
    }

    // =========================================================================
    // 4. Teacher Dashboard
    // =========================================================================

    async function initTeacherDashboard() {
        const welcomeHeading = document.getElementById("welcomeHeading");
        if (!welcomeHeading) return;

        if (getQueryParam("error") === "access_denied") {
            showAlert(
                "alertBox",
                "Access denied. Teachers are not allowed to open administrator pages or perform admin actions.",
                "error"
            );
        }

        try {
            const data = await apiFetch("/api/teacher/dashboard");
            welcomeHeading.textContent = `Welcome, ${data.teacher.full_name}!`;
            document.getElementById("statSubjects").textContent = data.available_subjects.length;
            document.getElementById("statPapers").textContent = data.total_papers;

            const readyCount = data.available_subjects.filter(
                (s) => s.unit_count > 0 && s.question_count > 0
            ).length;
            document.getElementById("statReadySubjects").textContent = readyCount;

            renderDashboardSubjects(data.available_subjects);
            renderDashboardPapers(data.all_papers);
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    function renderDashboardSubjects(subjects) {
        const container = document.getElementById("subjectsContainer");
        if (!subjects || subjects.length === 0) {
            container.innerHTML =
                '<div class="empty-state">No subjects uploaded yet. Ask your administrator to upload a syllabus PDF.</div>';
            return;
        }
        const rows = subjects
            .map((s) => {
                const statusBadge =
                    s.unit_count > 0 && s.question_count > 0
                        ? '<span class="auth-badge badge-green">Ready</span>'
                        : s.unit_count > 0
                        ? '<span class="auth-badge badge-yellow">Needs Questions</span>'
                        : '<span class="auth-badge badge-red">Needs Syllabus</span>';
                return `
                    <tr>
                        <td><strong>${escapeHtml(s.subject_name)}</strong><br><span class="text-muted">${escapeHtml(s.subject_code)}</span></td>
                        <td>${escapeHtml(s.college_name)}</td>
                        <td>${escapeHtml(s.branch)} / ${escapeHtml(s.semester)}</td>
                        <td>${s.unit_count} unit(s)</td>
                        <td>${s.question_count} question(s)</td>
                        <td>${statusBadge}</td>
                        <td><a href="/generate.html?subject_id=${s.id}" class="btn btn-outline btn-sm">Generate</a></td>
                    </tr>
                `;
            })
            .join("");

        container.innerHTML = `
            <table>
                <thead>
                    <tr>
                        <th>Subject</th>
                        <th>College</th>
                        <th>Branch / Sem</th>
                        <th>Units</th>
                        <th>Questions</th>
                        <th>Status</th>
                        <th>Action</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        `;
    }

    function renderDashboardPapers(papers) {
        const container = document.getElementById("myPapersContainer");
        const countLabel = document.getElementById("papersCountLabel");
        if (countLabel) countLabel.textContent = `${papers.length} paper(s)`;

        if (!papers || papers.length === 0) {
            container.innerHTML =
                '<div class="empty-state">You have not generated any question papers yet. Click <strong>Generate Question Paper</strong> to get started.</div>';
            return;
        }

        const rows = papers
            .map((p) => {
                const dateStr = (p.created_at || "").slice(0, 16);
                const completeBadge =
                    p.achieved_marks === p.total_marks
                        ? `<span class="marks-pill">${p.achieved_marks}/${p.total_marks}</span>`
                        : `<span class="auth-badge badge-yellow">${p.achieved_marks}/${p.total_marks}</span>`;
                return `
                    <tr>
                        <td><strong>${escapeHtml(p.subject_name)}</strong><br><span class="text-muted">${escapeHtml(p.subject_code)}</span></td>
                        <td>${escapeHtml(p.exam_type)}</td>
                        <td>${escapeHtml(p.branch)} / ${escapeHtml(p.semester)}</td>
                        <td>${p.unit_count} unit(s)</td>
                        <td>${completeBadge}</td>
                        <td>${escapeHtml(dateStr)}</td>
                        <td>
                            <div class="btn-group">
                                <a href="/generate.html?paper_id=${p.id}" class="btn btn-outline btn-sm">View / Edit</a>
                                <a href="/api/papers/${p.id}/download" class="btn btn-primary btn-sm">Download PDF</a>
                                <button type="button" class="btn btn-danger btn-sm" data-delete-paper="${p.id}">Delete</button>
                            </div>
                        </td>
                    </tr>
                `;
            })
            .join("");

        container.innerHTML = `
            <table>
                <thead>
                    <tr>
                        <th>Subject</th>
                        <th>Exam Type</th>
                        <th>Branch / Sem</th>
                        <th>Units</th>
                        <th>Marks</th>
                        <th>Created</th>
                        <th>Actions</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        `;

        container.querySelectorAll("[data-delete-paper]").forEach((btn) => {
            btn.addEventListener("click", async () => {
                const paperId = btn.getAttribute("data-delete-paper");
                if (!confirm("Delete this generated question paper?")) return;
                try {
                    await apiFetch(`/api/papers/${paperId}`, { method: "DELETE" });
                    showAlert("alertBox", "Generated paper deleted successfully.", "success");
                    initTeacherDashboard();
                } catch (err) {
                    showAlert("alertBox", err.message, "error");
                }
            });
        });
    }

    // =========================================================================
    // 5. Admin Dashboard (Syllabus Upload, Previous Papers, Document Manager)
    // =========================================================================

    let currentReviewSyllabusId = null;
    let currentReviewUnits = [];

    async function initAdminDashboard() {
        const welcome = document.getElementById("adminWelcomeHeading");
        if (!welcome) return;

        // Tab switching
        document.querySelectorAll(".tab-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
                document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
                btn.classList.add("active");
                const panel = document.getElementById(btn.getAttribute("data-tab"));
                if (panel) panel.classList.add("active");
                if (btn.getAttribute("data-tab") === "manageDocsTab") {
                    loadAdminDocuments();
                }
            });
        });

        try {
            const me = await apiFetch("/api/auth/me");
            if (me && me.user) {
                welcome.textContent = `Admin Dashboard — ${me.user.full_name}`;
            }
        } catch (_e) {
            // handled by stats call
        }

        await refreshAdminStatsAndSubjects();
        await loadAdminDocuments();
        initSyllabusUploadForm();
        initPreviousPaperUploadForm();

        const refreshBtn = document.getElementById("refreshDocsBtn");
        if (refreshBtn) {
            refreshBtn.addEventListener("click", () => {
                refreshAdminStatsAndSubjects();
                loadAdminDocuments();
            });
        }
    }

    async function refreshAdminStatsAndSubjects() {
        try {
            const stats = await apiFetch("/api/admin/stats");
            document.getElementById("adminStatSubjects").textContent = stats.subjects;
            document.getElementById("adminStatSyllabuses").textContent = stats.syllabuses;
            document.getElementById("adminStatPapers").textContent = stats.previous_papers;
            document.getElementById("adminStatQuestions").textContent = stats.questions;

            const subjData = await apiFetch("/api/admin/subjects");
            const select = document.getElementById("ppExistingSubject");
            if (select) {
                const currentVal = select.value;
                select.innerHTML =
                    '<option value="">-- Choose an existing subject or fill details below --</option>' +
                    subjData.subjects
                        .map(
                            (s) =>
                                `<option value="${s.id}">${escapeHtml(s.subject_name)} (${escapeHtml(s.subject_code)}) — ${escapeHtml(s.college_name)} | ${escapeHtml(s.branch)} ${escapeHtml(s.semester)}</option>`
                        )
                        .join("");
                select.value = currentVal;
            }
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    function initSyllabusUploadForm() {
        const form = document.getElementById("uploadSyllabusForm");
        const addUnitBtn = document.getElementById("addUnitBtn");
        const saveUnitsBtn = document.getElementById("saveUnitsBtn");

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const fileInput = document.getElementById("sylFile");
            if (!fileInput.files || fileInput.files.length === 0) {
                return showAlert("alertBox", "Please select a Syllabus PDF file.", "error");
            }

            const formData = new FormData();
            formData.append("college_name", document.getElementById("sylCollege").value.trim());
            formData.append("branch", document.getElementById("sylBranch").value.trim());
            formData.append("academic_year", document.getElementById("sylAcademicYear").value.trim());
            formData.append("semester", document.getElementById("sylSemester").value.trim());
            formData.append("subject_name", document.getElementById("sylSubjectName").value.trim());
            formData.append("subject_code", document.getElementById("sylSubjectCode").value.trim());
            formData.append("file", fileInput.files[0]);

            const btn = document.getElementById("uploadSyllabusBtn");
            btn.disabled = true;
            btn.textContent = "Extracting PDF...";
            try {
                const res = await apiFetch("/api/admin/syllabus/upload", {
                    method: "POST",
                    body: formData,
                });
                showAlert("alertBox", res.message, "success");
                openSyllabusReviewPanel(
                    res.syllabus_id,
                    `${res.subject_name} (${res.subject_code})`,
                    `${res.college_name} | ${res.branch} | ${res.semester} | ${res.file_name}`,
                    res.extracted_units || [],
                    res.notes || [],
                    res.raw_text_preview || ""
                );
                await refreshAdminStatsAndSubjects();
                await loadAdminDocuments();
            } catch (err) {
                showAlert("alertBox", err.message, "error");
            } finally {
                btn.disabled = false;
                btn.textContent = "Upload Syllabus";
            }
        });

        addUnitBtn.addEventListener("click", () => {
            syncEditorToCurrentUnits();
            const nextNum =
                currentReviewUnits.length > 0
                    ? Math.max(...currentReviewUnits.map((u) => Number(u.unit_number) || 0)) + 1
                    : 1;
            currentReviewUnits.push({
                unit_number: nextNum,
                unit_name: "",
                topics: [],
            });
            renderSyllabusUnitsEditor();
        });

        saveUnitsBtn.addEventListener("click", async () => {
            if (!currentReviewSyllabusId) return;
            syncEditorToCurrentUnits();
            hideAlert("alertBox");

            saveUnitsBtn.disabled = true;
            saveUnitsBtn.textContent = "Saving...";
            try {
                const res = await apiFetch(`/api/admin/syllabus/${currentReviewSyllabusId}/save-units`, {
                    method: "POST",
                    body: { units: currentReviewUnits },
                });
                showAlert("alertBox", res.message, "success");
                document.getElementById("syllabusReviewCard").classList.add("hidden");
                currentReviewSyllabusId = null;
                document.getElementById("uploadSyllabusForm").reset();
                await refreshAdminStatsAndSubjects();
                await loadAdminDocuments();
            } catch (err) {
                showAlert("alertBox", err.message, "error");
            } finally {
                saveUnitsBtn.disabled = false;
                saveUnitsBtn.textContent = "Confirm & Save Syllabus";
            }
        });
    }

    function openSyllabusReviewPanel(syllabusId, title, subtitle, units, notes, rawTextPreview = "") {
        currentReviewSyllabusId = syllabusId;
        currentReviewUnits = (units || []).map((u) => ({
            unit_number: u.unit_number,
            unit_name: u.unit_name || "",
            topics: Array.isArray(u.topics) ? u.topics : [],
        }));

        document.getElementById("syllabusReviewTitle").textContent = `Review & Edit Units — ${title}`;
        document.getElementById("syllabusReviewSubtitle").textContent = subtitle;

        const pdfLink = document.getElementById("openSyllabusPdfLink");
        if (pdfLink) {
            pdfLink.href = `/api/admin/documents/syllabus/${syllabusId}/file`;
            pdfLink.classList.remove("hidden");
        }

        const rawDetails = document.getElementById("syllabusRawTextDetails");
        const rawPre = document.getElementById("syllabusRawTextPre");
        if (rawDetails && rawPre) {
            if (rawTextPreview) {
                rawPre.textContent = rawTextPreview;
                rawDetails.classList.remove("hidden");
            } else {
                rawDetails.classList.add("hidden");
            }
        }

        const notesBox = document.getElementById("syllabusReviewNotes");
        if (notes && notes.length > 0) {
            notesBox.textContent = notes.join(" ");
            notesBox.classList.remove("hidden");
        } else {
            notesBox.classList.add("hidden");
        }

        renderSyllabusUnitsEditor();
        const card = document.getElementById("syllabusReviewCard");
        card.classList.remove("hidden");
        card.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function syncEditorToCurrentUnits() {
        const cards = document.querySelectorAll(".unit-edit-card");
        if (!cards.length) return;
        const updated = [];
        cards.forEach((card) => {
            const num = parseInt(card.querySelector(".unit-num-input").value, 10) || 1;
            const name = card.querySelector(".unit-name-input").value.trim();
            const topicsText = card.querySelector(".unit-topics-input").value;
            const topics = topicsText
                .split(/\r?\n/)
                .map((t) => t.trim())
                .filter((t) => t.length > 0);
            updated.push({ unit_number: num, unit_name: name, topics });
        });
        currentReviewUnits = updated;
    }

    function renderSyllabusUnitsEditor() {
        const container = document.getElementById("syllabusUnitsEditor");
        if (!currentReviewUnits.length) {
            container.innerHTML =
                '<div class="empty-state">No units added yet. Click <strong>+ Add Unit</strong> to add units manually.</div>';
            return;
        }
        container.innerHTML = currentReviewUnits
            .map(
                (u, idx) => `
                <div class="unit-edit-card" data-unit-idx="${idx}">
                    <div class="unit-edit-header">
                        <strong style="color: var(--primary-purple-dark);">Unit Entry #${idx + 1}</strong>
                        <button type="button" class="btn btn-danger btn-sm" data-remove-unit="${idx}">Remove Unit</button>
                    </div>
                    <div class="form-row">
                        <div class="form-group">
                            <label>Unit Number</label>
                            <input type="number" class="form-control unit-num-input" min="1" value="${escapeHtml(u.unit_number)}">
                        </div>
                        <div class="form-group">
                            <label>Unit Name</label>
                            <input type="text" class="form-control unit-name-input" placeholder="e.g., Data Structures and Loops" value="${escapeHtml(u.unit_name)}">
                        </div>
                    </div>
                    <div class="form-group" style="margin-bottom: 0;">
                        <label>Topics (one topic per line)</label>
                        <textarea class="form-control unit-topics-input" rows="3" placeholder="Enter one topic per line">${escapeHtml((u.topics || []).join("\n"))}</textarea>
                    </div>
                </div>
            `
            )
            .join("");

        container.querySelectorAll("[data-remove-unit]").forEach((btn) => {
            btn.addEventListener("click", () => {
                syncEditorToCurrentUnits();
                const idx = parseInt(btn.getAttribute("data-remove-unit"), 10);
                currentReviewUnits.splice(idx, 1);
                renderSyllabusUnitsEditor();
            });
        });
    }

    function initPreviousPaperUploadForm() {
        const form = document.getElementById("uploadPaperForm");
        const existingSelect = document.getElementById("ppExistingSubject");
        const manualDiv = document.getElementById("ppManualDetails");

        existingSelect.addEventListener("change", () => {
            manualDiv.classList.toggle("hidden", Boolean(existingSelect.value));
        });

        form.addEventListener("submit", async (e) => {
            e.preventDefault();
            hideAlert("alertBox");

            const fileInput = document.getElementById("ppFile");
            if (!fileInput.files || fileInput.files.length === 0) {
                return showAlert("alertBox", "Please select a PDF or TXT previous-year paper file.", "error");
            }

            const formData = new FormData();
            const subjectId = existingSelect.value;
            if (subjectId) {
                formData.append("subject_id", subjectId);
            } else {
                formData.append("college_name", document.getElementById("ppCollege").value.trim());
                formData.append("branch", document.getElementById("ppBranch").value.trim());
                formData.append("semester", document.getElementById("ppSemester").value.trim());
                formData.append("subject_name", document.getElementById("ppSubjectName").value.trim());
                formData.append("subject_code", document.getElementById("ppSubjectCode").value.trim());
            }
            formData.append("exam_year", document.getElementById("ppExamYear").value.trim());
            formData.append("file", fileInput.files[0]);

            const btn = document.getElementById("uploadPaperBtn");
            btn.disabled = true;
            btn.textContent = "Extracting & Analyzing...";
            try {
                const res = await apiFetch("/api/admin/previous-paper/upload", {
                    method: "POST",
                    body: formData,
                });
                const s = res.summary || {};
                const resultBox = document.getElementById("ppResultBox");
                resultBox.className = "alert alert-success mt-2";
                resultBox.innerHTML = `
                    <strong>${escapeHtml(res.message)}</strong>
                    <div class="mt-1">
                        Extracted: <strong>${s.extracted_count || 0}</strong> &nbsp;|&nbsp;
                        Matched to Units: <strong>${s.matched_count || 0}</strong> &nbsp;|&nbsp;
                        Unassigned: <strong>${s.unassigned_count || 0}</strong> &nbsp;|&nbsp;
                        Repeated Question Groups Found: <strong>${s.repeated_groups || 0}</strong>
                    </div>
                `;
                resultBox.classList.remove("hidden");
                form.reset();
                manualDiv.classList.remove("hidden");
                await refreshAdminStatsAndSubjects();
                await loadAdminDocuments();
            } catch (err) {
                showAlert("alertBox", err.message, "error");
            } finally {
                btn.disabled = false;
                btn.textContent = "Upload Previous-Year Paper";
            }
        });
    }

    async function loadAdminDocuments() {
        const container = document.getElementById("documentsTableContainer");
        if (!container) return;

        try {
            const data = await apiFetch("/api/admin/documents");
            const docs = data.documents || [];
            if (!docs.length) {
                container.innerHTML =
                    '<div class="empty-state">No documents uploaded yet. Upload a syllabus or previous-year paper first.</div>';
                return;
            }

            const rows = docs
                .map((d) => {
                    const statusBadge =
                        d.status === "Processed"
                            ? `<span class="auth-badge badge-green">${escapeHtml(d.status)}</span>`
                            : d.status === "Pending Review"
                            ? `<span class="auth-badge badge-yellow">${escapeHtml(d.status)}</span>`
                            : `<span class="auth-badge badge-blue">${escapeHtml(d.status)}</span>`;
                    const typeBadge =
                        d.doc_type === "syllabus"
                            ? '<span class="auth-badge badge-purple">Syllabus</span>'
                            : '<span class="auth-badge badge-blue">Previous Paper</span>';
                    const metaInfo =
                        d.doc_type === "syllabus" ? `${d.item_count} unit(s)` : `${d.item_count} question(s)`;
                    return `
                        <tr>
                            <td><strong>${escapeHtml(d.subject_name)}</strong><br><span class="text-muted">${escapeHtml(d.subject_code)}</span></td>
                            <td>${typeBadge}</td>
                            <td>${escapeHtml(d.file_name)}<br><span class="text-muted">${metaInfo}</span></td>
                            <td>${escapeHtml(d.upload_year || "-")}</td>
                            <td>${statusBadge}</td>
                            <td>
                                <div class="btn-group">
                                    <button type="button" class="btn btn-outline btn-sm" data-view-doc="${d.doc_type}" data-doc-id="${d.id}">View</button>
                                    <button type="button" class="btn btn-purple btn-sm" data-process-doc="${d.doc_type}" data-doc-id="${d.id}">Process</button>
                                    <button type="button" class="btn btn-danger btn-sm" data-delete-doc="${d.doc_type}" data-doc-id="${d.id}">Delete</button>
                                </div>
                            </td>
                        </tr>
                    `;
                })
                .join("");

            container.innerHTML = `
                <table>
                    <thead>
                        <tr>
                            <th>Subject</th>
                            <th>Document Type</th>
                            <th>File Name</th>
                            <th>Upload Year</th>
                            <th>Processing Status</th>
                            <th>Actions</th>
                        </tr>
                    </thead>
                    <tbody>${rows}</tbody>
                </table>
            `;

            container.querySelectorAll("[data-view-doc]").forEach((btn) => {
                btn.addEventListener("click", () => {
                    const type = btn.getAttribute("data-view-doc");
                    const id = btn.getAttribute("data-doc-id");
                    if (type === "syllabus") {
                        openSyllabusInEditor(id);
                    } else {
                        openPreviousPaperModal(id);
                    }
                });
            });

            container.querySelectorAll("[data-process-doc]").forEach((btn) => {
                btn.addEventListener("click", async () => {
                    const type = btn.getAttribute("data-process-doc");
                    const id = btn.getAttribute("data-doc-id");
                    if (type === "syllabus") {
                        openSyllabusInEditor(id);
                    } else {
                        try {
                            const res = await apiFetch(`/api/admin/previous-paper/${id}/process`, {
                                method: "POST",
                            });
                            showAlert("alertBox", res.message, "success");
                            await refreshAdminStatsAndSubjects();
                            await loadAdminDocuments();
                        } catch (err) {
                            showAlert("alertBox", err.message, "error");
                        }
                    }
                });
            });

            container.querySelectorAll("[data-delete-doc]").forEach((btn) => {
                btn.addEventListener("click", async () => {
                    const type = btn.getAttribute("data-delete-doc");
                    const id = btn.getAttribute("data-doc-id");
                    if (!confirm("Permanently delete this document and its extracted records?")) return;
                    try {
                        const res = await apiFetch(`/api/admin/documents/${type}/${id}`, {
                            method: "DELETE",
                        });
                        if (type === "syllabus" && String(currentReviewSyllabusId) === String(id)) {
                            currentReviewSyllabusId = null;
                            document.getElementById("syllabusReviewCard").classList.add("hidden");
                        }
                        showAlert("alertBox", res.message, "success");
                        await refreshAdminStatsAndSubjects();
                        await loadAdminDocuments();
                    } catch (err) {
                        showAlert("alertBox", err.message, "error");
                    }
                });
            });
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    async function openSyllabusInEditor(syllabusId) {
        try {
            const res = await apiFetch(`/api/admin/syllabus/${syllabusId}`);
            const sy = res.syllabus;
            // Switch to Syllabus tab
            document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
            document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
            document.querySelector('[data-tab="syllabusTab"]').classList.add("active");
            document.getElementById("syllabusTab").classList.add("active");

            openSyllabusReviewPanel(
                sy.id,
                `${sy.subject_name} (${sy.subject_code})`,
                `${sy.college_name} | ${sy.branch} | ${sy.semester} | ${sy.file_name}`,
                res.units || [],
                res.notes || [],
                sy.raw_text_preview || ""
            );
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    async function openPreviousPaperModal(paperId) {
        hideAlert("paperModalAlert");
        try {
            const res = await apiFetch(`/api/admin/previous-paper/${paperId}`);
            const p = res.paper;
            const units = res.available_units || [];
            const questions = res.questions || [];

            document.getElementById("paperModalTitle").textContent =
                `${p.subject_name} (${p.exam_year}) — ${p.file_name}`;
            document.getElementById("openOriginalFileLink").href =
                `/api/admin/documents/previous_paper/${p.id}/file`;

            const content = document.getElementById("paperModalContent");
            if (!questions.length) {
                content.innerHTML =
                    '<div class="empty-state">No questions were automatically extracted from this file.</div>';
            } else {
                const rows = questions
                    .map((q) => {
                        const unitOptions =
                            '<option value="">-- Unassigned --</option>' +
                            units
                                .map(
                                    (u) =>
                                        `<option value="${u.id}" ${Number(q.unit_id) === Number(u.id) ? "selected" : ""}>Unit ${u.unit_number}: ${escapeHtml(u.unit_name)}</option>`
                                )
                                .join("");
                        return `
                            <tr data-qrow="${q.id}">
                                <td style="min-width: 260px;">
                                    <textarea class="form-control q-edit-text" rows="2">${escapeHtml(q.question_text)}</textarea>
                                    <span class="form-hint">Freq: ${q.frequency}x | Year: ${escapeHtml(q.exam_year)}</span>
                                </td>
                                <td style="width: 190px;">
                                    <select class="form-control q-edit-unit">${unitOptions}</select>
                                </td>
                                <td style="width: 82px;">
                                    <input type="number" class="form-control q-edit-marks" min="1" max="50" value="${q.marks}">
                                </td>
                                <td style="width: 115px;">
                                    <select class="form-control q-edit-diff">
                                        <option value="Easy" ${q.difficulty === "Easy" ? "selected" : ""}>Easy</option>
                                        <option value="Medium" ${q.difficulty === "Medium" ? "selected" : ""}>Medium</option>
                                        <option value="Hard" ${q.difficulty === "Hard" ? "selected" : ""}>Hard</option>
                                    </select>
                                </td>
                                <td style="width: 135px;">
                                    <div class="btn-group">
                                        <button type="button" class="btn btn-primary btn-sm" data-save-q="${q.id}">Save</button>
                                        <button type="button" class="btn btn-danger btn-sm" data-del-q="${q.id}">Del</button>
                                    </div>
                                </td>
                            </tr>
                        `;
                    })
                    .join("");

                content.innerHTML = `
                    <p class="text-muted mb-2">Review extracted questions, adjust marks, or manually assign units below.</p>
                    <div class="table-responsive">
                        <table>
                            <thead>
                                <tr>
                                    <th>Question</th>
                                    <th>Assigned Unit</th>
                                    <th>Marks</th>
                                    <th>Difficulty</th>
                                    <th>Actions</th>
                                </tr>
                            </thead>
                            <tbody>${rows}</tbody>
                        </table>
                    </div>
                `;

                content.querySelectorAll("[data-save-q]").forEach((btn) => {
                    btn.addEventListener("click", async () => {
                        const qId = btn.getAttribute("data-save-q");
                        const tr = content.querySelector(`[data-qrow="${qId}"]`);
                        try {
                            await apiFetch(`/api/admin/questions/${qId}`, {
                                method: "PUT",
                                body: {
                                    question_text: tr.querySelector(".q-edit-text").value.trim(),
                                    unit_id: tr.querySelector(".q-edit-unit").value || null,
                                    marks: parseInt(tr.querySelector(".q-edit-marks").value, 10),
                                    difficulty: tr.querySelector(".q-edit-diff").value,
                                },
                            });
                            showAlert("paperModalAlert", "Question updated successfully.", "success");
                        } catch (err) {
                            showAlert("paperModalAlert", err.message, "error");
                        }
                    });
                });

                content.querySelectorAll("[data-del-q]").forEach((btn) => {
                    btn.addEventListener("click", async () => {
                        const qId = btn.getAttribute("data-del-q");
                        if (!confirm("Delete this extracted question?")) return;
                        try {
                            await apiFetch(`/api/admin/questions/${qId}`, { method: "DELETE" });
                            openPreviousPaperModal(paperId);
                            refreshAdminStatsAndSubjects();
                            loadAdminDocuments();
                        } catch (err) {
                            showAlert("paperModalAlert", err.message, "error");
                        }
                    });
                });
            }

            openModal("paperQuestionsModal");
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    // =========================================================================
    // 6. Generate Question Paper Page
    // =========================================================================

    let allSubjectsData = [];
    let activeSubjectUnits = [];
    let currentPaper = null;
    let currentUnitQuestionBank = {};

    async function initGeneratePage() {
        const form = document.getElementById("generatePaperForm");
        if (!form) return;

        const collegeSel = document.getElementById("genCollege");
        const branchSel = document.getElementById("genBranch");
        const yearSel = document.getElementById("genAcademicYear");
        const semSel = document.getElementById("genSemester");
        const subjSel = document.getElementById("genSubject");
        const marksSel = document.getElementById("genTotalMarks");

        try {
            const opts = await apiFetch("/api/academic/options");
            allSubjectsData = opts.subjects || [];
            populateFilterDropdowns();

            const presetSubject = getQueryParam("subject_id");
            if (presetSubject) {
                subjSel.value = presetSubject;
                await loadSubjectSyllabusAndDistribution();
            }

            const existingPaperId = getQueryParam("paper_id");
            if (existingPaperId) {
                await loadExistingPaper(existingPaperId);
            }
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }

        [collegeSel, branchSel, yearSel, semSel].forEach((sel) => {
            sel.addEventListener("change", () => {
                populateSubjectDropdown();
                activeSubjectUnits = [];
                document.getElementById("subjectSyllabusInfo").classList.add("hidden");
                renderDistributionTable([]);
            });
        });

        subjSel.addEventListener("change", loadSubjectSyllabusAndDistribution);
        marksSel.addEventListener("change", updateDistributionDisplay);

        form.addEventListener("submit", handleGeneratePaperSubmit);
        document.getElementById("regeneratePaperBtn").addEventListener("click", handleRegeneratePaper);
        document.getElementById("saveEditsBtn").addEventListener("click", handleSavePaperEdits);
        document.getElementById("downloadPdfBtn").addEventListener("click", handleDownloadPdf);
        document.getElementById("applyQuestionEditBtn").addEventListener("click", handleApplyQuestionEdit);

        document.getElementById("replaceFromBankSelect").addEventListener("change", (e) => {
            const selectedId = e.target.value;
            if (!selectedId) return;
            const unitIdx = parseInt(document.getElementById("editUnitIdx").value, 10);
            const unit = currentPaper.units[unitIdx];
            const bank = getBankForUnit(unit.unit_id);
            const chosen = bank.find((q) => String(q.id) === String(selectedId));
            if (chosen) {
                document.getElementById("editQuestionText").value = chosen.question_text;
                document.getElementById("editQuestionMarks").value = chosen.marks;
                document.getElementById("editQuestionDifficulty").value = chosen.difficulty || "Medium";
            }
        });
    }

    function populateFilterDropdowns() {
        const colleges = [...new Set(allSubjectsData.map((s) => s.college_name))].sort();
        const branches = [...new Set(allSubjectsData.map((s) => s.branch))].sort();
        const years = [...new Set(allSubjectsData.map((s) => s.academic_year))].sort();
        const sems = [...new Set(allSubjectsData.map((s) => s.semester))].sort();

        fillSelect("genCollege", colleges, "-- All Colleges --");
        fillSelect("genBranch", branches, "-- All Branches --");
        fillSelect("genAcademicYear", years, "-- All Academic Years --");
        fillSelect("genSemester", sems, "-- All Semesters --");
        populateSubjectDropdown();
    }

    function fillSelect(id, values, placeholder) {
        const el = document.getElementById(id);
        el.innerHTML =
            `<option value="">${placeholder}</option>` +
            values.map((v) => `<option value="${escapeHtml(v)}">${escapeHtml(v)}</option>`).join("");
    }

    function populateSubjectDropdown() {
        const college = document.getElementById("genCollege").value;
        const branch = document.getElementById("genBranch").value;
        const year = document.getElementById("genAcademicYear").value;
        const sem = document.getElementById("genSemester").value;

        const filtered = allSubjectsData.filter((s) => {
            if (college && s.college_name !== college) return false;
            if (branch && s.branch !== branch) return false;
            if (year && s.academic_year !== year) return false;
            if (sem && s.semester !== sem) return false;
            return true;
        });

        const subjSel = document.getElementById("genSubject");
        const prev = subjSel.value;
        if (!filtered.length) {
            subjSel.innerHTML = '<option value="">-- No matching subjects found --</option>';
            return;
        }
        subjSel.innerHTML =
            '<option value="">-- Select Subject --</option>' +
            filtered
                .map(
                    (s) =>
                        `<option value="${s.id}">${escapeHtml(s.subject_name)} (${escapeHtml(s.subject_code)}) — ${s.unit_count} unit(s), ${s.question_count} Q(s)</option>`
                )
                .join("");
        if (filtered.some((s) => String(s.id) === String(prev))) {
            subjSel.value = prev;
        }
    }

    async function loadSubjectSyllabusAndDistribution() {
        const subjectId = document.getElementById("genSubject").value;
        const infoBox = document.getElementById("subjectSyllabusInfo");
        hideAlert("alertBox");

        if (!subjectId) {
            activeSubjectUnits = [];
            infoBox.classList.add("hidden");
            renderDistributionTable([]);
            return;
        }

        try {
            const res = await apiFetch(`/api/subjects/${subjectId}/syllabus`);
            activeSubjectUnits = res.units || [];
            infoBox.className = "alert alert-info mt-1";
            infoBox.innerHTML = `
                <strong>Loaded Syllabus:</strong> ${escapeHtml(res.subject.subject_name)} (${escapeHtml(res.subject.subject_code)})
                &nbsp;|&nbsp; <strong>Actual Units:</strong> ${res.unit_count}
                &nbsp;|&nbsp; <strong>Previous-Year Questions Assigned:</strong> ${res.assigned_questions}/${res.total_questions}
            `;
            infoBox.classList.remove("hidden");

            // Auto-fill matching academic filters for clarity
            document.getElementById("genCollege").value = res.subject.college_name;
            document.getElementById("genBranch").value = res.subject.branch;
            document.getElementById("genAcademicYear").value = res.subject.academic_year;
            document.getElementById("genSemester").value = res.subject.semester;

            await updateDistributionDisplay();
        } catch (err) {
            activeSubjectUnits = [];
            infoBox.className = "alert alert-warning mt-1";
            infoBox.textContent = err.message;
            infoBox.classList.remove("hidden");
            renderDistributionTable([]);
        }
    }

    async function updateDistributionDisplay() {
        const subjectId = document.getElementById("genSubject").value;
        const totalMarks = parseInt(document.getElementById("genTotalMarks").value, 10);

        if (!subjectId || !activeSubjectUnits.length) {
            renderDistributionTable([]);
            return;
        }

        // 1. Calculate immediately in JavaScript
        const jsDist = calculateEqualDistributionJS(totalMarks, activeSubjectUnits);
        renderDistributionTable(jsDist, totalMarks);

        // 2. Validate against Python backend calculation
        try {
            const pyRes = await apiFetch(`/api/subjects/${subjectId}/distribution`, {
                method: "POST",
                body: { total_marks: totalMarks },
            });
            const merged = pyRes.distribution.map((d) => {
                const match = activeSubjectUnits.find((u) => u.id === d.unit_id);
                return { ...d, question_count: match ? match.question_count : 0 };
            });
            renderDistributionTable(merged, pyRes.total_marks);
        } catch (_err) {
            // Keep JS display visible; error will also appear if user submits
        }
    }

    function renderDistributionTable(dist, totalMarks = 0) {
        const container = document.getElementById("distributionTableContainer");
        const badge = document.getElementById("distributionBadge");

        if (!dist || !dist.length) {
            badge.textContent = "Select a subject to calculate";
            container.innerHTML =
                '<div class="empty-state">Select a subject and total marks above to preview the exact unit-wise distribution.</div>';
            return;
        }

        const sum = dist.reduce((acc, d) => acc + d.allocated_marks, 0);
        badge.textContent = `${dist.length} Units | Sum = ${sum} / ${totalMarks} Marks`;

        const rows = dist
            .map(
                (d) => `
                <tr>
                    <td><strong>Unit ${d.unit_number}</strong></td>
                    <td>${escapeHtml(d.unit_name)}</td>
                    <td>${d.question_count || 0} question(s)</td>
                    <td><span class="marks-pill">${d.allocated_marks} Marks</span></td>
                </tr>
            `
            )
            .join("");

        container.innerHTML = `
            <table>
                <thead>
                    <tr>
                        <th>Unit</th>
                        <th>Unit Name</th>
                        <th>Available Questions</th>
                        <th>Allocated Marks</th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
                <tfoot>
                    <tr>
                        <td colspan="3">Total Marks (Verified Sum)</td>
                        <td>${sum} Marks</td>
                    </tr>
                </tfoot>
            </table>
        `;
    }

    async function handleGeneratePaperSubmit(e) {
        e.preventDefault();
        hideAlert("alertBox");

        const subject_id = document.getElementById("genSubject").value;
        if (!subject_id) {
            return showAlert("alertBox", "Please select a subject before generating the question paper.", "error");
        }

        const payload = {
            subject_id: parseInt(subject_id, 10),
            exam_type: document.getElementById("genExamType").value,
            total_marks: parseInt(document.getElementById("genTotalMarks").value, 10),
            duration_hours: document.getElementById("genDuration").value,
            selection_mode: document.getElementById("genSelectionMode").value,
            difficulty: document.getElementById("genDifficulty").value,
        };

        const btn = document.getElementById("generateBtn");
        btn.disabled = true;
        btn.textContent = "Generating Paper...";
        try {
            const res = await apiFetch("/api/papers/generate", {
                method: "POST",
                body: payload,
            });
            currentPaper = res.paper;
            currentUnitQuestionBank = res.unit_question_bank || {};
            renderPaperPreview();
            showAlert("alertBox", res.message, res.paper.is_complete ? "success" : "warning");
            document.getElementById("paperPreviewSection").scrollIntoView({ behavior: "smooth" });
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        } finally {
            btn.disabled = false;
            btn.textContent = "Generate Question Paper";
        }
    }

    async function loadExistingPaper(paperId) {
        try {
            const res = await apiFetch(`/api/papers/${paperId}`);
            currentPaper = res.paper;
            currentUnitQuestionBank = res.unit_question_bank || {};
            renderPaperPreview();
            document.getElementById("paperPreviewSection").scrollIntoView({ behavior: "smooth" });
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    function getBankForUnit(unitId) {
        return currentUnitQuestionBank[unitId] || currentUnitQuestionBank[String(unitId)] || [];
    }

    function renderPaperPreview() {
        const section = document.getElementById("paperPreviewSection");
        const content = document.getElementById("paperPreviewContent");
        const warningsBox = document.getElementById("paperWarningsBox");
        const valBox = document.getElementById("paperValidationBox");
        if (!currentPaper) return;

        section.classList.remove("hidden");
        document.getElementById("analysisMethodLabel").textContent =
            currentPaper.analysis_method || "Rule-Based Analysis (Keyword Matching & Frequency Counting)";

        // Show warnings if incomplete or shortfall occurred
        const warnings = currentPaper.warnings || [];
        if (warnings.length > 0) {
            warningsBox.className = "alert alert-warning";
            warningsBox.innerHTML =
                "<strong>Important Notices / Warnings:</strong><ul>" +
                warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("") +
                "</ul>";
            warningsBox.classList.remove("hidden");
        } else {
            warningsBox.classList.add("hidden");
        }

        // Re-compute live marks total
        const computedTotal = currentPaper.units.reduce(
            (sum, u) => sum + u.questions.reduce((qs, q) => qs + (parseInt(q.marks, 10) || 0), 0),
            0
        );
        if (computedTotal === currentPaper.total_marks) {
            valBox.className = "alert alert-success";
            valBox.textContent = `Marks Validation Passed: ${computedTotal} / ${currentPaper.total_marks} Marks across ${currentPaper.units.length} unit(s).`;
        } else {
            valBox.className = "alert alert-error";
            valBox.textContent = `Marks Validation Warning: Current total is ${computedTotal} / ${currentPaper.total_marks} Marks. Please edit questions so unit and total marks match.`;
        }
        valBox.classList.remove("hidden");

        // Split units into Section A and Section B
        const totalUnits = currentPaper.units.length;
        const splitIdx = totalUnits >= 2 ? Math.ceil(totalUnits / 2) : totalUnits;
        const sections = [
            { title: "SECTION A", units: currentPaper.units.slice(0, splitIdx), startIdx: 0 },
        ];
        if (totalUnits > splitIdx) {
            sections.push({
                title: "SECTION B",
                units: currentPaper.units.slice(splitIdx),
                startIdx: splitIdx,
            });
        }

        let qCounter = 1;
        const sectionsHtml = sections
            .map((sec) => {
                const unitsHtml = sec.units
                    .map((unit, localIdx) => {
                        const unitIdx = sec.startIdx + localIdx;
                        const achieved = unit.questions.reduce((s, q) => s + (parseInt(q.marks, 10) || 0), 0);
                        const matchClass = achieved === unit.allocated_marks ? "badge-green" : "badge-yellow";
                        const qHtml = unit.questions.length
                            ? unit.questions
                                  .map((q, qIdx) => {
                                      const num = qCounter++;
                                      return `
                                        <div class="paper-question-item">
                                            <div class="paper-question-body">
                                                <div><strong>Q${num}.</strong> ${escapeHtml(q.question_text)}</div>
                                                <div class="paper-question-meta">
                                                    Difficulty: ${escapeHtml(q.difficulty || "Medium")}
                                                    ${q.exam_year ? ` | Year: ${escapeHtml(q.exam_year)}` : ""}
                                                    ${q.frequency > 1 ? ` | Repeated ${q.frequency}x` : ""}
                                                </div>
                                            </div>
                                            <div class="paper-question-side">
                                                <span class="marks-pill">${q.marks} Marks</span>
                                                <div class="btn-group">
                                                    <button type="button" class="btn btn-outline btn-sm" data-edit-u="${unitIdx}" data-edit-q="${qIdx}">Edit Question</button>
                                                    <button type="button" class="btn btn-danger btn-sm" data-remove-u="${unitIdx}" data-remove-q="${qIdx}">Remove</button>
                                                </div>
                                            </div>
                                        </div>
                                      `;
                                  })
                                  .join("")
                            : '<div class="empty-state">No previous-year questions selected for this unit.</div>';

                        return `
                            <div class="paper-unit-block">
                                <div class="paper-unit-header">
                                    <span>Unit ${unit.unit_number} — ${escapeHtml(unit.unit_name)}</span>
                                    <div class="btn-group">
                                        <span class="auth-badge ${matchClass}" style="margin-bottom:0;">${achieved} / ${unit.allocated_marks} Marks</span>
                                        <button type="button" class="btn btn-outline btn-sm" data-add-q-unit="${unitIdx}">+ Add Question</button>
                                    </div>
                                </div>
                                ${qHtml}
                            </div>
                        `;
                    })
                    .join("");

                return `<div class="paper-section-banner">${sec.title}</div>${unitsHtml}`;
            })
            .join("");

        content.innerHTML = `
            <div class="paper-title-block">
                <h2>${escapeHtml(currentPaper.college_name)}</h2>
                <h3>${escapeHtml(currentPaper.exam_type).toUpperCase()} EXAMINATION ${currentPaper.academic_year ? "— " + escapeHtml(currentPaper.academic_year) : ""}</h3>
                <div class="paper-meta-grid">
                    <div><strong>Subject:</strong> ${escapeHtml(currentPaper.subject_name)} (${escapeHtml(currentPaper.subject_code)})</div>
                    <div><strong>Branch:</strong> ${escapeHtml(currentPaper.branch)}</div>
                    <div><strong>Semester:</strong> ${escapeHtml(currentPaper.semester)}</div>
                    <div><strong>Exam Type:</strong> ${escapeHtml(currentPaper.exam_type)}</div>
                    <div><strong>Duration:</strong> ${escapeHtml(currentPaper.duration_hours)}</div>
                    <div><strong>Total Marks:</strong> ${currentPaper.total_marks}</div>
                </div>
            </div>
            ${sectionsHtml}
        `;

        content.querySelectorAll("[data-edit-q]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const uIdx = parseInt(btn.getAttribute("data-edit-u"), 10);
                const qIdx = parseInt(btn.getAttribute("data-edit-q"), 10);
                openEditQuestionModal(uIdx, qIdx);
            });
        });

        content.querySelectorAll("[data-add-q-unit]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const uIdx = parseInt(btn.getAttribute("data-add-q-unit"), 10);
                openEditQuestionModal(uIdx, -1);
            });
        });

        content.querySelectorAll("[data-remove-q]").forEach((btn) => {
            btn.addEventListener("click", () => {
                const uIdx = parseInt(btn.getAttribute("data-remove-u"), 10);
                const qIdx = parseInt(btn.getAttribute("data-remove-q"), 10);
                if (!confirm("Remove this question from the preview?")) return;
                currentPaper.units[uIdx].questions.splice(qIdx, 1);
                renderPaperPreview();
            });
        });
    }

    function openEditQuestionModal(unitIdx, qIdx) {
        const unit = currentPaper.units[unitIdx];
        const isAddMode = qIdx < 0;
        const q = isAddMode
            ? { question_text: "", marks: 5, difficulty: "Medium" }
            : unit.questions[qIdx];
        hideAlert("editQuestionAlert");

        const modalTitle = document.querySelector("#editQuestionModal .modal-header h3");
        if (modalTitle) {
            modalTitle.textContent = isAddMode
                ? `Add Question — Unit ${unit.unit_number}: ${unit.unit_name}`
                : "Edit Question";
        }

        document.getElementById("editUnitIdx").value = unitIdx;
        document.getElementById("editQIdx").value = qIdx;
        document.getElementById("editQuestionText").value = q.question_text;
        document.getElementById("editQuestionMarks").value = q.marks;
        document.getElementById("editQuestionDifficulty").value = q.difficulty || "Medium";

        const bankSelect = document.getElementById("replaceFromBankSelect");
        const bank = getBankForUnit(unit.unit_id);
        bankSelect.innerHTML =
            '<option value="">-- ' +
            (isAddMode ? "Pick a question from this unit" : "Keep current question / edit manually") +
            " --</option>" +
            bank
                .map(
                    (bq) =>
                        `<option value="${bq.id}">[${bq.marks}M | ${escapeHtml(bq.difficulty || "Medium")} | ${bq.frequency || 1}x] ${escapeHtml(bq.question_text.slice(0, 95))}</option>`
                )
                .join("");

        openModal("editQuestionModal");
    }

    function handleApplyQuestionEdit() {
        const unitIdx = parseInt(document.getElementById("editUnitIdx").value, 10);
        const qIdx = parseInt(document.getElementById("editQIdx").value, 10);
        const newText = document.getElementById("editQuestionText").value.trim();
        const newMarks = parseInt(document.getElementById("editQuestionMarks").value, 10);
        const newDiff = document.getElementById("editQuestionDifficulty").value;

        if (!newText) {
            return showAlert("editQuestionAlert", "Question text cannot be empty.", "error");
        }
        if (!newMarks || newMarks <= 0 || newMarks > 50) {
            return showAlert("editQuestionAlert", "Marks must be between 1 and 50.", "error");
        }

        const unit = currentPaper.units[unitIdx];
        if (qIdx < 0) {
            unit.questions.push({
                id: null,
                question_text: newText,
                marks: newMarks,
                difficulty: newDiff,
                exam_year: "",
                frequency: 1,
                unit_id: unit.unit_id,
                unit_number: unit.unit_number,
                unit_name: unit.unit_name,
            });
        } else {
            const target = unit.questions[qIdx];
            target.question_text = newText;
            target.marks = newMarks;
            target.difficulty = newDiff;
        }

        closeModal("editQuestionModal");
        renderPaperPreview();
    }

    async function handleSavePaperEdits() {
        if (!currentPaper) return;
        const btn = document.getElementById("saveEditsBtn");
        btn.disabled = true;
        btn.textContent = "Saving...";
        try {
            const res = await apiFetch(`/api/papers/${currentPaper.id}`, {
                method: "PUT",
                body: { units: currentPaper.units },
            });
            currentPaper.units = res.units;
            currentPaper.warnings = res.validation.errors || [];
            currentPaper.is_complete = res.validation.is_valid;
            renderPaperPreview();
            showAlert("alertBox", res.message, res.validation.is_valid ? "success" : "warning");
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        } finally {
            btn.disabled = false;
            btn.textContent = "Save & Validate Marks";
        }
    }

    async function handleRegeneratePaper() {
        if (!currentPaper) return;
        const btn = document.getElementById("regeneratePaperBtn");
        btn.disabled = true;
        btn.textContent = "Regenerating...";
        try {
            const res = await apiFetch(`/api/papers/${currentPaper.id}/regenerate`, {
                method: "POST",
            });
            currentPaper = res.paper;
            renderPaperPreview();
            showAlert("alertBox", res.message, res.paper.is_complete ? "success" : "warning");
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        } finally {
            btn.disabled = false;
            btn.textContent = "Regenerate Paper";
        }
    }

    async function handleDownloadPdf() {
        if (!currentPaper) return;
        try {
            // Save latest edits before generating the PDF
            await apiFetch(`/api/papers/${currentPaper.id}`, {
                method: "PUT",
                body: { units: currentPaper.units },
            });
            window.location.href = `/api/papers/${currentPaper.id}/download`;
        } catch (err) {
            showAlert("alertBox", err.message, "error");
        }
    }

    // =========================================================================
    // 7. Page Bootstrapping
    // =========================================================================

    document.addEventListener("DOMContentLoaded", () => {
        initModalClosers();
        initLogoutButton();
        initTeacherLogin();
        initTeacherRegister();
        initAdminLogin();
        initAdminRegister();
        initTeacherDashboard();
        initAdminDashboard();
        initGeneratePage();
    });
})();
