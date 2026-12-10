(function () {
  "use strict";

  function getCookie(name) {
    var prefix = name + "=";
    var parts = document.cookie ? document.cookie.split(";") : [];
    for (var i = 0; i < parts.length; i += 1) {
      var c = parts[i].trim();
      if (c.indexOf(prefix) === 0) {
        return decodeURIComponent(c.slice(prefix.length));
      }
    }
    return "";
  }

  function csrfHeaders(extraHeaders) {
    var headers = Object.assign({}, extraHeaders || {});
    var csrf = getCookie("lfd_csrf");
    if (csrf) {
      headers["X-CSRF-Token"] = csrf;
    }
    return headers;
  }

  function setStatus(banner, message, isError) {
    if (!banner) return;
    banner.textContent = message;
    banner.hidden = false;
    banner.classList.toggle("is-error", Boolean(isError));
  }

  function setFieldError(fieldId, message) {
    var input = document.getElementById(fieldId);
    var errorEl = document.getElementById(fieldId + "-error");
    if (errorEl) {
      errorEl.textContent = message || "";
      errorEl.hidden = !message;
    }
    if (input) {
      if (message) {
        input.setAttribute("aria-invalid", "true");
      } else {
        input.removeAttribute("aria-invalid");
      }
    }
  }

  // Exchange #token=... URL fragment for HttpOnly session cookie so token never hits query logs
  (async function handleFragmentToken() {
    var hash = window.location.hash || "";
    if (hash.indexOf("#token=") !== 0) return;
    var rawToken = decodeURIComponent(hash.slice(7));
    if (!rawToken) return;

    var linkInput = document.getElementById("management-link-input");
    if (linkInput && linkInput.dataset.basePath) {
      linkInput.value = linkInput.dataset.basePath + "#token=" + rawToken;
    }

    var detailEl = document.querySelector("[data-item-id]");
    var itemId = detailEl ? detailEl.getAttribute("data-item-id") : "";
    if (!itemId) return;

    var sessionBanner = document.getElementById("session-status");
    try {
      var resp = await fetch("/api/auth/session", {
        method: "POST",
        headers: csrfHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ item_id: itemId, token: rawToken }),
      });
      if (resp.ok) {
        window.history.replaceState(null, "", window.location.pathname);
        window.location.reload();
      } else {
        setStatus(sessionBanner, "Invalid private management token in URL fragment.", true);
      }
    } catch (_err) {
      setStatus(sessionBanner, "Could not verify management token.", true);
    }
  })();

  // Try the demo button on Home page
  var demoBtn = document.getElementById("try-demo-btn");
  if (demoBtn) {
    demoBtn.addEventListener("click", async function () {
      var demoStatus = document.getElementById("demo-status");
      demoBtn.disabled = true;
      setStatus(demoStatus, "Launching isolated demo claim...", false);
      try {
        var resp = await fetch("/api/demo/start", {
          method: "POST",
          headers: csrfHeaders(),
        });
        var data = await resp.json();
        if (!resp.ok) {
          setStatus(demoStatus, data.detail || "Could not start demo.", true);
          demoBtn.disabled = false;
          return;
        }
        window.location.assign(data.claim_url);
      } catch (_err) {
        setStatus(demoStatus, "Network error starting demo.", true);
        demoBtn.disabled = false;
      }
    });
  }

  // Fill demo answers button on isolated Demo Claim page
  var fillDemoBtn = document.getElementById("fill-demo-answers-btn");
  if (fillDemoBtn) {
    fillDemoBtn.addEventListener("click", function () {
      try {
        var answers = JSON.parse(fillDemoBtn.dataset.answers || "[]");
        answers.forEach(function (ans, idx) {
          var field = document.getElementById("answer-" + (idx + 1));
          if (field) field.value = ans;
        });
      } catch (_err) {
        // Ignore malformed dataset
      }
    });
  }

  // Default timestamp on report form
  var tsInput = document.getElementById("event_timestamp");
  if (tsInput && !tsInput.value) {
    var now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    tsInput.value = now.toISOString().slice(0, 16);
  }

  // Photo preview
  var photoInput = document.getElementById("photo");
  var previewWrap = document.getElementById("photo-preview-wrap");
  var previewImg = document.getElementById("photo-preview");
  if (photoInput && previewWrap && previewImg) {
    photoInput.addEventListener("change", function () {
      setFieldError("photo", "");
      var file = photoInput.files && photoInput.files[0];
      if (!file) {
        previewWrap.hidden = true;
        previewImg.removeAttribute("src");
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        setFieldError("photo", "Image must be 5 MB or smaller.");
        previewWrap.hidden = true;
        return;
      }
      var reader = new FileReader();
      reader.onload = function (ev) {
        previewImg.src = String(ev.target.result || "");
        previewWrap.hidden = false;
      };
      reader.readAsDataURL(file);
    });
  }

  // Report submission
  var reportForm = document.getElementById("report-form");
  if (reportForm) {
    reportForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var statusBanner = document.getElementById("form-status");
      var submitBtn = document.getElementById("submit-report-btn");

      [
        "category",
        "location",
        "event_timestamp",
        "description",
        "photo",
        "contact_name",
        "contact_email",
      ].forEach(function (id) {
        setFieldError(id, "");
      });

      var formData = new FormData(reportForm);
      var reportType = String(formData.get("report_type") || "");
      var valid = true;

      if (!String(formData.get("category") || "").trim()) {
        setFieldError("category", "Please choose an item category.");
        valid = false;
      }
      if (!String(formData.get("location") || "").trim()) {
        setFieldError("location", "Please choose a campus location.");
        valid = false;
      }
      var tsRaw = String(formData.get("event_timestamp") || "").trim();
      if (!tsRaw) {
        setFieldError("event_timestamp", "Please provide a date and time.");
        valid = false;
      } else {
        var parsedTs = new Date(tsRaw);
        if (parsedTs.getTime() > Date.now() + 5 * 60 * 1000) {
          setFieldError("event_timestamp", "Timestamp cannot be in the future.");
          valid = false;
        }
        formData.set("event_timestamp", parsedTs.toISOString());
      }

      var desc = String(formData.get("description") || "").trim();
      if (desc.length < 10) {
        setFieldError("description", "Description must be at least 10 characters.");
        valid = false;
      }
      if (reportType === "found") {
        var file = photoInput && photoInput.files ? photoInput.files[0] : null;
        if (!file) {
          setFieldError("photo", "A photo is required for found item reports.");
          valid = false;
        }
      }
      if (String(formData.get("contact_name") || "").trim().length < 2) {
        setFieldError("contact_name", "Please enter your name (at least 2 characters).");
        valid = false;
      }
      var email = String(formData.get("contact_email") || "").trim();
      if (!email || email.indexOf("@") === -1) {
        setFieldError("contact_email", "Please enter a valid email address.");
        valid = false;
      }

      if (!valid) {
        setStatus(statusBanner, "Please fix the highlighted fields before submitting.", true);
        return;
      }

      if (submitBtn) submitBtn.disabled = true;
      setStatus(statusBanner, "Running Intake Agent and Matching Agent...", false);

      try {
        var resp = await fetch(reportForm.action, {
          method: "POST",
          headers: csrfHeaders(),
          body: formData,
        });
        var data = await resp.json();
        if (!resp.ok) {
          var detail =
            typeof data.detail === "string"
              ? data.detail
              : "Submission failed. Check your inputs.";
          setStatus(statusBanner, detail, true);
          if (submitBtn) submitBtn.disabled = false;
          return;
        }
        var createdUrl =
          "/reports/" +
          encodeURIComponent(data.item.id) +
          "/created#token=" +
          encodeURIComponent(data.management_token);
        window.location.assign(createdUrl);
      } catch (_err) {
        setStatus(statusBanner, "Network error while submitting report. Please try again.", true);
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  // Copy private management link button
  var copyBtn = document.getElementById("copy-link-btn");
  var linkInput = document.getElementById("management-link-input");
  var copyStatus = document.getElementById("copy-status");
  if (copyBtn && linkInput) {
    copyBtn.addEventListener("click", async function () {
      var fullUrl = window.location.origin + linkInput.value;
      try {
        await navigator.clipboard.writeText(fullUrl);
        if (copyStatus) copyStatus.textContent = "Private management link copied to clipboard.";
      } catch (_err) {
        linkInput.select();
        if (copyStatus) copyStatus.textContent = "Select and copy the link shown above.";
      }
    });
  }

  // Verification form submission
  var verifyForm = document.getElementById("verify-form");
  if (verifyForm) {
    verifyForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var statusBanner = document.getElementById("verify-status");
      var submitBtn = document.getElementById("verify-submit-btn");
      var answers = [];
      var valid = true;

      [1, 2, 3].forEach(function (idx) {
        var fieldId = "answer-" + idx;
        setFieldError(fieldId, "");
        var el = document.getElementById(fieldId);
        var val = el ? el.value.trim() : "";
        if (!val) {
          setFieldError(fieldId, "Please provide an answer.");
          valid = false;
        }
        answers.push(val);
      });

      if (!valid) {
        setStatus(statusBanner, "Please answer all 3 ownership verification questions.", true);
        return;
      }

      if (submitBtn) submitBtn.disabled = true;
      setStatus(statusBanner, "Verification Agent is evaluating your answers...", false);

      try {
        var resp = await fetch(verifyForm.dataset.verifyUrl, {
          method: "POST",
          headers: csrfHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ answers: answers }),
        });
        var data = await resp.json();
        if (!resp.ok) {
          setStatus(statusBanner, data.detail || "Verification failed.", true);
          if (submitBtn) submitBtn.disabled = false;
          return;
        }
        if (data.status === "verified" && verifyForm.dataset.pickupUrl) {
          window.location.assign(verifyForm.dataset.pickupUrl);
          return;
        }
        window.location.reload();
      } catch (_err) {
        setStatus(statusBanner, "Network error while verifying ownership.", true);
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }

  // Pickup return confirmation button
  var returnBtn = document.getElementById("confirm-return-btn");
  if (returnBtn) {
    returnBtn.addEventListener("click", async function () {
      var statusBanner = document.getElementById("pickup-status");
      returnBtn.disabled = true;
      setStatus(statusBanner, "Updating recovery status to returned...", false);
      try {
        var resp = await fetch(returnBtn.dataset.returnUrl, {
          method: "POST",
          headers: csrfHeaders(),
        });
        if (!resp.ok) {
          var err = await resp.json();
          setStatus(statusBanner, err.detail || "Could not mark returned.", true);
          returnBtn.disabled = false;
          return;
        }
        window.location.reload();
      } catch (_err) {
        setStatus(statusBanner, "Network error while updating status.", true);
        returnBtn.disabled = false;
      }
    });
  }

  // Security Desk pickup confirmation form
  var deskForm = document.getElementById("desk-form");
  if (deskForm) {
    deskForm.addEventListener("submit", async function (event) {
      event.preventDefault();
      var statusBanner = document.getElementById("desk-status");
      var submitBtn = document.getElementById("desk-submit-btn");
      setFieldError("pickup_code", "");
      setFieldError("staff_passcode", "");

      var codeEl = document.getElementById("pickup_code");
      var passEl = document.getElementById("staff_passcode");
      var pickupCode = codeEl ? codeEl.value.trim() : "";
      var staffPasscode = passEl ? passEl.value.trim() : "";
      var valid = true;

      if (pickupCode.length < 4) {
        setFieldError("pickup_code", "Enter a valid pickup code.");
        valid = false;
      }
      if (staffPasscode.length < 4) {
        setFieldError("staff_passcode", "Enter the Security Desk staff passcode.");
        valid = false;
      }
      if (!valid) {
        setStatus(statusBanner, "Please enter both pickup code and staff passcode.", true);
        return;
      }

      if (submitBtn) submitBtn.disabled = true;
      setStatus(statusBanner, "Verifying pickup code and staff passcode...", false);
      try {
        var resp = await fetch(deskForm.action, {
          method: "POST",
          headers: csrfHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({
            pickup_code: pickupCode,
            staff_passcode: staffPasscode,
          }),
        });
        var data = await resp.json();
        if (!resp.ok) {
          setStatus(statusBanner, data.detail || "Security Desk verification failed.", true);
          if (submitBtn) submitBtn.disabled = false;
          return;
        }
        setStatus(statusBanner, data.message || "Item marked returned.", false);
        window.setTimeout(function () {
          window.location.reload();
        }, 700);
      } catch (_err) {
        setStatus(statusBanner, "Network error confirming pickup.", true);
        if (submitBtn) submitBtn.disabled = false;
      }
    });
  }
})();
