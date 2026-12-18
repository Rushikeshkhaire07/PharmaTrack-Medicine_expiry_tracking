document.addEventListener("DOMContentLoaded", () => {
  // Mobile sidebar toggle
  const menuBtn = document.getElementById("mobileMenuBtn");
  const closeBtn = document.getElementById("sidebarCloseBtn");
  const backdrop = document.getElementById("sidebarBackdrop");
  const sidebar = document.getElementById("sidebar");
  const setSidebarOpen = (open) => {
    if (!sidebar) return;
    sidebar.classList.toggle("open", open);
    if (backdrop) backdrop.classList.toggle("open", open);
    if (menuBtn) menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  };
  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => {
      setSidebarOpen(!sidebar.classList.contains("open"));
    });
  }
  if (closeBtn) {
    closeBtn.addEventListener("click", () => setSidebarOpen(false));
  }
  if (backdrop) {
    backdrop.addEventListener("click", () => setSidebarOpen(false));
  }
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && sidebar && sidebar.classList.contains("open")) {
      setSidebarOpen(false);
    }
  });
  if (sidebar) {
    sidebar.querySelectorAll(".nav-link").forEach((link) => {
      link.addEventListener("click", () => {
        if (window.innerWidth <= 960) setSidebarOpen(false);
      });
    });
  }

  // Expiry Calendar Renderer
  const calendarHost = document.getElementById("expiryCalendar");
  if (calendarHost) {
    const events = JSON.parse(calendarHost.dataset.events || "[]");
    const monthLabel = document.getElementById("calMonthLabel");
    const prevBtn = document.getElementById("calPrev");
    const nextBtn = document.getElementById("calNext");

    let current = new Date();
    current = new Date(current.getFullYear(), current.getMonth(), 1);

    const renderCalendar = () => {
      const year = current.getFullYear();
      const month = current.getMonth();
      const firstDay = new Date(year, month, 1).getDay();
      const daysInMonth = new Date(year, month + 1, 0).getDate();
      const todayIso = new Date().toISOString().slice(0, 10);

      if (monthLabel) {
        monthLabel.textContent = current.toLocaleDateString("en-US", {
          month: "long",
          year: "numeric",
        });
      }

      const dayHeaders = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
      let html = dayHeaders.map((d) => `<div class="cal-head">${d}</div>`).join("");

      for (let i = 0; i < firstDay; i++) {
        html += `<div class="cal-day empty"></div>`;
      }

      for (let day = 1; day <= daysInMonth; day++) {
        const iso = `${year}-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
        const dayEvents = events.filter((e) => e.exp_date === iso);
        const isToday = iso === todayIso ? " today" : "";
        const pills = dayEvents
          .slice(0, 2)
          .map((e) => {
            const cls =
              e.status === "Expired"
                ? "expired"
                : e.status === "Expiring Soon"
                ? "expiring"
                : "safe";
            return `<a href="${e.url}" class="cal-pill ${cls}" title="${e.name} (${e.status})">${e.name}</a>`;
          })
          .join("");
        const more = dayEvents.length > 2 ? `<div style="font-size:0.65rem;color:#64748b">+${dayEvents.length - 2} more</div>` : "";
        html += `<div class="cal-day${isToday}"><div class="cal-date-num">${day}</div>${pills}${more}</div>`;
      }
      calendarHost.innerHTML = html;
    };

    if (prevBtn) {
      prevBtn.addEventListener("click", () => {
        current = new Date(current.getFullYear(), current.getMonth() - 1, 1);
        renderCalendar();
      });
    }
    if (nextBtn) {
      nextBtn.addEventListener("click", () => {
        current = new Date(current.getFullYear(), current.getMonth() + 1, 1);
        renderCalendar();
      });
    }
    renderCalendar();
  }

  // Dashboard & Report Charts (using Chart.js when loaded)
  if (typeof Chart !== "undefined") {
    const statusCanvas = document.getElementById("statusChart");
    if (statusCanvas) {
      const data = JSON.parse(statusCanvas.dataset.chart || "{}");
      new Chart(statusCanvas, {
        type: "doughnut",
        data: {
          labels: data.labels || [],
          datasets: [
            {
              data: data.values || [],
              backgroundColor: ["#16a34a", "#f59e0b", "#dc2626"],
              borderWidth: 0,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: "bottom" } },
        },
      });
    }

    const catCanvas = document.getElementById("categoryChart");
    if (catCanvas) {
      const data = JSON.parse(catCanvas.dataset.chart || "{}");
      new Chart(catCanvas, {
        type: "bar",
        data: {
          labels: data.labels || [],
          datasets: [
            {
              label: "Records",
              data: data.values || [],
              backgroundColor: "#0f766e",
              borderRadius: 6,
            },
          ],
        },
        options: {
          indexAxis: "y",
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            x: { beginAtZero: true, ticks: { precision: 0 } },
            y: { ticks: { autoSkip: false } },
          },
        },
      });
    }

    const horizonCanvas = document.getElementById("horizonChart");
    if (horizonCanvas) {
      const data = JSON.parse(horizonCanvas.dataset.chart || "{}");
      new Chart(horizonCanvas, {
        type: "bar",
        data: {
          labels: data.labels || [],
          datasets: [
            {
              label: "Medicines",
              data: data.values || [],
              backgroundColor: ["#dc2626", "#f59e0b", "#0ea5e9", "#14b8a6", "#16a34a"],
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
        },
      });
    }
  }
});
