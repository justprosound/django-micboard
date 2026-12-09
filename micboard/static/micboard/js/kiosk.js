// Heartbeat and refresh status for the standalone DisplayWall page.
// A static file, not an inline script, so the page works under a Content Security Policy
// that blocks inline script. The heartbeat period comes from data-heartbeat-interval-ms.
(() => {
    const heartbeatForm = document.getElementById("kiosk-heartbeat-form");
    const updateTime = document.getElementById("update-time");
    const footerTime = document.getElementById("footer-time");

    // Notify the server that this kiosk is active.
    function sendHeartbeat() {
        const csrfToken = heartbeatForm.querySelector("input[name=csrfmiddlewaretoken]").value;
        fetch(heartbeatForm.action, {
            method: "POST",
            credentials: "same-origin",
            headers: {"X-CSRFToken": csrfToken},
        }).catch(error => console.error("Heartbeat failed:", error));
    }
    setInterval(sendHeartbeat, Number(heartbeatForm.dataset.heartbeatIntervalMs));

    // Record only successful renders so stale displays remain visible to operators.
    function updateTimestamp() {
        const now = new Date().toLocaleTimeString();
        updateTime.textContent = now;
        footerTime.textContent = now;
    }
    updateTimestamp();
    document.body.addEventListener("htmx:afterSwap", event => {
        if (event.detail.target.id === "kiosk-content") {
            updateTimestamp();
        }
    });
    function showRefreshError(event) {
        if (event.detail.target.id === "kiosk-content") {
            updateTime.textContent = "Refresh failed";
        }
    }
    document.body.addEventListener("htmx:responseError", showRefreshError);
    document.body.addEventListener("htmx:sendError", showRefreshError);

    // Hide the cursor after inactivity.
    let hideTimeout;
    function hideCursorSoon() {
        clearTimeout(hideTimeout);
        hideTimeout = setTimeout(() => {
            document.body.style.cursor = "none";
        }, 3000);
    }
    document.addEventListener("mousemove", () => {
        document.body.style.cursor = "auto";
        hideCursorSoon();
    });
    hideCursorSoon();
})();
