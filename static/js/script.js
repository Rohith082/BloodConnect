document.addEventListener("DOMContentLoaded", function () {
    // Theme toggle (Light / Dark mode)
    const root = document.documentElement;
    const themeToggle = document.getElementById("themeToggle");
    const themeIcon = document.getElementById("themeIcon");

    function applyTheme(theme) {
        root.setAttribute("data-theme", theme);
        localStorage.setItem("bc_theme", theme);
        if (themeIcon) {
            themeIcon.className = theme === "dark" ? "bi bi-sun-fill" : "bi bi-moon-stars-fill";
        }
    }

    const savedTheme = localStorage.getItem("bc_theme") || "light";
    applyTheme(savedTheme);

    if (themeToggle) {
        themeToggle.addEventListener("click", function () {
            const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
            applyTheme(next);
        });
    }

    // Mobile sidebar toggle
    const sidebarToggle = document.getElementById("sidebarToggle");
    const sidebar = document.getElementById("appSidebar");
    if (sidebarToggle && sidebar) {
        sidebarToggle.addEventListener("click", function () {
            sidebar.classList.toggle("show");
        });
    }

    // Donor profile previous donation toggle
    const yesRadio = document.getElementById("yes");
    const noRadio = document.getElementById("no");
    const dateDiv = document.getElementById("dateDiv");
    const dateInput = document.getElementById("lastDonationDate");
    if (yesRadio && noRadio && dateDiv && dateInput) {
        yesRadio.addEventListener("change", function () {
            dateDiv.style.display = "block";
            dateInput.required = true;
        });
        noRadio.addEventListener("change", function () {
            dateDiv.style.display = "none";
            dateInput.required = false;
            dateInput.value = "";
        });
    }

    // Prevent duplicate form submissions & show loading state
    document.querySelectorAll("form[method='POST'], form[method='post']").forEach(function (form) {
        form.addEventListener("submit", function () {
            const btn = form.querySelector("button[type='submit'], input[type='submit']");
            if (btn && !btn.dataset.noLock) {
                btn.disabled = true;
                if (btn.tagName === "BUTTON") {
                    btn.dataset.origHtml = btn.innerHTML;
                    btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Processing...';
                }
            }
        });
    });

    // Auto-dismiss flash alerts after 6 seconds
    setTimeout(function () {
        document.querySelectorAll(".alert.auto-dismiss").forEach(function (el) {
            if (window.bootstrap && bootstrap.Alert) {
                bootstrap.Alert.getOrCreateInstance(el).close();
            }
        });
    }, 6000);
});
