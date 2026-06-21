(function () {
  const monthNames = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
  ];

  function buildOptions(values, selectedValue) {
    return values
      .map(({ value, label }) => {
        const selected = String(value) === String(selectedValue) ? " selected" : "";
        return `<option value="${value}"${selected}>${label}</option>`;
      })
      .join("");
  }

  function setupExportControls(container) {
    const now = new Date();
    const currentYear = now.getFullYear();
    const currentMonth = now.getMonth() + 1;
    const yearValues = Array.from({ length: 9 }, (_item, index) => {
      const value = currentYear - 4 + index;
      return { value, label: value };
    });
    const monthValues = monthNames.map((label, index) => ({
      value: index + 1,
      label,
    }));

    container.innerHTML = `
      <label class="export-field">
        Month
        <select data-export-month>
          ${buildOptions(monthValues, currentMonth)}
        </select>
      </label>
      <label class="export-field">
        Year
        <select data-export-year>
          ${buildOptions(yearValues, currentYear)}
        </select>
      </label>
      <button class="ghost-button" type="button" data-export-type="excel">Download Excel</button>
      <button class="ghost-button" type="button" data-export-type="images">Download Images</button>
    `;

    container.addEventListener("click", (event) => {
      const button = event.target.closest("[data-export-type]");
      if (!button) {
        return;
      }
      const month = container.querySelector("[data-export-month]").value;
      const year = container.querySelector("[data-export-year]").value;
      const type = button.dataset.exportType;
      const endpoint = type === "images" ? "/api/exports/images" : "/api/exports/excel";
      const params = new URLSearchParams({ year, month });
      window.location.href = `${endpoint}?${params.toString()}`;
    });
  }

  document.querySelectorAll("[data-export-controls]").forEach(setupExportControls);
})();
