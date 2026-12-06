/* PROGRAM 04 — THE REVIEW PIPELINE | Frontend Interactions & SVG Charts */

(function () {
  "use strict";

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  /* ---------------------------------------------------------------
     Dashboard Charts (Real SQLite Data, Pure SVG)
  --------------------------------------------------------------- */
  window.renderDashboardCharts = function (stats) {
    if (!stats) return;

    renderHorizontalBars("severity-chart", [
      { label: "Critical", value: stats.severity_distribution.Critical || 0, color: "#f87171" },
      { label: "High", value: stats.severity_distribution.High || 0, color: "#fb923c" },
      { label: "Medium", value: stats.severity_distribution.Medium || 0, color: "#facc15" },
      { label: "Low", value: stats.severity_distribution.Low || 0, color: "#4ade80" },
    ]);

    renderHorizontalBars("category-chart", [
      { label: "Syntax", value: stats.category_distribution.syntax || 0, color: "#a78bfa" },
      { label: "Logic", value: stats.category_distribution.logic || 0, color: "#60a5fa" },
      { label: "Security", value: stats.category_distribution.security || 0, color: "#f87171" },
      { label: "Performance", value: stats.category_distribution.performance || 0, color: "#fbbf24" },
      { label: "Style", value: stats.category_distribution.style || 0, color: "#2dd4bf" },
    ]);

    renderScoreHistoryChart("score-history-chart", stats.score_history || []);
    renderBeforeAfterChart("before-after-chart", stats.before_after || []);
  };

  function renderHorizontalBars(containerId, items) {
    var el = document.getElementById(containerId);
    if (!el) return;
    var maxVal = Math.max(1, ...items.map(function (i) { return i.value; }));
    var total = items.reduce(function (s, i) { return s + i.value; }, 0);
    if (total === 0) {
      el.innerHTML = '<div class="muted">No findings recorded yet. Run a code review to populate this chart.</div>';
      return;
    }

    el.innerHTML = items
      .map(function (item) {
        var pct = Math.round((item.value / maxVal) * 100);
        return (
          '<div style="margin-bottom:10px;">' +
          '  <div class="flex-between" style="font-size:12px;margin-bottom:4px;">' +
          '    <span>' + escapeHtml(item.label) + '</span>' +
          '    <span class="mono">' + item.value + '</span>' +
          '  </div>' +
          '  <div style="height:10px;background:#0d1218;border-radius:999px;overflow:hidden;border:1px solid #242f3d;">' +
          '    <div style="height:100%;width:' + pct + '%;background:' + item.color + ';border-radius:999px;"></div>' +
          '  </div>' +
          '</div>'
        );
      })
      .join("");
  }

  function renderScoreHistoryChart(containerId, series) {
    var el = document.getElementById(containerId);
    if (!el) return;
    if (!series.length) {
      el.innerHTML = '<div class="muted">No review history yet. Complete a review to view quality score trends.</div>';
      return;
    }

    var w = 480;
    var h = 190;
    var pad = 28;
    var n = series.length;
    var stepX = n > 1 ? (w - pad * 2) / (n - 1) : 0;

    var pts = series.map(function (item, idx) {
      var x = n > 1 ? pad + idx * stepX : w / 2;
      var y = h - pad - ((Math.max(0, Math.min(100, item.score)) / 100) * (h - pad * 2));
      return { x: x, y: y, item: item };
    });

    var poly = pts.map(function (p) { return p.x + "," + p.y; }).join(" ");
    var circles = pts
      .map(function (p) {
        return (
          '<circle cx="' + p.x + '" cy="' + p.y + '" r="4.5" fill="#2dd4bf" stroke="#0b0f14" stroke-width="1.5">' +
          '<title>' + escapeHtml(p.item.label) + ': ' + p.item.score + '/100</title></circle>'
        );
      })
      .join("");

    el.innerHTML =
      '<svg viewBox="0 0 ' + w + ' ' + h + '" style="width:100%;height:auto;display:block;">' +
      '  <line x1="' + pad + '" y1="' + (h - pad) + '" x2="' + (w - pad) + '" y2="' + (h - pad) + '" stroke="#242f3d"/>' +
      '  <line x1="' + pad + '" y1="' + pad + '" x2="' + pad + '" y2="' + (h - pad) + '" stroke="#242f3d"/>' +
      '  <text x="4" y="' + (pad + 4) + '" fill="#6b7a8d" font-size="10">100</text>' +
      '  <text x="10" y="' + (h - pad) + '" fill="#6b7a8d" font-size="10">0</text>' +
      (n > 1 ? '<polyline fill="none" stroke="#2dd4bf" stroke-width="2.5" points="' + poly + '" />' : '') +
      circles +
      '</svg>';
  }

  function renderBeforeAfterChart(containerId, items) {
    var el = document.getElementById(containerId);
    if (!el) return;
    if (!items.length) {
      el.innerHTML = '<div class="muted">No refactored reviews yet. Refactor a review to see before-and-after score gains.</div>';
      return;
    }

    el.innerHTML = items
      .map(function (row) {
        var delta = (row.after - row.before).toFixed(1);
        var sign = row.after >= row.before ? "+" : "";
        return (
          '<div style="margin-bottom:12px;">' +
          '  <div class="flex-between" style="font-size:12px;margin-bottom:4px;">' +
          '    <span>' + escapeHtml(row.label) + '</span>' +
          '    <span class="mono">' + row.before + ' &rarr; <strong style="color:#22c55e;">' + row.after + '</strong> (' + sign + delta + ')</span>' +
          '  </div>' +
          '  <div style="display:flex;flex-direction:column;gap:4px;">' +
          '    <div style="height:7px;background:#0d1218;border-radius:999px;overflow:hidden;">' +
          '      <div style="height:100%;width:' + row.before + '%;background:#64748b;"></div>' +
          '    </div>' +
          '    <div style="height:7px;background:#0d1218;border-radius:999px;overflow:hidden;">' +
          '      <div style="height:100%;width:' + row.after + '%;background:#22c55e;"></div>' +
          '    </div>' +
          '  </div>' +
          '</div>'
        );
      })
      .join("");
  }

  /* ---------------------------------------------------------------
     New Code Review: Upload / Paste -> Preview -> Confirm / Cancel
  --------------------------------------------------------------- */
  window.initReviewPage = function () {
    var formUpload = document.getElementById("upload-form");
    var formPaste = document.getElementById("paste-form");
    var fileInput = document.getElementById("code-file-input");
    var dropzone = document.getElementById("file-dropzone");
    var selectedFileLabel = document.getElementById("selected-file-label");
    var previewCard = document.getElementById("staging-preview-card");
    var errorBox = document.getElementById("ingest-error-box");
    var confirmBtn = document.getElementById("confirm-analyze-btn");
    var cancelBtn = document.getElementById("cancel-analyze-btn");
    var tabButtons = document.querySelectorAll("[data-review-tab]");
    var stagedId = null;

    if (!formUpload || !formPaste) return;

    function showError(msg) {
      if (!errorBox) return;
      errorBox.textContent = msg;
      errorBox.classList.remove("hidden");
    }

    function clearError() {
      if (!errorBox) return;
      errorBox.textContent = "";
      errorBox.classList.add("hidden");
    }

    tabButtons.forEach(function (btn) {
      btn.addEventListener("click", function () {
        var target = btn.getAttribute("data-review-tab");
        tabButtons.forEach(function (b) { b.classList.remove("active"); });
        btn.classList.add("active");
        document.getElementById("tab-upload").classList.toggle("hidden", target !== "upload");
        document.getElementById("tab-paste").classList.toggle("hidden", target !== "paste");
      });
    });

    if (dropzone && fileInput) {
      dropzone.addEventListener("click", function () { fileInput.click(); });
      fileInput.addEventListener("change", function () {
        if (fileInput.files && fileInput.files[0]) {
          selectedFileLabel.textContent = fileInput.files[0].name + " (" + fileInput.files[0].size + " bytes)";
        }
      });
      dropzone.addEventListener("dragover", function (e) {
        e.preventDefault();
        dropzone.classList.add("dragover");
      });
      dropzone.addEventListener("dragleave", function () {
        dropzone.classList.remove("dragover");
      });
      dropzone.addEventListener("drop", function (e) {
        e.preventDefault();
        dropzone.classList.remove("dragover");
        if (e.dataTransfer.files && e.dataTransfer.files.length) {
          fileInput.files = e.dataTransfer.files;
          selectedFileLabel.textContent = e.dataTransfer.files[0].name + " (" + e.dataTransfer.files[0].size + " bytes)";
        }
      });
    }

    // Load sample vulnerable files into editor
    document.querySelectorAll("[data-load-sample]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        clearError();
        var sample = btn.getAttribute("data-load-sample");
        try {
          var res = await fetch("/api/examples/" + encodeURIComponent(sample));
          var data = await res.json();
          if (!res.ok || !data.ok) {
            showError(data.error || "Failed to load sample.");
            return;
          }
          // Switch to paste tab and populate editor
          document.querySelector('[data-review-tab="paste"]').click();
          document.getElementById("paste-language").value = data.language;
          document.getElementById("paste-filename").value = data.filename;
          document.getElementById("paste-source").value = data.code;
        } catch (err) {
          showError("Could not load sample: " + err.message);
        }
      });
    });

    function renderStagedPreview(source, id) {
      stagedId = id;
      document.getElementById("preview-filename").textContent = source.filename;
      document.getElementById("preview-language").textContent = source.language.toUpperCase();
      document.getElementById("preview-meta").textContent =
        source.line_count + " lines • " + source.size_bytes + " bytes • SHA-256 " + source.sha256.slice(0, 12) + "...";

      var codeEl = document.getElementById("preview-code-lines");
      codeEl.innerHTML = source.numbered_lines
        .map(function (ln) {
          return (
            '<div class="code-line">' +
            '<span class="line-num">' + ln.number + '</span>' +
            '<span class="line-text">' + escapeHtml(ln.text) + '</span>' +
            '</div>'
          );
        })
        .join("");

      previewCard.classList.remove("hidden");
      previewCard.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    formUpload.addEventListener("submit", async function (e) {
      e.preventDefault();
      clearError();
      var fd = new FormData();
      if (!fileInput.files || !fileInput.files[0]) {
        showError("Please choose a .py or .js file before previewing.");
        return;
      }
      fd.append("file", fileInput.files[0]);

      try {
        var res = await fetch("/api/ingest", { method: "POST", body: fd });
        var data = await res.json();
        if (!res.ok || !data.ok) {
          showError(data.error || "Ingestion failed.");
          return;
        }
        renderStagedPreview(data.source, data.staged_id);
      } catch (err) {
        showError("Upload request failed: " + err.message);
      }
    });

    formPaste.addEventListener("submit", async function (e) {
      e.preventDefault();
      clearError();
      var payload = {
        language: document.getElementById("paste-language").value,
        filename: document.getElementById("paste-filename").value,
        source_code: document.getElementById("paste-source").value,
      };
      try {
        var res = await fetch("/api/ingest", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        var data = await res.json();
        if (!res.ok || !data.ok) {
          showError(data.error || "Ingestion failed.");
          return;
        }
        renderStagedPreview(data.source, data.staged_id);
      } catch (err) {
        showError("Submission failed: " + err.message);
      }
    });

    if (cancelBtn) {
      cancelBtn.addEventListener("click", async function () {
        if (stagedId) {
          await fetch("/api/ingest/cancel", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ staged_id: stagedId }),
          });
        }
        stagedId = null;
        previewCard.classList.add("hidden");
      });
    }

    if (confirmBtn) {
      confirmBtn.addEventListener("click", async function () {
        if (!stagedId) return;
        clearError();
        confirmBtn.disabled = true;
        confirmBtn.textContent = "Running 6-Stage Pipeline...";
        var runRef = document.getElementById("run-refactoring-toggle").checked;
        try {
          var res = await fetch("/api/reviews/run", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ staged_id: stagedId, run_refactoring: runRef }),
          });
          var data = await res.json();
          if (!res.ok || !data.ok) {
            showError(data.error || "Pipeline execution failed.");
            confirmBtn.disabled = false;
            confirmBtn.textContent = "Confirm & Run Analysis";
            return;
          }
          window.location.href = data.redirect_url;
        } catch (err) {
          showError("Analysis failed: " + err.message);
          confirmBtn.disabled = false;
          confirmBtn.textContent = "Confirm & Run Analysis";
        }
      });
    }
  };
})();
